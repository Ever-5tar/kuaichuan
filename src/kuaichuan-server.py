#!/usr/bin/env python3
"""快传 · 本地后端

为 Web 前端提供 HTTP + SSE 接口，直接复用 kuaichuan-mac.py 的引擎：
发现、配对、TLS 传输、断点续传、SHA-256 校验都由引擎完成，这里只做适配。

仅监听 127.0.0.1，不对外暴露。启动成功后向 stdout 打印一行 READY <port>，
供原生外壳读取端口。
"""

import argparse
import asyncio
import concurrent.futures
import hashlib
import importlib.util
import json
import mimetypes
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "kuaichuan-web"
DEFAULT_ENGINE = "kuaichuan-mac.py"

# =============================================================================
# 引擎加载
# =============================================================================

def load_engine(path):
    if not path.is_file():
        raise SystemExit("找不到引擎文件：%s" % path)
    spec = importlib.util.spec_from_file_location("kuaichuan_engine", str(path))
    if spec is None or spec.loader is None:
        raise SystemExit("无法加载引擎：%s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["kuaichuan_engine"] = module
    spec.loader.exec_module(module)
    return module


# =============================================================================
# 事件广播
# =============================================================================

class Hub:
    """把引擎线程里发生的事件推给所有 SSE 客户端。"""

    def __init__(self):
        self._clients = []
        self._lock = threading.Lock()

    def subscribe(self):
        channel = queue.Queue(maxsize=512)
        with self._lock:
            self._clients.append(channel)
        return channel

    def unsubscribe(self, channel):
        with self._lock:
            if channel in self._clients:
                self._clients.remove(channel)

    def publish(self, event):
        payload = event
        with self._lock:
            clients = list(self._clients)
        for channel in clients:
            try:
                channel.put_nowait(payload)
            except queue.Full:
                # 客户端读得太慢时丢帧，不阻塞传输线程
                pass


# =============================================================================
# 引擎进度适配
# =============================================================================

class JsonUI:
    """实现引擎的进度回调接口，把状态攒在内存里等快照。

    advance 每收到一个 4 MiB 分片就被调一次，直接广播会把 SSE 打爆；
    统一由 SnapshotPump 每 120ms 取一次快照，与旧版 Tk 界面同频。
    """

    def __init__(self, hub, batch_id):
        self.hub = hub
        self.batch_id = batch_id
        self.rows = {}
        self.order = []
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self.settled = threading.Event()
        self.cancel_requested = threading.Event()
        self.task = None
        self.entries = []

    def add(self, key, name, size):
        with self.lock:
            if key in self.rows:
                return
            entry = next((item for item in self.entries if item["path"] == key), {})
            self.rows[key] = {
                "id": key, "name": name, "size": int(size),
                "done": 0, "status": "queued", "detail": "", "dir": bool(entry.get("dir")),
            }
            self.order.append(key)

    def begin(self, key, resumed_from=0):
        with self.lock:
            row = self.rows.get(key)
            if row:
                row["status"] = "sending"
                row["done"] = int(resumed_from or 0)
                if resumed_from:
                    row["detail"] = "续传自 %d%%" % int(resumed_from * 100 / max(row["size"], 1))

    def advance(self, key, nbytes):
        with self.lock:
            row = self.rows.get(key)
            if row:
                row["done"] += int(nbytes)
                row["status"] = "sending"

    def note(self, key, message):
        with self.lock:
            row = self.rows.get(key)
            if row:
                row["status"] = "sending"
                row["detail"] = message

    def finish(self, key, ok, detail=""):
        with self.lock:
            row = self.rows.get(key)
            if row:
                row["status"] = "done" if ok else ("cancelled" if detail == "已取消" else "error")
                row["detail"] = detail or ("完成" if ok else "失败")
                if ok:
                    row["done"] = row["size"]

    def log(self, message):
        if message and message.strip():
            self.hub.publish({"type": "log", "text": message, "batch": self.batch_id})

    def render(self, force=False):
        """引擎会主动催促重绘；本适配器由 SnapshotPump 定时推送，这里什么都不做。"""

    def close(self):
        """批次结束；快照由 pump 收尾，无需额外清理。"""

    def snapshot(self):
        with self.lock:
            rows = [dict(self.rows[k]) for k in self.order if k in self.rows]
        total = sum(r["size"] for r in rows)
        done = sum(min(r["done"], r["size"]) if r["size"] else 0 for r in rows)
        finished = sum(1 for r in rows if r["status"] in ("done", "error", "cancelled"))
        elapsed = max(time.monotonic() - self.started, 0.001)
        return {
            "type": "progress",
            "batch": self.batch_id,
            "rows": rows,
            "total": total,
            "done": done,
            "finished": finished,
            "percent": (done * 100.0 / total) if total else 0.0,
            "speed": done / elapsed,
            "elapsed": elapsed,
        }


# =============================================================================
# 引擎桥
# =============================================================================

class Bridge:
    """两个独立事件循环：接收与发送互不阻塞。

    code_provider 是同步阻塞的（等用户输入配对码）；如果和接收端共用
    一个循环，等码期间收不到任何文件。这与旧版 Tk 界面的取舍一致。
    """

    def __init__(self, engine, home):
        self.engine = engine
        self.identity = engine.Identity(home)
        self.hub = Hub()
        self.recv_loop = self._start_loop("kc-recv")
        self.send_loop = self._start_loop("kc-send")
        self.chat_loop = self._start_loop("kc-chat")
        self.receiver = None
        self._serve_task = None
        self._preferences_lock = threading.RLock()
        self._preferences_path = self.identity.base / "preferences.json"
        self.preferences = {"theme": "dark", "recvDir": str(Path.home() / "Downloads" / "KuaiChuan"), "autoReceive": True}
        try:
            saved = json.loads(self._preferences_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                if isinstance(saved.get("autoReceive"), bool):
                    self.preferences["autoReceive"] = saved["autoReceive"]
                if saved.get("theme") in ("light", "dark"):
                    self.preferences["theme"] = saved["theme"]
                if isinstance(saved.get("recvDir"), str) and Path(saved["recvDir"]).is_absolute():
                    self.preferences["recvDir"] = saved["recvDir"]
        except (OSError, ValueError):
            pass
        self.recv_dir = self.preferences["recvDir"]
        self.send_ui = None
        self._retries = {}
        self.batch_seq = 0
        self.code_future = None
        self._codes_lock = threading.RLock()
        self._code_requests = {}
        self._messages_lock = threading.RLock()
        self._messages_path = self.identity.base / "messages.json"
        self._message_tasks = {}
        try:
            self._messages = json.loads(self._messages_path.read_text(encoding="utf-8"))
            if not isinstance(self._messages, list):
                self._messages = []
        except (OSError, ValueError):
            self._messages = []
        for message in self._messages:
            if not message.get("cleared") and message.get("direction") == "out" and message.get("status") in ("queued", "sending"):
                message.update(status="failed", error="上次发送未完成，可重试")
        self._history_lock = threading.RLock()
        self._send_lock = threading.Lock()
        self._recv_lock = threading.RLock()
        self._active_send = None
        self._staging = tempfile.TemporaryDirectory(prefix="kuaichuan-upload-")
        self._history_path = self.identity.base / "history.json"
        try:
            self._history = json.loads(self._history_path.read_text(encoding="utf-8"))
            if not isinstance(self._history, list):
                self._history = []
        except (OSError, ValueError):
            self._history = []

    def _save_history(self):
        with self._history_lock:
            try:
                temp = self._history_path.with_suffix(".tmp")
                temp.write_text(json.dumps(self._history[:200], ensure_ascii=False), encoding="utf-8")
                temp.replace(self._history_path)
            except OSError as exc:
                self.hub.publish({"type": "log", "text": "历史记录保存失败：%s" % exc})

    def record_history(self, item):
        with self._history_lock:
            self._history.insert(0, {"id": uuid.uuid4().hex, "time": time.strftime("%Y-%m-%d %H:%M"), **item})
            del self._history[200:]
            self._save_history()
        self.hub.publish({"type": "history_changed"})

    def clear_history(self):
        with self._history_lock:
            self._history.clear()
            self._save_history()

    def set_preferences(self, changes):
        with self._recv_lock, self._preferences_lock:
            updated = dict(self.preferences)
            if "autoReceive" in changes:
                if not isinstance(changes["autoReceive"], bool):
                    raise ValueError("后台接收设置必须是布尔值")
                updated["autoReceive"] = changes["autoReceive"]
            if "theme" in changes:
                if changes["theme"] not in ("light", "dark"):
                    raise ValueError("主题必须是 light 或 dark")
                updated["theme"] = changes["theme"]
            if "recvDir" in changes:
                raw = changes["recvDir"]
                if not isinstance(raw, str) or not raw.strip():
                    raise ValueError("请选择接收文件夹")
                dest = Path(raw).expanduser()
                if not dest.is_absolute():
                    raise ValueError("接收文件夹必须使用绝对路径")
                dest = dest.resolve()
                if dest.exists() and not dest.is_dir():
                    raise ValueError("接收位置必须是文件夹")
                if self.receiver is not None and dest != self.receiver.dest_dir.resolve():
                    raise ValueError("请先停止接收，再更改保存目录")
                updated["recvDir"] = str(dest)
            temp = self._preferences_path.with_suffix(".tmp")
            temp.write_text(json.dumps(updated, ensure_ascii=False), encoding="utf-8")
            temp.replace(self._preferences_path)
            self.preferences = updated
            self.recv_dir = updated["recvDir"]
            return dict(updated)

    @staticmethod
    def _start_loop(name):
        loop = asyncio.new_event_loop()
        def run():
            asyncio.set_event_loop(loop)
            try:
                loop.run_forever()
            finally:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
                loop.run_until_complete(loop.shutdown_default_executor())
                loop.close()
        thread = threading.Thread(target=run, name=name, daemon=True)
        loop._kc_thread = thread
        thread.start()
        return loop

    # ------------------------------------------------------------ 身份

    def identity_payload(self):
        # 首次启动时证书还没生成，指纹会是空的；生成后界面才有核对依据
        try:
            self.identity.ensure_cert()
        except Exception:
            pass
        info = self.identity.info()
        return {
            "name": info.name,
            "deviceId": info.device_id,
            "ip": self.engine.local_ip(),
            "port": self.receiver.port if self.receiver else info.port,
            "fp": info.fp or "",
        }

    # ------------------------------------------------------------ 发现

    async def _discover(self, timeout):
        return await self.engine.discover(timeout=timeout, device_id=self.identity.device_id)

    def discover(self, timeout=3.0):
        future = asyncio.run_coroutine_threadsafe(self._discover(timeout), self.send_loop)
        peers = future.result(timeout=timeout + 6)
        online = [{"id": p.device_id, "name": p.name, "addr": "%s:%d" % (p.host, p.port),
                   "fp": p.fp or "", "tls": bool(p.tls), "online": True,
                   "paired": bool(self.identity.get_peer(p.device_id))} for p in peers]
        ids = {peer["id"] for peer in online}
        return online + [peer for peer in self.known_peers() if peer["id"] not in ids]

    def known_peers(self):
        return [{"id": key, "name": item.get("name") or key, "addr": item.get("addr", ""),
                 "fp": item.get("fp", ""), "tls": bool(item.get("fp")), "paired": True, "online": False}
                for key, item in list(self.identity.peers.items())
                if key != self.identity.device_id and item.get("addr")]

    # ------------------------------------------------------------ 发送

    def start_send(self, paths, target, entries=None, retry=False):
        with self._send_lock:
            if self._active_send is not None:
                raise ValueError("已有发送任务，请等待完成")
            return self._start_send(paths, target, entries, retry)

    def _start_send(self, paths, target, entries=None, retry=False):
        entries = entries if entries is not None else self.engine.scan_manifest(paths)
        files = [Path(entry["path"]) for entry in entries]
        if not entries:
            raise ValueError("请选择至少一个可发送的文件")
        host, port = self.engine._split_addr(str(target.get("addr") or "").strip())
        if not host or not 1 <= port <= 65535:
            raise ValueError("请输入有效的接收地址与端口")
        target = {**target, "addr": "%s:%d" % (host, port)}
        self.batch_seq += 1
        batch_id = "b%d" % self.batch_seq
        ui = JsonUI(self.hub, batch_id)
        ui.peer_name = target.get("name") or target["addr"]
        ui.entries = entries
        for entry in entries:
            if not entry.get("dir"):
                entry.setdefault("transfer_id", uuid.uuid4().hex)
        ui.paths = [str(Path(p).expanduser().absolute()) for p in paths]
        for entry in entries:
            ui.add(entry["path"], entry["name"], entry["size"])
        self.hub.publish({"type": "send_started", "batch": batch_id, "retry": retry, "items": ui.snapshot()["rows"]})
        ui.target = target
        self.send_ui = ui
        future = asyncio.run_coroutine_threadsafe(
            self._send_batch(batch_id, files, target, ui), self.send_loop
        )
        self._active_send = future
        future.add_done_callback(lambda f: self._send_settled(f, batch_id, ui))
        threading.Thread(target=self._pump, args=(ui, batch_id), daemon=True).start()
        return batch_id

    async def _send_batch(self, batch_id, files, target, ui):
        ui.task = asyncio.current_task()
        engine = self.engine
        if ui.cancel_requested.is_set():
            raise asyncio.CancelledError()
        info = engine.DeviceInfo(
            device_id="" if target.get("manual") else target.get("id") or "",
            name=target.get("name") or target.get("addr") or "",
            platform="",
            port=int(str(target.get("addr", "")).rsplit(":", 1)[-1] or engine.DEFAULT_PORT),
            tls=bool(target.get("tls", True)),
            fp=target.get("fp") or "",
            addr=target.get("addr") or "",
        )
        jobs = await engine.send_files(
            info, self.identity, files,
            jobs=3, verify=True, ui=ui,
            code_provider=self._code_provider, manifest=ui.entries,
        )
        return jobs

    def _pump(self, ui, batch_id):
        """每 120ms 推一次快照，直到批次结束。"""
        while not ui.settled.is_set():
            self.hub.publish(ui.snapshot())
            ui.settled.wait(0.12)

    def _send_settled(self, future, batch_id, ui):
        error = ""
        try:
            future.result()
        except (concurrent.futures.CancelledError, asyncio.CancelledError):
            ui.cancel_requested.set()
        except Exception as exc:
            error = str(exc) or exc.__class__.__name__
        cancelled = ui.cancel_requested.is_set()
        ui.settled.set()
        with ui.lock:
            for row in ui.rows.values():
                if row["status"] not in ("done", "error", "cancelled"):
                    row.update(status="cancelled" if cancelled else "error",
                               detail="已取消" if cancelled else error or "发送失败")
        final = ui.snapshot()
        final["final"] = True
        complete = [row for row in final["rows"] if row["status"] == "done"]
        pending = [row for row in final["rows"] if row["status"] != "done"]
        ok = not pending and not error
        if ok:
            final["percent"] = 100.0
        if complete:
            self.record_history({"dir": "out", "peer": ui.peer_name,
                                 "count": len(complete), "size": sum(row["size"] for row in complete),
                                 "paths": [row["id"] for row in complete], "target": ui.target,
                                 "targetId": ui.target.get("id"),
                                 "entries": [entry for entry in ui.entries if any(row["id"] == entry["path"] for row in complete)]})
        event = {"type": "send_done", "batch": batch_id, "ok": ok, "cancelled": cancelled,
                 "count": len(final["rows"]), "doneCount": len(complete),
                 "failed": [row["name"] for row in pending], "error": error,
                 "retryCount": len(pending)}
        if pending:
            pending_ids = {row["id"] for row in pending}
            self._retries[batch_id] = (ui.target, [item for item in ui.entries if item["path"] in pending_ids])
            if len(self._retries) > 200:
                self._retries.pop(next(iter(self._retries)))
        self.hub.publish(final)
        self._active_send = None
        self.hub.publish(event)

    def cancel_send(self, batch=None):
        ui = self.send_ui
        if ui is None or ui.settled.is_set():
            return {"ok": False}
        if batch and batch != ui.batch_id:
            raise ValueError("发送任务已变更")
        ui.cancel_requested.set()
        with self._codes_lock:
            requests = [item for item in self._code_requests.values()
                        if item["kind"] == "files" and item["context"] == ui.batch_id]
            for item in requests:
                if not item["future"].done():
                    item["future"].set_exception(RuntimeError("cancelled"))
        def cancel():
            if ui.task is not None and not ui.task.done():
                ui.task.cancel()
        self.send_loop.call_soon_threadsafe(cancel)
        return {"ok": True}

    def retry_send(self, batch, paths=None):
        saved = self._retries.get(batch)
        if not saved:
            raise ValueError("没有可重试的任务，请重新添加文件")
        target, entries = saved
        selected = set(paths) if paths is not None else None
        pending = [entry for entry in entries if selected is None or entry["path"] in selected]
        if not pending:
            raise ValueError("所有项目都已完成")
        pending = [dict(entry) for entry in pending]
        for entry in pending:
            source = Path(entry["path"])
            if not source.exists():
                raise FileNotFoundError("找不到源文件：" + entry["path"])
            if source.is_dir() != bool(entry.get("dir")):
                raise ValueError("源文件类型已改变，请重新添加：" + entry["path"])
            entry["size"] = 0 if entry.get("dir") else source.stat().st_size
        new_batch = self.start_send([entry["path"] for entry in pending], target, pending, retry=True)
        self._retries.pop(batch, None)
        return new_batch

    def reveal(self, raw):
        path = Path(raw).expanduser().resolve()
        known = {Path(p).expanduser().resolve() for item in self.history() for p in item.get("paths", [])}
        if path not in known:
            raise ValueError("只能定位传输记录中的本地文件")
        if not path.exists():
            raise FileNotFoundError("文件已移动或删除")
        subprocess.run(["open", "-R", str(path)], check=True, timeout=10)
        return {"ok": True}

    def _code_provider(self, prompt):
        return self._request_code(prompt, "files", self.send_ui.batch_id if self.send_ui else "")

    def _request_code(self, prompt, kind, context):
        fut = concurrent.futures.Future()
        request_id = uuid.uuid4().hex
        item = {"requestId": request_id, "prompt": prompt, "kind": kind, "context": context, "future": fut}
        with self._codes_lock:
            self._code_requests[request_id] = item
            self.code_future = fut
        self.hub.publish({"type": "need_code", **{key: value for key, value in item.items() if key != "future"}})
        try:
            return fut.result(timeout=180)
        except Exception:
            raise self.engine.NotAuthorized("已取消配对")
        finally:
            with self._codes_lock:
                self._code_requests.pop(request_id, None)
                self.code_future = next((value["future"] for value in self._code_requests.values()), None)
            self.hub.publish({"type": "code_closed", "requestId": request_id})

    def submit_code(self, code, request_id=None):
        with self._codes_lock:
            item = self._code_requests.get(request_id) if request_id else None
            fut = item["future"] if item else self.code_future if not request_id else None
            if fut is None or fut.done():
                return False
            if code:
                fut.set_result(str(code).strip())
            else:
                fut.set_exception(RuntimeError("cancelled"))
            return True

    # ------------------------------------------------------------ 文字消息

    def messages(self):
        with self._messages_lock:
            return [dict(item) for item in self._messages if not item.get("cleared")]

    def _save_messages(self, messages):
        temp = self._messages_path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8") as stream:
            os.chmod(temp, 0o600)
            json.dump(messages, stream, ensure_ascii=False)
        temp.replace(self._messages_path)
        self._messages = messages

    def clear_messages(self, peer_id, address):
        if not isinstance(peer_id, str) or not peer_id or not isinstance(address, str):
            raise ValueError("请先选择要清空的会话")
        removed = []
        with self._messages_lock:
            updated = []
            for item in self._messages:
                item_peer = item["peerId"]
                item_addr = item.get("peerAddr", "")
                by_address = address and address == item_addr and (
                    peer_id.startswith("manual:") or item_peer.startswith("manual:") or item_peer == item_addr
                )
                if item.get("cleared") or (item_peer != peer_id and not by_address):
                    updated.append(item)
                    continue

                identity = {key: item[key] for key in ("id", "peerId", "direction")}
                removed.append(identity)
                # 保留去重所需的信息，已清空的正文不会因对端重试而重新出现。
                marker = {**identity, "cleared": True}
                if item["direction"] == "in":
                    marker["textDigest"] = hashlib.sha256(item["text"].encode("utf-8")).hexdigest()
                updated.append(marker)
            if removed:
                self._save_messages(updated)
                self.hub.publish({"type": "messages_cleared", "removed": removed})
        return {"removed": removed}

    def _store_message(self, message):
        with self._messages_lock:
            updated = list(self._messages)
            index = next((i for i, old in enumerate(updated) if old["id"] == message["id"]
                          and old["direction"] == message["direction"]
                          and (message["direction"] == "out" or old["peerId"] == message["peerId"])), None)
            if index is not None:
                updated[index] = dict(message)
            else:
                updated.append(dict(message))
            self._save_messages(updated[-1000:])
            self.hub.publish({"type": "message", "message": dict(message)})

    def receive_message(self, message):
        with self._messages_lock:
            previous = next((item for item in self._messages if item["direction"] == "in"
                             and item["peerId"] == message["peerId"] and item["id"] == message["id"]), None)
            if previous:
                if previous.get("cleared"):
                    matches = previous["textDigest"] == hashlib.sha256(message["text"].encode("utf-8")).hexdigest()
                else:
                    matches = previous["text"] == message["text"]
                if not matches:
                    raise self.engine.HttpError(409, "message_id_conflict")
                return {"ok": True, "id": message["id"], "duplicate": True}
            self._store_message(message)
        return {"ok": True, "id": message["id"]}

    def send_message(self, text, target, message_id=None):
        import re
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError("请输入 1 至 4000 字的消息")
        message_id = message_id or uuid.uuid4().hex
        if not isinstance(message_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", message_id):
            raise ValueError("无效的消息标识")
        host, port = self.engine._split_addr(str(target.get("addr") or "").strip())
        if not host or not 1 <= port <= 65535:
            raise ValueError("请选择接收设备")
        with self._messages_lock:
            previous = next((item for item in self._messages if item["direction"] == "out" and item["id"] == message_id), None)
            if previous:
                if previous.get("cleared"):
                    raise ValueError("这条消息已清空，请作为新消息发送")
                if previous["text"] != text or (previous["peerAddr"] != target["addr"] and previous["peerId"] != target.get("id")):
                    raise ValueError("消息内容或目标已改变，请作为新消息发送")
                if previous["status"] in ("sending", "sent"):
                    return {"id": message_id}
            message = {"id": message_id, "text": text, "peerId": target.get("id") or target["addr"],
                       "peerAddr": target["addr"], "peerName": target.get("name") or target["addr"],
                       "direction": "out", "status": "sending", "time": (previous or {}).get("time", time.time())}
            self._store_message(message)
            future = asyncio.run_coroutine_threadsafe(self._send_message(message, target, host, port), self.chat_loop)
            self._message_tasks[message_id] = future
            future.add_done_callback(lambda completed: self._message_settled(completed, message))
        return {"id": message_id}

    async def _send_message(self, message, target, host, port):
        engine = self.engine
        info = engine.DeviceInfo("" if target.get("manual") else target.get("id") or "",
                                 target.get("name") or host, "", port=port, tls=bool(target.get("tls", True)),
                                 addr=f"{host}:{port}", fp=target.get("fp") or "")
        connection = await engine.ensure_authorized(info, self.identity,
            lambda prompt: self._request_code(prompt, "chat", message["id"]))
        try:
            if "messages" not in (await engine.ping(connection)).get("capabilities", []):
                raise ValueError("对方版本不支持聊天，请更新对方的快传")
            await connection.call_ok("POST", "/api/message", {"id": message["id"], "text": message["text"]})
            return {"peerId": info.device_id, "peerName": info.name}
        finally:
            await connection.close()

    def _message_settled(self, future, message):
        try:
            peer = future.result()
            message = {**message, **peer, "status": "sent"}
        except BaseException as exc:
            message = {**message, "status": "failed", "error": str(exc) or "发送已中断"}
        with self._messages_lock:
            self._message_tasks.pop(message["id"], None)
            if any(item["direction"] == "out" and item["id"] == message["id"]
                   and not item.get("cleared") for item in self._messages):
                self._store_message(message)
        self.hub.publish({"type": "peers_changed"})

    def background(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError("无效的后台接收设置")
        self.set_preferences({"autoReceive": enabled})
        return self.recv_start(self.recv_dir) if enabled else self.recv_stop()

    # ------------------------------------------------------------ 接收

    RECV_START_TIMEOUT = 20

    async def _recv_start(self, dest, expired, guard):
        engine = self.engine
        dest_path = Path(dest)
        # 47564 可能被旧版 CLI 或上一次没清理干净的实例占着，退回随机端口也要能启动
        attempts = (engine.DEFAULT_PORT, 0, 0)
        last_error = None

        for port in attempts:
            receiver = engine.Receiver(
                self.identity, dest_path, port=port,
                log=lambda msg: self._recv_log(msg), on_event=self._recv_event,
                message_handler=self.receive_message,
            )
            try:
                await receiver.start()
            except OSError as exc:
                last_error = exc
                try:
                    receiver.close()
                except Exception:
                    pass
                continue
            except BaseException:
                receiver.close()
                raise
            # 启动可能在超时之后才从同步系统调用返回。
            with guard:
                if expired.is_set():
                    receiver.close()
                    raise asyncio.CancelledError()
                receiver._notice = lambda msg: self._recv_log(msg)
                self.receiver = receiver
                self._serve_task = asyncio.ensure_future(receiver.serve_forever())
                return receiver

        raise last_error or OSError("无法启动接收端")

    def _recv_log(self, message):
        self.hub.publish({"type": "recv_log", "text": message})
        if message.startswith("[配对]"):
            self.hub.publish({"type": "recv_state", **self.recv_state()})

    def _recv_event(self, event):
        if event.get("state") == "done":
            self.record_history({"dir": "in", "peer": event.get("addr", "局域网设备"),
                                 "count": 1, "size": event["size"], "name": event["name"],
                                 "paths": [event["path"]] if event.get("path") else []})
        self.hub.publish(event)

    def recv_start(self, dest):
        with self._recv_lock:
            return self._recv_start_sync(dest)

    def _recv_start_sync(self, dest):
        if self.receiver is not None:
            return self.recv_state()
        dest = str(Path(dest).expanduser())
        expired = threading.Event()
        guard = threading.Lock()
        future = asyncio.run_coroutine_threadsafe(
            self._recv_start(dest, expired, guard), self.recv_loop)
        try:
            receiver = future.result(timeout=self.RECV_START_TIMEOUT)
        except concurrent.futures.TimeoutError:
            with guard:
                # 接收端可能刚刚启动，结果尚未送到 HTTP 线程。
                receiver = self.receiver
                if receiver is None:
                    expired.set()
                    future.cancel()
                    raise
        self.set_preferences({"recvDir": str(receiver.dest_dir.resolve())})
        self.hub.publish({"type": "recv_state", **self.recv_state()})
        return {
            "on": True,
            "code": receiver.gate.code,
            "addr": "%s:%d" % (self.engine.local_ip(), receiver.port),
            "dir": dest,
        }

    def recv_stop(self):
        with self._recv_lock:
            return self._recv_stop_sync()

    def _recv_stop_sync(self):
        receiver, self.receiver = self.receiver, None
        if receiver is not None:
            future = asyncio.run_coroutine_threadsafe(self._recv_stop(receiver), self.recv_loop)
            try:
                future.result(timeout=10)
            except Exception:
                pass
        state = {"on": False, "dir": self.recv_dir}
        self.hub.publish({"type": "recv_state", **state})
        return state

    async def _recv_stop(self, receiver):
        """必须把端口真正释放掉。

        只调 Receiver.close() 并不够：asyncio 在 3.9 上 wait_closed() 会被残留
        连接拖住，socket 仍处于 LISTEN。用户按「停止再启动」就会撞上
        address already in use，所以这里先取消服务任务，再直接关底层 socket。
        """
        task, self._serve_task = self._serve_task, None
        if task is not None:
            task.cancel()
        try:
            receiver.close()
        except Exception:
            pass
        server = getattr(receiver, "_server", None)
        if server is not None:
            for sock in list(getattr(server, "sockets", []) or []):
                try:
                    sock.close()
                except Exception:
                    pass
            try:
                await asyncio.wait_for(server.wait_closed(), timeout=2)
            except Exception:
                pass
        await asyncio.sleep(0.05)

    def recv_state(self):
        receiver = self.receiver
        if receiver is None:
            return {"on": False, "dir": self.recv_dir}
        return {
            "on": True,
            "code": receiver.gate.code,
            "addr": "%s:%d" % (self.engine.local_ip(), receiver.port),
            "dir": str(receiver.dest_dir),
        }

    def history(self):
        with self._history_lock:
            return list(self._history)

    def status(self):
        notices = ["message:" + item["peerId"] + ":" + item["id"] for item in self.messages() if item["direction"] == "in"][-100:]
        notices += ["file:" + item["id"] for item in self.history() if item["dir"] == "in"][:100]
        return {"recv": self.recv_state(), "autoReceive": self.preferences["autoReceive"], "notices": notices[-200:]}

    def snapshot(self):
        return {
            "identity": self.identity_payload(),
            "recv": self.recv_state(),
            "history": self.history(),
            "send": self.send_ui.snapshot() if self._active_send is not None and self.send_ui else None,
            "lastBatch": self.send_ui.batch_id if self.send_ui else None,
            "lastSend": self.send_ui.snapshot() if self.send_ui and self.send_ui.settled.is_set() else None,
            "needCode": self.code_future is not None,
            "preferences": dict(self.preferences),
            "messages": self.messages(), "peers": self.known_peers(),
            "codeRequests": [{key: value for key, value in item.items() if key != "future"}
                             for item in list(self._code_requests.values())],
        }

    def close(self):
        if self._active_send is not None:
            future = self._active_send
            self.cancel_send()
            try:
                future.result(timeout=3)
            except (Exception, asyncio.CancelledError):
                pass
        with self._codes_lock:
            for item in list(self._code_requests.values()):
                if not item["future"].done():
                    item["future"].set_exception(RuntimeError("shutdown"))
        self.recv_stop()
        for loop in (self.send_loop, self.recv_loop, self.chat_loop):
            loop.call_soon_threadsafe(loop.stop)
        for loop in (self.send_loop, self.recv_loop, self.chat_loop):
            loop._kc_thread.join(timeout=3)
        self._staging.cleanup()


# =============================================================================
# 原生对话框
# =============================================================================

def pick_paths(kind):
    """用系统原生面板选文件/文件夹，返回真实路径。

    浏览器沙箱拿不到拖入文件的绝对路径，选文件只能由原生侧完成。
    """
    if kind == "files":
        script = (
            'set out to ""\n'
            'try\n'
            '  set picked to (choose file with prompt "选择要发送的文件" '
            'with multiple selections allowed)\n'
            '  repeat with item_ in picked\n'
            '    set out to out & POSIX path of item_ & linefeed\n'
            '  end repeat\n'
            'end try\n'
            'return out\n'
        )
    else:
        script = (
            'set out to ""\n'
            'try\n'
            '  set picked to (choose folder with prompt "选择要发送的文件夹")\n'
            '  set out to POSIX path of picked\n'
            'end try\n'
            'return out\n'
        )
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=300,
        )
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "paths": []}
    paths = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return {"paths": paths, "items": [describe_path(p) for p in paths]}


def describe_path(raw):
    """把绝对路径变成前端可用的条目；目录只报名字与类型。"""
    path = Path(raw)
    try:
        is_dir = path.is_dir()
        size = 0 if is_dir else path.stat().st_size
    except OSError:
        is_dir, size = False, 0
    return {
        "path": str(path),
        "name": path.name or str(path),
        "size": size,
        "dir": is_dir,
    }


# =============================================================================
# HTTP
# =============================================================================

class Handler(BaseHTTPRequestHandler):
    bridge = None  # type: Bridge

    def log_message(self, fmt, *args):
        pass

    def _local_request(self):
        host = self.headers.get("Host", "")
        expected_port = self.server.server_address[1]
        if host not in ("127.0.0.1:%d" % expected_port, "localhost:%d" % expected_port):
            self._json({"error": "无效的本地访问地址"}, 403)
            return False
        return True

    # ------------------------------------------------------------ 工具

    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def _static(self, path):
        rel = unquote(path).lstrip("/") or "index.html"
        target = (WEB_DIR / rel).resolve()
        if WEB_DIR.resolve() not in target.parents or not target.is_file():
            self._json({"error": "not_found"}, 404)
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------ GET

    def do_GET(self):
        if not self._local_request():
            return
        path = urlparse(self.path).path
        if path == "/api/events":
            self._events()
        elif path == "/api/status":
            self._json(self.bridge.status())
        elif path == "/api/bootstrap":
            self._json(self.bridge.snapshot())
        elif path == "/api/history":
            self._json({"history": self.bridge.history()})
        else:
            self._static(path)

    def _events(self):
        channel = self.bridge.hub.subscribe()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            while True:
                try:
                    event = channel.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                line = "data: %s\n\n" % json.dumps(event, ensure_ascii=False)
                self.wfile.write(line.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.bridge.hub.unsubscribe(channel)

    # ------------------------------------------------------------ POST

    def do_POST(self):
        if not self._local_request():
            return
        path = urlparse(self.path).path
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + self.headers.get("Host", ""):
            self._json({"error": "不允许跨站调用本地文件接口"}, 403)
            return
        try:
            if path == "/api/upload":
                query = parse_qs(urlparse(self.path).query)
                name = self.bridge.engine.safe_relative_name(query.get("name", ["file"])[0])
                if name in ("", ".", "..") or "\x00" in name:
                    raise ValueError("无效的文件名")
                length = int(self.headers.get("Content-Length", "-1"))
                if length < 0:
                    raise ValueError("缺少文件长度")
                group = query.get("group", [uuid.uuid4().hex])[0]
                if not group.isalnum() or len(group) > 64:
                    raise ValueError("无效的文件组")
                folder = Path(self.bridge._staging.name) / group
                folder.mkdir(exist_ok=True)
                dest = folder / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                if query.get("directory") == ["1"]:
                    dest.mkdir(exist_ok=True)
                    root = folder / Path(name).parts[0]
                    self._json(describe_path(root))
                    return
                try:
                    with dest.open("wb") as stream:
                        remaining = length
                        while remaining:
                            block = self.rfile.read(min(1024 * 1024, remaining))
                            if not block:
                                raise ValueError("文件上传中断")
                            stream.write(block)
                            remaining -= len(block)
                except BaseException:
                    dest.unlink(missing_ok=True)
                    raise
                self._json(describe_path(folder / Path(name).parts[0]))
                return
            data = self._body()
            if path == "/api/discover":
                self._json({"devices": self.bridge.discover(float(data.get("timeout") or 3.0))})
            elif path == "/api/preferences":
                self._json(self.bridge.set_preferences(data))
            elif path == "/api/send":
                batch = self.bridge.start_send(data.get("paths") or [], data.get("target") or {})
                self._json({"batch": batch})
            elif path == "/api/send/cancel":
                self._json(self.bridge.cancel_send(data.get("batch")))
            elif path == "/api/send/retry":
                self._json({"batch": self.bridge.retry_send(data.get("batch"), data.get("paths"))})
            elif path == "/api/reveal":
                self._json(self.bridge.reveal(data.get("path") or ""))
            elif path == "/api/pair-code":
                ok = self.bridge.submit_code(data.get("code"), data.get("requestId"))
                self._json({"ok": ok})
            elif path == "/api/message/send":
                self._json(self.bridge.send_message(data.get("text"), data.get("target") or {}, data.get("id")))
            elif path == "/api/message/clear":
                self._json(self.bridge.clear_messages(data.get("peerId"), data.get("address", "")))
            elif path == "/api/background":
                self._json(self.bridge.background(data.get("enabled")))
            elif path == "/api/recv/start":
                self.bridge.set_preferences({"autoReceive": True})
                self._json(self.bridge.recv_start(data.get("dir") or self.bridge.recv_dir))
            elif path == "/api/recv/stop":
                self.bridge.set_preferences({"autoReceive": False})
                self._json(self.bridge.recv_stop())
            elif path == "/api/pick":
                self._json(pick_paths(data.get("kind") or "files"))
            elif path == "/api/paste":
                script = ('set out to ""\ntry\n'
                          'repeat with item_ in (the clipboard as alias list)\n'
                          'set out to out & POSIX path of item_ & linefeed\n'
                          'end repeat\nend try\nreturn out')
                result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=15)
                self._json({"paths": [p for p in result.stdout.splitlines() if p]})
            elif path == "/api/stat":
                paths = [Path(p).expanduser().absolute() for p in data.get("paths") or []]
                for source in paths:
                    if not source.exists():
                        raise FileNotFoundError("找不到文件或目录：" + str(source))
                self._json({"items": [describe_path(p) for p in paths]})
            elif path == "/api/history/clear":
                self.bridge.clear_history()
                self._json({"ok": True})
            else:
                self._json({"error": "not_found"}, 404)
        except (ValueError, FileNotFoundError) as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            import traceback
            detail = traceback.format_exc()
            self._json({
                "error": str(exc) or exc.__class__.__name__,
                "trace": detail[-1500:],
            }, 500)


def watch_parent():
    """外壳进程没了就自己退出，避免留下占端口的僵尸后端。"""
    original = os.getppid()

    def loop():
        while True:
            time.sleep(3)
            if os.getppid() != original:
                os._exit(0)

    threading.Thread(target=loop, daemon=True, name="kc-watchdog").start()


def main():
    parser = argparse.ArgumentParser(description="快传 · 本地后端")
    parser.add_argument("--engine", default=str(HERE / DEFAULT_ENGINE))
    parser.add_argument("--web", default=None, help="前端静态目录，默认同目录下的 kuaichuan-web")
    parser.add_argument("--home", default=None)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--open", action="store_true", help="启动后在默认浏览器打开")
    parser.add_argument("--background", action="store_true", help="按保存的设置自动接收文件与文字")
    args = parser.parse_args()

    global WEB_DIR
    if args.web:
        WEB_DIR = Path(args.web).expanduser().resolve()
    if not (WEB_DIR / "index.html").is_file():
        raise SystemExit("前端目录里没有 index.html：%s" % WEB_DIR)

    engine = load_engine(Path(args.engine).expanduser())
    bridge = Bridge(engine, args.home)
    Handler.bridge = bridge
    watch_parent()

    # 外壳里看不到 stderr；出问题时 kill -USR1 可把全部线程栈写到临时文件
    try:
        import faulthandler
        import signal as _signal
        dump = open("/tmp/kuaichuan-backend.log", "a", encoding="utf-8")
        faulthandler.register(_signal.SIGUSR1, file=dump, all_threads=True)
    except Exception:
        pass

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    print("READY %d" % port, flush=True)
    if args.background and bridge.preferences["autoReceive"]:
        def start_receiving():
            try:
                bridge.recv_start(bridge.recv_dir)
            except Exception as exc:
                bridge.hub.publish({"type": "background_error", "error": str(exc)})
        threading.Thread(target=start_receiving, name="kc-auto-receive", daemon=True).start()
    if args.open:
        import webbrowser
        webbrowser.open("http://127.0.0.1:%d" % port)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.close()
        server.server_close()


if __name__ == "__main__":
    main()
