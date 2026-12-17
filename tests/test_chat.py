import asyncio
from concurrent.futures import Future
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError

from test_transfer import Backend, SOURCE
from test_features import load_server, wait_until, done_event


class ChatTests(unittest.TestCase):
    def test_clear_only_selected_chat_and_keep_duplicate_protection(self):
        server = load_server()
        engine = server.load_engine(SOURCE / "kuaichuan-mac.py")
        address = "127.0.0.1:47564"
        incoming = {"id": "same-id", "direction": "in", "text": "remove this text",
                    "peerId": "peer-a", "peerAddr": address}
        other = {**incoming, "peerId": "peer-b", "text": "retain this text"}
        outgoing = {**incoming, "id": "out-id", "direction": "out", "status": "sending"}
        with tempfile.TemporaryDirectory(prefix="kc-clear-chat-") as raw:
            bridge = server.Bridge(engine, Path(raw))
            try:
                bridge.receive_message(incoming)
                bridge.receive_message(other)
                bridge._store_message(outgoing)
                removed = bridge.clear_messages("peer-a", address)["removed"]
                self.assertEqual([item["id"] for item in removed], ["same-id", "out-id"])
                pending = Future()
                pending.set_result({"peerId": "peer-a"})
                bridge._message_settled(pending, outgoing)
                self.assertEqual(bridge.messages(), [other])
                self.assertNotIn(incoming["text"], bridge._messages_path.read_text())
            finally:
                bridge.close()

            bridge = server.Bridge(engine, Path(raw))
            try:
                self.assertEqual(bridge.messages(), [other])
                self.assertTrue(bridge.receive_message(incoming)["duplicate"])
                new = {**incoming, "id": "new-id"}
                bridge.receive_message(new)
                self.assertEqual(bridge.messages(), [other, new])
            finally:
                bridge.close()

    def test_background_preferences_restore_on_restart(self):
        with tempfile.TemporaryDirectory(prefix="kc-background-") as raw:
            home = Path(raw)
            app = Backend(home, ("--background",))
            try:
                wait_until(lambda: app.api("/api/status")["recv"]["on"])
                self.assertTrue(app.api("/api/background", {"enabled": False})["on"] is False)
                app.close()
                app = Backend(home, ("--background",))
                self.assertFalse(app.api("/api/status")["recv"]["on"])
                self.assertFalse(app.api("/api/bootstrap")["preferences"]["autoReceive"])
                self.assertTrue(app.api("/api/background", {"enabled": True})["on"])
                app.close()
                app = Backend(home, ("--background",))
                wait_until(lambda: app.api("/api/status")["recv"]["on"])
            finally:
                app.close()

    def test_bidirectional_chat_persistence_and_duplicate_acknowledgement(self):
        server = load_server()
        engine = server.load_engine(SOURCE / "kuaichuan-mac.py")
        with tempfile.TemporaryDirectory(prefix="kc-chat-") as raw:
            base = Path(raw)
            a, b = Backend(base / "a", ("--background",)), Backend(base / "b", ("--background",))
            try:
                wait_until(lambda: a.api("/api/status")["recv"]["on"] and b.api("/api/status")["recv"]["on"])
                a_state, b_state = a.api("/api/bootstrap"), b.api("/api/bootstrap")
                target = {"id": b_state["identity"]["deviceId"], "name": "B", "tls": True,
                          "addr": "127.0.0.1:" + b_state["recv"]["addr"].rsplit(":", 1)[1]}
                text = "你好，中文聊天\n<img src=x onerror=alert(1)>"
                message_id = a.api("/api/message/send", {"text": text, "target": target})["id"]
                a.event("need_code")
                a.api("/api/pair-code", {"code": b_state["recv"]["code"]})
                wait_until(lambda: any(item["id"] == message_id and item["status"] == "sent" for item in a.api("/api/bootstrap")["messages"]))
                incoming = b.api("/api/bootstrap")["messages"]
                self.assertEqual(incoming[0]["text"], text)
                # The recipient can immediately reply using the reciprocal trust token.
                peers = b.api("/api/bootstrap")["peers"]
                reply_target = next(peer for peer in peers if peer["id"] == a_state["identity"]["deviceId"])
                self.assertEqual(reply_target["addr"].rsplit(":", 1)[1], a_state["recv"]["addr"].rsplit(":", 1)[1])
                reply_id = b.api("/api/message/send", {"text": "收到，直接回复", "target": reply_target})["id"]
                wait_until(lambda: any(item["id"] == reply_id and item["direction"] == "in" for item in a.api("/api/bootstrap")["messages"]))

                async def raw_message(port, text="deduplicated"):
                    identity = engine.Identity(base / "a")
                    info = engine.DeviceInfo(target["id"], "B", "", port=port, addr=f"127.0.0.1:{port}")
                    conn = await engine.connect_peer(info, identity)
                    try:
                        return await conn.call_ok("POST", "/api/message", {"id": "fixed-message-id", "text": text})
                    finally:
                        await conn.close()
                port = int(target["addr"].rsplit(":", 1)[1])
                self.assertTrue(asyncio.run(raw_message(port))["ok"])
                self.assertTrue(asyncio.run(raw_message(port))["duplicate"])
                b.close()
                b = Backend(base / "b", ("--background",))
                wait_until(lambda: b.api("/api/status")["recv"]["on"])
                port = int(b.api("/api/bootstrap")["recv"]["addr"].rsplit(":", 1)[1])
                self.assertTrue(asyncio.run(raw_message(port))["duplicate"])
                with self.assertRaises(engine.RemoteError) as error:
                    asyncio.run(raw_message(port, "different text"))
                self.assertEqual(error.exception.status, 409)
                messages = b.api("/api/bootstrap")["messages"]
                self.assertEqual(len([item for item in messages if item["id"] == "fixed-message-id"]), 1)
                with self.assertRaises(HTTPError) as error:
                    a.api("/api/message/send", {"text": " " * 5, "target": target})
                error.exception.close()
            finally:
                a.close()
                b.close()

    def test_chat_remains_live_during_file_transfer(self):
        server = load_server()
        engine = server.load_engine(SOURCE / "kuaichuan-mac.py")
        with tempfile.TemporaryDirectory(prefix="kc-file-chat-") as raw:
            base = Path(raw)
            a, b = server.Bridge(engine, base / "a"), server.Bridge(engine, base / "b")
            gate, started = threading.Event(), threading.Event()
            try:
                a.recv_start(str(base / "a-inbox"))
                recv = b.recv_start(str(base / "b-inbox"))
                a._code_provider = lambda _: b.receiver.gate.code
                append = b.receiver.store.append
                def hold_chunk(upload_id, offset, data):
                    result = append(upload_id, offset, data)
                    if offset == 0:
                        started.set()
                        gate.wait(timeout=10)
                    return result
                b.receiver.store.append = hold_chunk
                path = base / "large.bin"
                path.write_bytes(os.urandom(engine.CHUNK_SIZE * 2 + 17))
                target = {"id": b.identity.device_id, "name": "B", "addr": "127.0.0.1:" + recv["addr"].rsplit(":", 1)[1]}
                events = a.hub.subscribe()
                a.start_send([str(path)], target)
                self.assertTrue(started.wait(timeout=8))
                message_id = a.send_message("文件还在传，文字先到", target)["id"]
                wait_until(lambda: any(item["id"] == message_id and item["direction"] == "in" for item in b.messages()))
                reply = next(peer for peer in b.known_peers() if peer["id"] == a.identity.device_id)
                reply_id = b.send_message("可以同时回复", reply)["id"]
                wait_until(lambda: any(item["id"] == reply_id and item["direction"] == "in" for item in a.messages()))
                self.assertFalse(a.send_ui.settled.is_set())
                gate.set()
                self.assertTrue(done_event(events)["ok"])
                self.assertEqual((base / "b-inbox" / path.name).read_bytes(), path.read_bytes())
            finally:
                gate.set()
                a.close()
                b.close()

    def test_offline_message_retry_after_peer_port_changes(self):
        with tempfile.TemporaryDirectory(prefix="kc-chat-retry-") as raw:
            base = Path(raw)
            a, b = Backend(base / "a", ("--background",)), Backend(base / "b", ("--background",))
            try:
                wait_until(lambda: a.api("/api/status")["recv"]["on"] and b.api("/api/status")["recv"]["on"])
                state = b.api("/api/bootstrap")
                target = {"id": state["identity"]["deviceId"], "addr": "127.0.0.1:" + state["recv"]["addr"].rsplit(":", 1)[1]}
                first = a.api("/api/message/send", {"text": "建立配对", "target": target})["id"]
                a.event("need_code")
                a.api("/api/pair-code", {"code": state["recv"]["code"]})
                wait_until(lambda: any(item["id"] == first and item["status"] == "sent" for item in a.api("/api/bootstrap")["messages"]))
                b.close()
                failed_id = a.api("/api/message/send", {"text": "离线后重试", "target": target})["id"]
                wait_until(lambda: any(item["id"] == failed_id and item["status"] == "failed" for item in a.api("/api/bootstrap")["messages"]))
                b = Backend(base / "b", ("--background",))
                wait_until(lambda: b.api("/api/status")["recv"]["on"])
                target["addr"] = "127.0.0.1:" + b.api("/api/status")["recv"]["addr"].rsplit(":", 1)[1]
                a.api("/api/message/send", {"text": "离线后重试", "target": target, "id": failed_id})
                wait_until(lambda: any(item["id"] == failed_id and item["status"] == "sent" for item in a.api("/api/bootstrap")["messages"]))
                self.assertEqual(len([item for item in b.api("/api/bootstrap")["messages"] if item["id"] == failed_id]), 1)
            finally:
                a.close()
                b.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
