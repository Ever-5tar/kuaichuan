"""回归测试使用临时收件箱及仅绑定到本机的收发端。"""
import asyncio
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_features import done_event
from test_transfer import SOURCE, load_loopback_server


class RegressionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.server = load_loopback_server()
        self.e = self.server.load_engine(SOURCE / "kuaichuan-mac.py")
        self.inbox = self.root / "inbox"

    def connect(self):
        receiver = self.e.Receiver

        def isolated(*args, **kwargs):
            kwargs.update(host="127.0.0.1", port=0)
            return receiver(*args, **kwargs)

        self.e.Receiver = isolated
        discovery = patch.object(self.e.DiscoveryResponder, "start", return_value=False)
        discovery.start()
        self.addCleanup(discovery.stop)
        self.rx = self.server.Bridge(self.e, self.root / "rx")
        self.addCleanup(self.rx.close)
        self.tx = self.server.Bridge(self.e, self.root / "tx")
        self.addCleanup(self.tx.close)
        self.rx.recv_start(self.inbox)
        self.tx._code_provider = lambda _: self.rx.receiver.gate.code
        self.target = {"manual": True, "addr": f"127.0.0.1:{self.rx.receiver.port}"}
        self.channel = self.tx.hub.subscribe()

    def send(self, *paths):
        self.tx.start_send(paths, self.target)
        return done_event(self.channel)

    def test_modified_source_never_commits(self):
        self.connect()
        store = self.rx.receiver.store
        append = store.append
        size = self.e.CHUNK_SIZE + 20
        for mode in ("rewrite", "grow", "truncate", "replace"):
            with self.subTest(mode=mode):
                path = self.root / mode
                path.write_bytes(b"a" * size)

                def mutate(uid, offset, data):
                    pos = append(uid, offset, data)
                    if offset == 0:
                        if mode == "replace":
                            path.rename(path.with_suffix(".old"))
                        count = size + {"grow": 10, "truncate": -100}.get(mode, 0)
                        path.write_bytes(b"b" * count)
                    return pos

                with patch.object(store, "append", mutate):
                    self.assertFalse(self.send(path)["ok"])
                self.assertFalse((self.inbox / mode).exists())
                self.assertEqual(store.pending_sessions(), [])
                self.assertTrue(self.send(path)["ok"])
                self.assertEqual((self.inbox / mode).read_bytes(), path.read_bytes())

    def test_lost_finish_reply_and_intentional_resend(self):
        self.connect()
        path = self.root / "a.txt"
        path.write_text("one")
        original = self.e.Connection.call_ok
        dropped = []

        async def lose_reply(conn, method, url, *args, **kwargs):
            result = await original(conn, method, url, *args, **kwargs)
            if url == "/api/upload/finish" and not dropped:
                dropped.append(True)
                raise ConnectionError("simulated lost acknowledgement")
            return result

        with patch.object(self.e.Connection, "call_ok", lose_reply):
            self.assertTrue(self.send(path)["ok"])
        self.assertTrue(dropped)
        self.assertEqual(list(self.inbox.glob("*.txt")), [self.inbox / path.name])
        self.assertEqual(len(self.rx.history()), 1)
        self.assertTrue(self.send(path)["ok"])
        self.assertEqual((self.inbox / "a (1).txt").read_text(), "one")

    def test_stop_active_receiver_then_resume(self):
        self.connect()
        path = self.root / "stop.bin"
        path.write_bytes(b"x" * (self.e.CHUNK_SIZE + 1))
        store = self.rx.receiver.store
        append = store.append
        entered, release = threading.Event(), threading.Event()

        def pause(uid, offset, data):
            pos = append(uid, offset, data)
            entered.set()
            release.wait(15)
            return pos

        store.append = pause
        self.tx.start_send([path], self.target)
        try:
            self.assertTrue(entered.wait(10))
            self.assertFalse(self.rx.recv_stop()["on"])
        finally:
            release.set()
        self.assertFalse(done_event(self.channel)["ok"])
        self.assertFalse((self.inbox / path.name).exists())
        self.assertEqual(store.pending_sessions()[0]["received"], self.e.CHUNK_SIZE)
        self.rx.recv_start(self.inbox)
        self.target["addr"] = f"127.0.0.1:{self.rx.receiver.port}"
        self.assertTrue(self.send(path)["ok"])
        self.assertEqual((self.inbox / path.name).read_bytes(), path.read_bytes())

    def test_live_partial_keeps_metadata_and_recovers_damage(self):
        store = self.e.ReceiveStore(self.inbox)
        data = b"x" * self.e.CHUNK_SIZE
        args = ("peer", "notes/a.txt", len(data) + 1, 1)
        uid = store.init(*args).upload_id
        meta = store._meta_path(uid)
        old = time.time() - 8 * 86400
        os.utime(meta, (old, old))
        store.append(uid, 0, data)
        self.assertEqual(store.purge_stale(), 0)
        self.assertTrue(meta.exists())
        meta.write_text("{")
        self.assertRaises(self.e.HttpError, store.finish, uid)
        self.assertEqual(store.init(*args).offset, len(data))
        self.assertRaises(self.e.HttpError, store.finish, uid)
        store.append(uid, len(data), b"y")
        result = store.finish(uid, self.e.sha256_hex(data + b"y"))
        self.assertEqual(result["name"], "notes/a.txt")
        uid = store.init(*args).upload_id
        for part in [store._meta_path(uid), store._part_path(uid)]:
            os.utime(part, (old, old))
        self.assertEqual(store.purge_stale(), 2)

    def test_dotfiles_and_overlapping_roots(self):
        self.connect()
        project = self.root / "project"
        names = [".config/a", "config/b", ".gitignore"]
        for name in names:
            path = project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
        (project / "empty").mkdir()
        self.assertTrue(self.send(project / ".config/a", project)["ok"])
        for name in names:
            self.assertEqual((self.inbox / "project" / name).read_text(), name)
        self.assertTrue((self.inbox / "project/empty").is_dir())
        self.assertFalse((self.inbox / "a").exists())

    def test_cli_manifest(self):
        project = self.root / "src"
        (project / "empty").mkdir(parents=True)
        (project / "nested").mkdir()
        (project / "nested/a").touch()
        (project / "b").touch()
        for shallow in (False, True):
            with patch.object(self.e, "_resolve_target") as resolve, patch.object(self.e, "send_files") as send:
                resolve.return_value = self.e.DeviceInfo("id", "device", "", port=1, addr="127.0.0.1:1")
                send.return_value = []
                import argparse
                args = argparse.Namespace(home=self.root / "cli", files=[project], no_recursive=shallow,
                                          no_pair=True, code=None, quiet=True, jobs=1, no_verify=False)
                self.e.cmd_send(args)
                names = {i["name"] for i in send.call_args.kwargs["manifest"]}
                expected = {"src", "src/b"}
                if not shallow:
                    expected.update({"src/empty", "src/nested", "src/nested/a"})
                self.assertEqual(names, expected)

    def test_retry_after_another_batch_and_removal(self):
        self.connect()
        a, b, c = [self.root / name for name in "abc"]
        for path in [a, b, c]:
            path.touch()
        with patch.object(self.e, "ensure_authorized", side_effect=OSError("offline")):
            failed = self.send(a, b)
        self.assertFalse(failed["ok"])
        self.assertTrue(self.send(c)["ok"])
        self.tx.retry_send(failed["batch"], [str(a)])
        self.assertTrue(done_event(self.channel)["ok"])
        self.assertTrue((self.inbox / "a").exists())
        self.assertFalse((self.inbox / "b").exists())

    @unittest.skipUnless(shutil.which("node"), "Node required for UI checks")
    def test_retry_ui(self):
        subprocess.run(["node", str(Path(__file__).with_name("retry-ui.js"))], check=True)
