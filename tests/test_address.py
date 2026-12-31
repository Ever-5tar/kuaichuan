"""地址查询不能阻塞接收、配对或分块传输。"""
import asyncio
import concurrent.futures
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

from test_transfer import SOURCE, load_loopback_server


class AddressTests(unittest.TestCase):
    def setUp(self):
        server = load_loopback_server()
        self.engine = server.load_engine(SOURCE / "kuaichuan-mac.py")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bridge = server.Bridge(self.engine, self.root / "rx")
        self.addCleanup(self.bridge.close)
        receiver = self.engine.Receiver

        def isolated(*args, **kwargs):
            kwargs.update(host="127.0.0.1", port=0)
            return receiver(*args, **kwargs)

        self.engine.Receiver = isolated
        patcher = patch.object(self.engine.DiscoveryResponder, "start", return_value=False)

        patcher.start()
        self.addCleanup(patcher.stop)

    def test_slow_resolution_during_pair_and_transfer(self):
        entered, release = threading.Event(), threading.Event()
        real = socket.getaddrinfo
        queries = []

        def blocked(host, port, *args, **kwargs):
            if host == socket.gethostname() and port is None:
                queries.append(threading.current_thread())
                entered.set()
                release.wait(15)
                raise socket.gaierror("simulated")
            return real(host, port, *args, **kwargs)

        with patch.object(socket, "getaddrinfo", blocked):
            try:
                inbox = self.root / "inbox"
                self.bridge.recv_start(inbox)
                self.assertTrue(entered.wait(3))
                self.assertTrue(self.bridge.status()["recv"]["on"])
                receiver = self.bridge.receiver
                target = receiver._advertise()
                target.addr = f"127.0.0.1:{target.port}"
                sender = self.engine.Identity(self.root / "tx")
                sender.ensure_cert()
                path = self.root / "sample.bin"
                path.write_bytes(b"x" * (self.engine.CHUNK_SIZE + 1))
                asyncio.run(asyncio.wait_for(self.engine.send_files(
                    target, sender, [path], code_provider=lambda *_: receiver.gate.code), 10))
                self.assertEqual(path.read_bytes(), (inbox / path.name).read_bytes())
                self.assertEqual(len(queries), 1)
                self.assertTrue(queries[0].is_alive())
            finally:
                release.set()
                for worker in queries:
                    if worker is not threading.current_thread():
                        worker.join(2)

    def test_timeout_closes_late_listener_and_allows_retry(self):
        entered, release, closed = threading.Event(), threading.Event(), threading.Event()
        bridge = self.bridge
        bridge.RECV_START_TIMEOUT = 0.5
        factory = self.engine.Receiver

        def delayed(*args, **kwargs):
            receiver = factory(*args, **kwargs)
            start, close = receiver.start, receiver.close

            async def late_start():
                await start()
                entered.set()
                release.wait(5)

            def tracked_close():
                close()
                closed.set()

            receiver.start, receiver.close = late_start, tracked_close
            return receiver

        bridge.identity.ensure_cert()
        with patch.object(self.engine, "Receiver", delayed):
            try:
                with self.assertRaises(concurrent.futures.TimeoutError):
                    bridge.recv_start(self.root / "inbox")
                self.assertTrue(entered.is_set())
            finally:
                release.set()
        self.assertTrue(closed.wait(3))
        self.assertFalse(bridge.recv_state()["on"])
        bridge.RECV_START_TIMEOUT = 20
        self.assertTrue(bridge.recv_start(self.root / "inbox")["on"])
