import importlib.util
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

from test_transfer import Backend, SOURCE


def load_server():
    spec = importlib.util.spec_from_file_location("kc_feature_server", SOURCE / "kuaichuan-server.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def wait_until(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("等待状态超时")


def done_event(channel):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        event = channel.get(timeout=max(0.01, deadline - time.monotonic()))
        if event["type"] == "send_done":
            return event
    raise AssertionError("缺少 send_done")


class FeatureTests(unittest.TestCase):
    def test_cancel_while_pairing_then_retry(self):
        with tempfile.TemporaryDirectory(prefix="kc-pair-cancel-") as raw:
            base = Path(raw)
            source = base / "demo.txt"
            source.write_text("cancel before pairing")
            sender, receiver = Backend(base / "send"), Backend(base / "recv")
            try:
                recv = receiver.api("/api/recv/start", {"dir": str(base / "inbox")})
                target = {"manual": True, "addr": "127.0.0.1:" + recv["addr"].split(":")[-1]}
                batch = sender.api("/api/send", {"paths": [str(source)], "target": target})["batch"]
                sender.event("need_code")
                self.assertTrue(sender.api("/api/send/cancel", {"batch": batch})["ok"])
                cancelled = sender.event("send_done")
                self.assertTrue(cancelled["cancelled"], cancelled)
                self.assertEqual(cancelled["retryCount"], 1)
                sender.api("/api/send/retry", {"batch": batch})
                sender.event("need_code")
                sender.api("/api/pair-code", {"code": recv["code"]})
                self.assertTrue(sender.event("send_done")["ok"])
                self.assertEqual((base / "inbox" / source.name).read_bytes(), source.read_bytes())
            finally:
                sender.close()
                receiver.close()

    def test_nested_browser_upload_and_empty_directories(self):
        with tempfile.TemporaryDirectory(prefix="kc-browser-tree-") as raw:
            base = Path(raw)
            sender, receiver = Backend(base / "send"), Backend(base / "recv")
            try:
                recv = receiver.api("/api/recv/start", {"dir": str(base / "inbox")})
                root = None
                for relative, content, is_dir in [
                    ("资料/空文件夹", b"", True),
                    ("资料/章节/说明.txt", b"nested bytes", False),
                    ("资料/other/说明.txt", b"same name different directory", False),
                ]:
                    from urllib.parse import urlencode
                    query = urlencode({"name": relative, "group": "browsergroup", "directory": int(is_dir)})
                    with urlopen(Request(sender.url + "/api/upload?" + query, data=content)) as response:
                        item = json.load(response)
                    root = item["path"]
                target = {"manual": True, "addr": "127.0.0.1:" + recv["addr"].split(":")[-1]}
                sender.api("/api/send", {"paths": [root], "target": target})
                sender.event("need_code")
                sender.api("/api/pair-code", {"code": recv["code"]})
                self.assertTrue(sender.event("send_done")["ok"])
                self.assertTrue((base / "inbox/资料/空文件夹").is_dir())
                self.assertEqual((base / "inbox/资料/章节/说明.txt").read_bytes(), b"nested bytes")
                self.assertEqual((base / "inbox/资料/other/说明.txt").read_bytes(), b"same name different directory")
                history = receiver.api("/api/history")["history"]
                self.assertTrue(all(Path(item["paths"][0]).exists() for item in history))
            finally:
                sender.close()
                receiver.close()

    def test_cancel_mid_transfer_and_retry_only_unfinished(self):
        server = load_server()
        engine = server.load_engine(SOURCE / "kuaichuan-mac.py")
        with tempfile.TemporaryDirectory(prefix="kc-mid-cancel-") as raw:
            base = Path(raw)
            sender = server.Bridge(engine, base / "send")
            receiver = server.Bridge(engine, base / "recv")
            release = threading.Event()
            first_chunk = threading.Event()
            try:
                recv = receiver.recv_start(str(base / "inbox"))
                sender._code_provider = lambda _: receiver.receiver.gate.code
                original_append = receiver.receiver.store.append
                def slow_append(upload_id, offset, data):
                    result = original_append(upload_id, offset, data)
                    if len(data) >= engine.CHUNK_SIZE and offset == 0:
                        first_chunk.set()
                        release.wait(timeout=10)
                    return result
                receiver.receiver.store.append = slow_append
                small = base / "done.txt"
                small.write_bytes(b"already completed")
                large = base / "large.bin"
                large.write_bytes(os.urandom(engine.CHUNK_SIZE * 3 + 17))
                target = {"manual": True, "addr": "127.0.0.1:" + recv["addr"].split(":")[-1]}
                channel = sender.hub.subscribe()
                batch = sender.start_send([str(small), str(large)], target)
                self.assertTrue(first_chunk.wait(timeout=8))
                wait_until(lambda: sender.send_ui.rows[str(small)]["status"] == "done")
                sender.cancel_send(batch)
                cancelled = done_event(channel)
                self.assertTrue(cancelled["cancelled"], cancelled)
                self.assertEqual(cancelled["doneCount"], 1)
                self.assertEqual(cancelled["retryCount"], 1)
                release.set()
                # Wait for the receiver's already-written chunk to finish its callback.
                time.sleep(0.1)
                receive_events = receiver.hub.subscribe()
                sender.retry_send(batch)
                result = done_event(channel)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["count"], 1)
                self.assertEqual((base / "inbox" / large.name).read_bytes(), large.read_bytes())
                self.assertEqual(len(list((base / "inbox").glob("done*.txt"))), 1)
                resumed = None
                while not receive_events.empty():
                    event = receive_events.get_nowait()
                    if event.get("type") == "recv_file" and event.get("state") == "sending" and event.get("name") == large.name:
                        resumed = event
                        break
                self.assertIsNotNone(resumed)
                self.assertEqual(resumed["done"], engine.CHUNK_SIZE)
                record = next(item for item in receiver.history() if item.get("name") == large.name)
                with patch.object(server.subprocess, "run") as run:
                    self.assertTrue(receiver.reveal(record["paths"][0])["ok"])
                    run.assert_called_once_with(["open", "-R", str((base / "inbox" / large.name).resolve())], check=True, timeout=10)
                with self.assertRaises(ValueError):
                    receiver.reveal(str(small))
            finally:
                release.set()
                sender.close()
                receiver.close()

    def test_receive_path_cannot_escape_root(self):
        server = load_server()
        engine = server.load_engine(SOURCE / "kuaichuan-mac.py")
        with tempfile.TemporaryDirectory(prefix="kc-paths-") as raw:
            base = Path(raw)
            store = engine.ReceiveStore(base / "inbox")
            for name in ["../outside", "/tmp/outside", "a/../../outside", "C:\\outside", ".kuaichuan.parts/fake", ".KUAICHUAN.PARTS/fake"]:
                with self.subTest(name=name), self.assertRaises(engine.HttpError):
                    store.init("peer", name, 0, 1)
            outside = base / "outside"
            outside.mkdir()
            (store.root / "link").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(engine.HttpError):
                store.mkdir("link/escape")

    def test_retry_after_receiver_failure_skips_successes(self):
        server = load_server()
        engine = server.load_engine(SOURCE / "kuaichuan-mac.py")
        with tempfile.TemporaryDirectory(prefix="kc-failure-retry-") as raw:
            base = Path(raw)
            sender, receiver = server.Bridge(engine, base / "send"), server.Bridge(engine, base / "recv")
            try:
                recv = receiver.recv_start(str(base / "inbox"))
                sender._code_provider = lambda _: receiver.receiver.gate.code
                good, bad = base / "good.txt", base / "fault.bin"
                good.write_bytes(b"keep completed file")
                bad.write_bytes(os.urandom(engine.CHUNK_SIZE + 127))
                original_finish = receiver.receiver.store.finish
                failing = threading.Event()
                failing.set()
                def finish(upload_id, digest):
                    meta = json.loads(receiver.receiver.store._meta_path(upload_id).read_text())
                    if failing.is_set() and meta["name"] == bad.name:
                        raise engine.HttpError(500, "simulated_disk_failure")
                    return original_finish(upload_id, digest)
                receiver.receiver.store.finish = finish
                target = {"manual": True, "addr": "127.0.0.1:" + recv["addr"].split(":")[-1]}
                channel = sender.hub.subscribe()
                batch = sender.start_send([str(good), str(bad)], target)
                failed = done_event(channel)
                self.assertFalse(failed["ok"])
                self.assertFalse(failed["cancelled"])
                self.assertEqual(failed["doneCount"], 1)
                self.assertEqual(failed["failed"], [bad.name])
                failing.clear()
                sender.retry_send(batch)
                complete = done_event(channel)
                self.assertTrue(complete["ok"], complete)
                self.assertEqual(complete["count"], 1)
                self.assertEqual((base / "inbox" / bad.name).read_bytes(), bad.read_bytes())
                self.assertEqual(len(list((base / "inbox").glob("good*.txt"))), 1)
            finally:
                sender.close()
                receiver.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
