"""Bonus D encryption on the wire, in the command line, and in the window."""

from __future__ import annotations

import socket
import time

import tkinter as tk

from harness import ChatTest, pump

from classchat.client_core import send_text
from classchat.crypto import encrypt
from classchat.gui import ClientApp
from classchat.protocol import read_message, send_message, write_body
import classchat.client_core as core
import classchat.server as server


class EncryptionTests(ChatTest):
    def setUp(self) -> None:
        self.captured: list[bytes] = []
        real = write_body

        def tap(sock: socket.socket, body: bytes) -> None:
            self.captured.append(bytes(body))
            real(sock, body)

        core.write_body = tap
        server.write_body = tap
        super().setUp()

    def tearDown(self) -> None:
        core.write_body = write_body
        server.write_body = write_body
        super().tearDown()

    def test_direct_text_is_not_in_the_ciphertext(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        self.assertNotEqual(alice.aes_key, bob.aes_key)
        before = len(self.captured)
        send_text(alice, "Alice", "Bob", "unique-secret-phrase")
        incoming = self.recv(bob)
        self.assertEqual(incoming.get("text"), "unique-secret-phrase")
        self.assertFalse(any(b"unique-secret-phrase" in body for body in self.captured[before:]))
        self.wait_log("Alice to Bob")
        self.assertFalse(any("BEGIN" in line for line in self.logs))

    def test_a_tampered_frame_drops_the_client(self) -> None:
        alice = self.login("Alice")
        assert alice.aes_key is not None
        wire = encrypt(alice.aes_key, b'{"type":"direct","text":"nope"}')
        damaged = bytearray(wire)
        damaged[20] ^= 0x01
        write_body(alice.sock, bytes(damaged))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and "decrypt failed for Alice" not in self.logs:
            time.sleep(0.02)
        self.assertIn("decrypt failed for Alice", self.logs)
        alice.sock.settimeout(0.5)
        try:
            leftover = alice.sock.recv(32)
        except (TimeoutError, socket.timeout):
            leftover = b""
        self.assertNotIn(b"nope", leftover)

    def test_a_bad_public_key_does_not_take_the_name(self) -> None:
        raw = socket.socket()
        self.addCleanup(raw.close)
        raw.connect(("127.0.0.1", self.port))
        send_message(raw, {"type": "register", "username": "Cara", "public_key": "not-a-key"})
        raw.settimeout(2)
        rejected = read_message(raw)
        self.assertEqual(rejected.get("text"), "invalid public key")
        cara = self.login("Cara")
        self.assertEqual(cara.aes_key is None, False)

    def test_cli_shows_plaintext_that_was_encrypted_on_the_wire(self) -> None:
        alice_proc, alice_out = self.start_cli()
        bob_proc, bob_out = self.start_cli()
        self.cli_send(alice_proc, "Alice")
        self.cli_send(bob_proc, "Bob")
        self.wait_output(alice_out, "registered")
        self.wait_output(bob_out, "registered")
        before = len(self.captured)
        self.cli_send(alice_proc, "Bob unique-secret-phrase")
        self.wait_output(bob_out, "Alice: unique-secret-phrase")
        self.assertNotIn("unique-secret-phrase", "".join(self.logs))
        self.assertGreater(len(self.captured), before)
        wire = b"".join(self.captured[before:])
        self.assertNotIn(b"unique-secret-phrase", wire)
        self.stop_cli(alice_proc)
        self.stop_cli(bob_proc)

    def test_gui_shows_plaintext_and_rejects_a_tampered_frame(self) -> None:
        root = tk.Tk()
        root.withdraw()
        app = ClientApp(root, "127.0.0.1", self.port)
        try:
            app.name_var.set("Eve")
            app.connect()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and app.status_var.get() != "registered":
                pump(root, 0.05)
            self.assertEqual(app.status_var.get(), "registered")

            gina = self.login("Gina")
            before = len(self.captured)
            send_text(gina, "Gina", "Eve", "unique-secret-phrase")
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and "Gina: unique-secret-phrase" not in app.transcript.get("1.0", "end"):
                pump(root, 0.05)
            transcript = app.transcript.get("1.0", "end")
            self.assertIn("Gina: unique-secret-phrase", transcript)
            self.assertGreater(len(self.captured), before)
            self.assertNotIn(b"unique-secret-phrase", b"".join(self.captured[before:]))

            with server._clients_lock:
                peer = server._by_name["Eve"].sock
            current = server.write_body
            flipped = {"done": False}

            def corrupt(sock: socket.socket, body: bytes) -> None:
                if sock is peer and not flipped["done"] and len(body) > 20:
                    damaged = bytearray(body)
                    damaged[20] ^= 0x01
                    body = bytes(damaged)
                    flipped["done"] = True
                current(sock, body)

            server.write_body = corrupt
            send_text(gina, "Gina", "Eve", "after-reject")
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and app.status_var.get() != "message rejected":
                pump(root, 0.05)
            self.assertTrue(flipped["done"])
            self.assertEqual(app.status_var.get(), "message rejected")
            self.assertNotIn("after-reject", app.transcript.get("1.0", "end"))
        finally:
            if root.winfo_exists():
                app.close()


if __name__ == "__main__":
    import unittest

    unittest.main()
