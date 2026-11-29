"""Bonus C offline messages."""

from __future__ import annotations

import subprocess
import sys

from harness import SRC, ChatTest, free_port

from classchat.client_core import send_text


class OfflineTests(ChatTest):
    def test_messages_arrive_in_order_on_the_first_register(self) -> None:
        alice = self.login("Alice")
        send_text(alice, "Alice", "Bob", "first")
        send_text(alice, "Alice", "Bob", "second")
        self.assertEqual(self.recv(alice).get("text"), "stored for Bob")
        self.assertEqual(self.recv(alice).get("text"), "stored for Bob")
        self.assertEqual(self.logs.count("Alice to Bob stored"), 2)

        bob = self.login("Bob")
        delivered = self.drain(bob, 1)
        self.assertEqual([item.get("text") for item in delivered], ["first", "second"])
        self.assertEqual(delivered[0].get("type"), "offline")
        self.assertEqual(delivered[0].get("status"), "1")
        self.assertEqual(delivered[0].get("sender"), "Alice")

    def test_a_later_session_does_not_replay_old_mail(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        send_text(alice, "Alice", "Bob", "live")
        live = self.recv(bob)
        self.assertEqual(live.get("type"), "direct")
        self.assertEqual(live.get("text"), "live")
        bob.sock.close()
        self.sessions.remove(bob)
        self.wait_log("Bob left")

        send_text(alice, "Alice", "Bob", "third")
        self.assertEqual(self.recv(alice).get("text"), "stored for Bob")
        bob = self.login("Bob")
        again = self.drain(bob, 1)
        self.assertEqual([item.get("text") for item in again], ["third"])

        send_text(alice, "Alice", "Bob", "still-live")
        self.assertEqual(self.recv(bob).get("type"), "direct")
        bob.sock.close()
        self.sessions.remove(bob)
        self.wait_log("Bob left")
        bob = self.login("Bob")
        self.assertEqual(self.drain(bob, 0.4), [])

    def test_username_taken_does_not_drain_the_store(self) -> None:
        alice = self.login("Alice")
        send_text(alice, "Alice", "Sam", "queued")
        self.assertEqual(self.recv(alice).get("text"), "stored for Sam")
        sam = self.login("Sam")
        from classchat.client_core import open_session

        impostor = open_session("127.0.0.1", self.port)
        self.sessions.append(impostor)
        taken = impostor.register("Sam")
        self.assertEqual(taken.get("text"), "username taken")
        self.assertEqual(self.drain(impostor, 0.3), [])
        self.assertEqual(self.drain(sam, 1)[0].get("text"), "queued")

    def test_group_send_is_stored_for_an_offline_member(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        from classchat.cli import _handle_line, _print_message

        _handle_line(alice, "Alice", "/group create networking")
        self.recv(alice)
        _handle_line(alice, "Alice", "/group add networking Bob")
        self.recv(alice)
        self.recv(bob)
        _handle_line(alice, "Alice", "/group add networking Carol")
        self.drain(alice, 0.5)
        self.drain(bob, 0.5)
        _handle_line(alice, "Alice", "#networking hello there")
        replies = self.drain(alice, 1)
        self.assertTrue(any(item.get("text") == "hello there" and item.get("type") == "group" for item in replies))
        self.assertTrue(any(item.get("text") == "stored for Carol" for item in replies))
        self.wait_log("Alice to group networking stored Carol")
        bob_copy = self.drain(bob, 0.5)
        self.assertTrue(any(item.get("type") == "group" for item in bob_copy))
        self.assertFalse(any(item.get("type") == "offline" for item in bob_copy))

        carol = self.login("Carol")
        mail = self.drain(carol, 1)
        offline = [item for item in mail if item.get("type") == "offline"]
        self.assertEqual(len(offline), 1)
        self.assertEqual(offline[0].get("group"), "networking")
        self.assertEqual(offline[0].get("text"), "hello there")
        self.assertEqual(mail[0].get("type"), "group")
        import io
        from contextlib import redirect_stdout

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            _print_message(offline[0])
        self.assertEqual(buffer.getvalue(), "[networking] offline Alice: hello there\n")

    def test_a_restarted_server_drops_stored_messages(self) -> None:
        port = free_port()
        store = subprocess.run(
            [sys.executable, "-c", _STORE, str(port)],
            cwd=str(SRC),
            env={**dict(**__import__("os").environ), "PYTHONPATH": str(SRC)},
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(store.returncode, 0, (store.stdout, store.stderr))
        self.assertIn("stored-ok", store.stdout)
        deliver = subprocess.run(
            [sys.executable, "-c", _DELIVER, str(port)],
            cwd=str(SRC),
            env={**dict(**__import__("os").environ), "PYTHONPATH": str(SRC)},
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(deliver.returncode, 0, (deliver.stdout, deliver.stderr))
        self.assertIn("restart-ok", deliver.stdout)


_STORE = r"""
import sys, threading, time
from classchat.client_core import open_session, send_text
from classchat.server import serve
port = int(sys.argv[1])
threading.Thread(target=serve, args=("127.0.0.1", port), daemon=True).start()
deadline = time.monotonic() + 5
session = None
while time.monotonic() < deadline:
    try:
        session = open_session("127.0.0.1", port)
        break
    except OSError:
        time.sleep(0.05)
reply = session.register("Alice")
if reply.get("text") != "registered":
    raise SystemExit(reply)
send_text(session, "Alice", "Bob", "gone")
stored = session.receive()
session.sock.close()
if stored.get("text") != "stored for Bob":
    raise SystemExit(stored)
print("stored-ok")
"""

_DELIVER = r"""
import socket, sys, threading, time
from classchat.client_core import open_session
from classchat.server import serve
port = int(sys.argv[1])
threading.Thread(target=serve, args=("127.0.0.1", port), daemon=True).start()
deadline = time.monotonic() + 5
session = None
while time.monotonic() < deadline:
    try:
        session = open_session("127.0.0.1", port)
        break
    except OSError:
        time.sleep(0.05)
reply = session.register("Bob")
if reply.get("text") != "registered":
    raise SystemExit(reply)
session.sock.settimeout(0.4)
try:
    extra = session.receive()
except (TimeoutError, socket.timeout):
    extra = None
session.sock.close()
if extra is not None:
    raise SystemExit(extra)
print("restart-ok")
"""


if __name__ == "__main__":
    import unittest

    unittest.main()
