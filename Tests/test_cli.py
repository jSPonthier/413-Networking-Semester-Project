"""Command-line client against a live server."""

from __future__ import annotations

from harness import ChatTest, ROOT


class CliTests(ChatTest):
    def test_import_boundary_for_the_crypto_package(self) -> None:
        offenders = []
        for path in (ROOT / "SRC").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "import cryptography" in text or "from cryptography" in text:
                offenders.append(path.name)
        self.assertEqual(offenders, ["crypto.py"])

    def test_two_cli_clients_exchange_a_direct_message(self) -> None:
        alice_proc, alice_out = self.start_cli()
        bob_proc, bob_out = self.start_cli()
        self.cli_send(alice_proc, "Alice")
        self.cli_send(bob_proc, "Bob")
        self.wait_output(alice_out, "registered")
        self.wait_output(bob_out, "registered")
        self.cli_send(alice_proc, "Bob Hi, do you know how TCP works?")
        self.wait_output(bob_out, "Alice: Hi, do you know how TCP works?")
        self.wait_log("Alice to Bob")
        self.cli_send(bob_proc, "Alice I do")
        self.wait_output(alice_out, "Bob: I do")
        self.wait_log("Bob to Alice")
        joined = "".join(bob_out)
        self.assertNotIn("offline Alice:", joined)
        self.stop_cli(alice_proc)
        self.stop_cli(bob_proc)

    def test_cli_receives_an_offline_message_after_register(self) -> None:
        alice_proc, alice_out = self.start_cli()
        self.cli_send(alice_proc, "Alice")
        self.wait_output(alice_out, "registered")
        self.cli_send(alice_proc, "Bob first")
        self.wait_output(alice_out, "stored for Bob")
        self.cli_send(alice_proc, "Bob second")
        self.wait_output(alice_out, "stored for Bob")
        self.wait_log("Alice to Bob stored")

        bob_proc, bob_out = self.start_cli()
        self.cli_send(bob_proc, "Bob")
        self.wait_output(bob_out, "registered")
        self.wait_output(bob_out, "offline Alice: first")
        self.wait_output(bob_out, "offline Alice: second")
        registered_at = "".join(bob_out).find("registered")
        first_at = "".join(bob_out).find("offline Alice: first")
        second_at = "".join(bob_out).find("offline Alice: second")
        self.assertLess(registered_at, first_at)
        self.assertLess(first_at, second_at)
        self.stop_cli(alice_proc)
        self.stop_cli(bob_proc)

    def test_cli_and_gui_exchange_both_ways(self) -> None:
        import time
        import tkinter as tk

        from harness import pump
        from classchat.gui import ClientApp

        bob_proc, bob_out = self.start_cli()
        self.cli_send(bob_proc, "Bob")
        self.wait_output(bob_out, "registered")

        root = tk.Tk()
        root.withdraw()
        alice = ClientApp(root, "127.0.0.1", self.port)
        try:
            alice.name_var.set("Alice")
            alice.connect()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and alice.status_var.get() != "registered":
                pump(root, 0.05)
            self.assertEqual(alice.status_var.get(), "registered")
            alice.recipient_var.set("Bob")
            alice.message_var.set("from-gui")
            alice.send()
            self.wait_output(bob_out, "Alice: from-gui")

            self.cli_send(bob_proc, "Alice from-cli")
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and "Bob: from-cli" not in alice.transcript.get("1.0", "end"):
                pump(root, 0.05)
            self.assertIn("Bob: from-cli", alice.transcript.get("1.0", "end"))
            self.wait_log("Alice to Bob")
            self.wait_log("Bob to Alice")
        finally:
            if root.winfo_exists():
                alice.close()
            self.stop_cli(bob_proc)


if __name__ == "__main__":
    import unittest

    unittest.main()
