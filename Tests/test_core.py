"""Registration, direct relay, and the listening socket."""

from __future__ import annotations

import subprocess
import sys
import time

from harness import SRC, ChatTest, free_port, wait_until

from classchat.server import serve


class CoreTests(ChatTest):
    def test_direct_message_both_directions(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        from classchat.client_core import send_text

        send_text(alice, "Alice", "Bob", "hello bob")
        incoming = self.recv(bob)
        self.assertEqual(incoming.get("type"), "direct")
        self.assertEqual(incoming.get("sender"), "Alice")
        self.assertEqual(incoming.get("text"), "hello bob")
        self.assertEqual(incoming.get("status"), "1")
        self.wait_log("Alice to Bob")

        send_text(bob, "Bob", "Alice", "hello alice")
        reply = self.recv(alice)
        self.assertEqual(reply.get("text"), "hello alice")
        self.assertEqual(reply.get("sender"), "Bob")
        self.wait_log("Bob to Alice")

    def test_a_third_client_does_not_receive_a_direct_message(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        carol = self.login("Carol")
        from classchat.client_core import send_text

        send_text(alice, "Alice", "Bob", "private")
        self.assertEqual(self.recv(bob).get("text"), "private")
        self.assertEqual(self.drain(carol, 0.3), [])

    def test_blank_receiver_is_an_error_and_is_not_stored(self) -> None:
        alice = self.login("Alice")
        alice.send(
            {
                "type": "direct",
                "status": "1",
                "sender": "Alice",
                "receiver": "",
                "text": "nope",
            }
        )
        reply = self.recv(alice)
        self.assertEqual(reply.get("text"), "receiver is blank")
        self.wait_log("Alice to (blank) failed")
        bob = self.login("Bob")
        self.assertEqual(self.drain(bob, 0.3), [])

    def test_username_rules_and_reuse_after_disconnect(self) -> None:
        alice = self.login("Alice")
        from classchat.client_core import open_session

        other = open_session("127.0.0.1", self.port)
        self.sessions.append(other)
        refused = other.register("Alice")
        self.assertEqual(refused.get("text"), "username taken")
        self.assertIsNone(other.aes_key)
        spaced = other.register("Ann Marie")
        self.assertEqual(spaced.get("text"), "username must be one word")
        self.assertIsNone(other.aes_key)
        blank = other.register("   ")
        self.assertIn(blank.get("text"), ("username cannot be blank", "username must be one word"))

        alice.sock.close()
        self.sessions.remove(alice)
        wait_until(lambda: "Alice left" in self.logs, 3)
        again = other.register("Alice")
        self.assertEqual(again.get("text"), "registered")
        self.assertIsNotNone(other.aes_key)

    def test_a_second_server_cannot_bind_the_same_port(self) -> None:
        port = free_port()
        proc = subprocess.Popen(
            [
                sys.executable,
                str(SRC / "main.py"),
                "server",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            assert proc.stdout is not None
            deadline = time.monotonic() + 5
            output = ""
            while time.monotonic() < deadline and "listening on" not in output:
                line = proc.stdout.readline()
                if not line:
                    break
                output += line
            self.assertIn("listening on", output)
            with self.assertRaises(SystemExit):
                serve("127.0.0.1", port)
        finally:
            proc.kill()
            proc.wait(timeout=3)
            if proc.stdout is not None:
                proc.stdout.close()


if __name__ == "__main__":
    unittest.main()
