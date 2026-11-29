"""Bonus A group chat, through the session API and the command line."""

from __future__ import annotations

from harness import ChatTest

from classchat.cli import _handle_line, _print_message
from classchat.client_core import send_group_send


class GroupTests(ChatTest):
    def test_members_see_the_message_and_a_non_member_does_not(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        dave = self.login("Dave")
        _handle_line(alice, "Alice", "/group create networking")
        created = self.recv(alice)
        self.assertEqual(created.get("action"), "roster")
        self.assertEqual(created.get("members"), ["Alice"])
        self.wait_log("Alice created group networking")

        _handle_line(alice, "Alice", "/group add networking Bob")
        self.recv(alice)
        self.assertEqual(self.recv(bob).get("members"), ["Alice", "Bob"])

        _handle_line(alice, "Alice", "#networking hello there")
        echoed = self.recv(alice)
        self.assertEqual(echoed.get("type"), "group")
        self.assertEqual(echoed.get("text"), "hello there")
        self.assertEqual(self.recv(bob).get("text"), "hello there")
        self.assertEqual(self.drain(dave, 0.3), [])
        self.wait_log("Alice to group networking")
        self.assertNotIn("hello there", "\n".join(self.logs))

    def test_leave_and_a_second_create(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        _handle_line(alice, "Alice", "/group create networking")
        self.recv(alice)
        _handle_line(alice, "Alice", "/group add networking Bob")
        self.recv(alice)
        self.recv(bob)
        _handle_line(alice, "Alice", "/group leave networking")
        left = self.drain(alice)
        self.assertTrue(any(item.get("action") == "left" for item in left))
        roster = self.recv(bob)
        self.assertEqual(roster.get("members"), ["Bob"])
        send_group_send(alice, "Alice", "networking", "after")
        denied = self.recv(alice)
        self.assertEqual(denied.get("text"), "not a member of networking")
        self.assertEqual(self.drain(bob, 0.3), [])

        _handle_line(bob, "Bob", "/group leave networking")
        self.drain(bob)
        _handle_line(alice, "Alice", "/group create networking")
        again = self.recv(alice)
        self.assertEqual(again.get("text"), "group already exists")

    def test_cli_prints_the_group_transcript(self) -> None:
        alice_proc, alice_out = self.start_cli()
        bob_proc, bob_out = self.start_cli()
        self.cli_send(alice_proc, "Alice")
        self.cli_send(bob_proc, "Bob")
        self.wait_output(alice_out, "registered")
        self.wait_output(bob_out, "registered")
        self.cli_send(alice_proc, "/group create networking")
        self.cli_send(alice_proc, "/group add networking Bob")
        self.wait_output(bob_out, "[networking] members: Alice, Bob")
        self.cli_send(alice_proc, "#networking hello there")
        self.wait_output(alice_out, "[networking] Alice: hello there")
        self.wait_output(bob_out, "[networking] Alice: hello there")
        self.wait_log("Alice to group networking")
        self.stop_cli(alice_proc)
        self.stop_cli(bob_proc)

    def test_usage_lines_do_not_send(self) -> None:
        import io
        from contextlib import redirect_stdout

        alice = self.login("Alice")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            _handle_line(alice, "Alice", "#networking")
            _handle_line(alice, "Alice", "/group add networking")
            _handle_line(alice, "Alice", "Bob")
            _print_message(
                {
                    "type": "group",
                    "action": "send",
                    "group": "networking",
                    "sender": "Alice",
                    "text": "hi",
                }
            )
        text = buffer.getvalue()
        self.assertIn("usage: #group message", text)
        self.assertIn("usage: /group add NAME MEMBER", text)
        self.assertIn("usage: receiver message", text)
        self.assertIn("[networking] Alice: hi", text)
        self.assertEqual(self.drain(alice, 0.3), [])


if __name__ == "__main__":
    unittest.main()
