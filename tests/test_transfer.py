"""真实 HTTP/SSE + TLS 回环传输测试；所有身份与收件箱均在临时目录。"""
import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import queue
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError

SOURCE = Path(__file__).resolve().parents[1] / "src"


def load_loopback_server():
    spec = importlib.util.spec_from_file_location("kc_test_server", SOURCE / "kuaichuan-server.py")
    server = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = server
    spec.loader.exec_module(server)
    load_engine = server.load_engine

    def load_loopback_engine(path):
        engine = load_engine(path)
        # The integration tests use loopback even when the runner's hostname has no DNS entry.
        engine.local_ip = lambda: "127.0.0.1"
        return engine

    server.load_engine = load_loopback_engine
    return server


class Backend:
    def __init__(self, home, extra_args=()):
        self.log = tempfile.TemporaryFile(mode="w+")
        self.process = subprocess.Popen(
            [sys.executable, "-B", "-c", "from test_transfer import load_loopback_server; load_loopback_server().main()",
             "--home", str(home), *extra_args],
            cwd=Path(__file__).resolve().parent, stdout=subprocess.PIPE, stderr=self.log, text=True,
        )
        line = self.process.stdout.readline().strip()
        if not line.startswith("READY "):
            self.log.seek(0)
            detail = self.log.read()
            self.process.wait(timeout=5)
            self.process.stdout.close()
            self.log.close()
            raise RuntimeError(detail)
        self.url = "http://127.0.0.1:" + line.split()[1]
        self.events = queue.Queue()
        self.response = urlopen(self.url + "/api/events", timeout=30)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        # Ensure that the server has subscribed before sending a request.
        time.sleep(0.1)

    def _read(self):
        try:
            for line in self.response:
                if line.startswith(b"data: "):
                    self.events.put(json.loads(line[6:]))
        except (OSError, ValueError):
            pass

    def api(self, path, data=None):
        req = Request(self.url + path, data=json.dumps(data).encode() if data is not None else None,
                      headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=25) as response:
            return json.load(response)

    def event(self, kind, timeout=25):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            event = self.events.get(timeout=max(0.01, deadline - time.monotonic()))
            if event["type"] == kind:
                return event
        raise AssertionError("缺少事件 " + kind)

    def close(self):
        self.process.send_signal(signal.SIGINT)
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()
        self.reader.join(timeout=3)
        self.response.close()
        self.log.close()


class TransferTests(unittest.TestCase):
    def test_preferences_survive_restarts(self):
        with tempfile.TemporaryDirectory(prefix="kc-preferences-") as raw:
            base = Path(raw)
            home = base / "identity"
            dest = base / "自选接收文件夹"
            dest.mkdir()
            backend = Backend(home)
            try:
                saved = backend.api("/api/preferences", {"recvDir": str(dest), "theme": "light"})
                self.assertEqual(saved["recvDir"], str(dest.resolve()))
                self.assertEqual(saved["theme"], "light")
                # Selecting a folder must persist even before reception starts.
                backend.close()
                backend = Backend(home)
                state = backend.api("/api/bootstrap")
                self.assertEqual(state["recv"]["dir"], str(dest.resolve()))
                self.assertEqual(state["preferences"]["theme"], "light")
                recv = backend.api("/api/recv/start", {})
                self.assertEqual(recv["dir"], str(dest.resolve()))
                with self.assertRaises(HTTPError) as error:
                    backend.api("/api/preferences", {"recvDir": str(base / "other")})
                self.assertEqual(error.exception.code, 400)
                error.exception.close()
                backend.api("/api/preferences", {"theme": "dark"})
                backend.api("/api/recv/stop", {})
                backend.close()
                backend = Backend(home)
                state = backend.api("/api/bootstrap")
                self.assertEqual(state["recv"]["dir"], str(dest.resolve()))
                self.assertEqual(state["preferences"]["theme"], "dark")
                self.assertFalse(state["recv"]["on"])
                # Direct callers of recv/start also persist their chosen folder.
                other = base / "other"
                backend.api("/api/recv/start", {"dir": str(other)})
                backend.api("/api/recv/stop", {})
                backend.close()
                backend = Backend(home)
                self.assertEqual(backend.api("/api/bootstrap")["recv"]["dir"], str(other.resolve()))
            finally:
                backend.close()

    def test_real_transfer_and_lifecycle(self):
        with tempfile.TemporaryDirectory(prefix="kc-test-") as raw:
            base = Path(raw)
            sender = Backend(base / "sender")
            receiver = Backend(base / "receiver")
            try:
                recv = receiver.api("/api/recv/start", {"dir": str(base / "inbox")})
                discovered = sender.api("/api/discover", {"timeout": 0.8})["devices"]
                device_id = receiver.api("/api/bootstrap")["identity"]["deviceId"]
                peer = next((p for p in discovered if p["id"] == device_id), None)
                self.assertIsNotNone(peer, discovered)
                self.assertEqual(peer["addr"].rsplit(":", 1)[1], recv["addr"].rsplit(":", 1)[1])
                target = {"id": "manual:test", "manual": True, "addr": "127.0.0.1:" + recv["addr"].rsplit(":", 1)[1], "tls": True}
                source = base / "files"
                source.mkdir()
                (source / "中文 文件.txt").write_text("真实文件传输\n" * 1000)
                (source / "empty.bin").write_bytes(b"")
                (source / "large.bin").write_bytes(os.urandom(9 * 1024 * 1024))
                (source / "nested").mkdir()
                (source / "nested" / 'quote"<name>.txt').write_text("文件名与子目录")
                (source / ".DS_Store").write_text("skip")

                # Directory expansion and missing paths are validated by the API.
                items = sender.api("/api/stat", {"paths": [str(source)]})["items"]
                self.assertEqual(len(items), 1)
                self.assertTrue(items[0]["dir"])
                with self.assertRaises(HTTPError) as error:
                    sender.api("/api/send", {"paths": [], "target": target})
                self.assertEqual(error.exception.code, 400)
                error.exception.close()

                batch = sender.api("/api/send", {"paths": [str(source)], "target": target})
                sender.event("need_code")
                with self.assertRaises(HTTPError) as busy:
                    sender.api("/api/send", {"paths": [str(source)], "target": target})
                busy.exception.close()
                # Wrong code must allow the next prompt, without freezing reception.
                wrong = "000000" if recv["code"] != "000000" else "111111"
                sender.api("/api/pair-code", {"code": wrong})
                sender.event("need_code")
                sender.api("/api/pair-code", {"code": recv["code"]})
                done = sender.event("send_done")
                self.assertTrue(done["ok"], done)
                self.assertEqual(done["batch"], batch["batch"])
                self.assertEqual(done["count"], 6)
                for rel in ["中文 文件.txt", "empty.bin", "large.bin", 'nested/quote"<name>.txt']:
                    original = (source / rel).read_bytes()
                    received = (base / "inbox" / "files" / rel.replace('"', "_").replace("<", "_").replace(">", "_")).read_bytes()
                    self.assertEqual(hashlib.sha256(original).digest(), hashlib.sha256(received).digest())
                rotated = receiver.api("/api/bootstrap")["recv"]
                self.assertNotEqual(rotated["code"], recv["code"])
                self.assertEqual(len(receiver.api("/api/history")["history"]), 6)

                # Trust token persists across sender restart; no second pairing prompt.
                sender.close()
                sender = Backend(base / "sender")
                self.assertEqual(len(sender.api("/api/history")["history"]), 1)
                sender.api("/api/send", {"paths": [str(source / "中文 文件.txt")], "target": target})
                self.assertTrue(sender.event("send_done")["ok"])

                # Browser file staging uses real bytes and a safe generated path.
                req = Request(sender.url + "/api/upload?name=browser.txt", data=b"browser bytes", method="POST")
                with urlopen(req) as response:
                    uploaded = json.load(response)
                self.assertEqual(Path(uploaded["path"]).read_bytes(), b"browser bytes")
                sender.api("/api/send", {"paths": [uploaded["path"]], "target": target})
                self.assertTrue(sender.event("send_done")["ok"])
                self.assertEqual((base / "inbox" / "browser.txt").read_bytes(), b"browser bytes")

                receiver.api("/api/recv/stop", {})
                with self.assertRaises(OSError):
                    socket.create_connection(("127.0.0.1", int(recv["addr"].rsplit(":", 1)[1])), timeout=0.5)
                restarted = receiver.api("/api/recv/start", {"dir": str(base / "inbox2")})
                self.assertTrue(restarted["on"])
                receiver.api("/api/recv/stop", {})
                sender.api("/api/history/clear", {})
                self.assertEqual(sender.api("/api/history")["history"], [])

                req = Request(sender.url + "/api/history/clear", data=b"{}", headers={"Origin": "https://example.com"})
                with self.assertRaises(HTTPError) as error:
                    urlopen(req)
                self.assertEqual(error.exception.code, 403)
                error.exception.close()
            finally:
                sender.close()
                receiver.close()

    def test_resume_after_disconnect(self):
        engine = load_loopback_server().load_engine(SOURCE / "kuaichuan-mac.py")

        async def run(base):
            receiver = engine.Receiver(engine.Identity(base / "recv"), base / "inbox", host="127.0.0.1", port=0, log=lambda _: None)
            await receiver.start()
            task = asyncio.create_task(receiver.serve_forever())
            identity = engine.Identity(base / "send")
            info = engine.DeviceInfo("", "test", "", port=receiver.port, addr=f"127.0.0.1:{receiver.port}")
            path = base / "resume.bin"
            path.write_bytes(os.urandom(6 * 1024 * 1024))
            try:
                conn = await engine.ensure_authorized(info, identity, lambda _: receiver.gate.code)
                init = await conn.call_ok("POST", "/api/upload/init", {"name": path.name, "size": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns})
                chunk = path.read_bytes()[:engine.CHUNK_SIZE]
                await conn.call_ok("POST", f"/api/upload/chunk?upload_id={init['upload_id']}&offset=0", raw=chunk)
                await conn.close()
                offsets = []
                class Reporter(engine.Reporter):
                    def begin(self, size, resumed_from):
                        offsets.append(resumed_from)
                async def connect():
                    return await engine.connect_peer(info, identity)
                result = await engine.upload_file(connect, path, reporter=Reporter())
                self.assertEqual(offsets, [len(chunk)])
                self.assertEqual((base / "inbox" / result["name"]).read_bytes(), path.read_bytes())
                duplicates = []
                for index, content in enumerate((b"AAAA", b"BBBB")):
                    folder = base / f"source-{index}"
                    folder.mkdir()
                    duplicate = folder / "duplicate.bin"
                    duplicate.write_bytes(content)
                    os.utime(duplicate, ns=(1700000000000000000, 1700000000000000000))
                    duplicates.append(duplicate)
                jobs = await engine.send_files(info, identity, duplicates)
                self.assertTrue(all(job.status == "done" for job in jobs), jobs)
                received = {p.read_bytes() for p in (base / "inbox").glob("duplicate*.bin")}
                self.assertEqual(received, {b"AAAA", b"BBBB"})
            finally:
                await receiver.stop()
                task.cancel()
                await task
        with tempfile.TemporaryDirectory(prefix="kc-resume-") as raw:
            asyncio.run(run(Path(raw)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
