"""Windowed client and server, including the bonus controls."""

from __future__ import annotations

import time

import tkinter as tk

from harness import ChatTest, pump

from classchat.client_core import send_file, send_text
from classchat.gui import ClientApp, ServerApp
import classchat.gui as gui_module


class GuiServerTests(ChatTest):
    def test_online_list_shows_a_registered_client(self) -> None:
        # ServerApp binds its own listening socket, so do not also require the
        # fixture listener. Use a port the fixture is not using.
        from harness import free_port

        port = free_port()
        root = tk.Tk()
        root.withdraw()
        app = ServerApp(root, "127.0.0.1", port)
        try:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and "listening on" not in app.log.get("1.0", "end"):
                pump(root, 0.05)
            self.assertIn("listening on", app.log.get("1.0", "end"))
            from classchat.client_core import open_session

            session = open_session("127.0.0.1", port)
            self.sessions.append(session)
            self.assertEqual(session.register("Alice").get("text"), "registered")
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and "Alice" not in app.names.get(0, "end"):
                pump(root, 0.05)
            self.assertIn("Alice", app.names.get(0, "end"))
            self.assertIn("Alice registered", app.log.get("1.0", "end"))
        finally:
            if root.winfo_exists():
                app.close()


class GuiClientTests(ChatTest):
    def _app(self, name: str) -> tuple[tk.Tk, ClientApp]:
        root = tk.Tk()
        root.withdraw()
        app = ClientApp(root, "127.0.0.1", self.port)
        app.name_var.set(name)
        app.connect()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and app.status_var.get() != "registered":
            pump(root, 0.05)
        self.assertEqual(app.status_var.get(), "registered", app.status_var.get())
        return root, app

    def test_direct_message_is_local_and_incoming(self) -> None:
        root, alice = self._app("Alice")
        bob = self.login("Bob")
        try:
            self.assertEqual(str(alice.name_entry.cget("state")), "disabled")
            alice.recipient_var.set("Bob")
            alice.message_var.set("from the window")
            alice.send()
            self.assertEqual(self.recv(bob).get("text"), "from the window")
            self.assertIn("You to Bob: from the window", alice.transcript.get("1.0", "end"))
            send_text(bob, "Bob", "Alice", "from the session")
            deadline = time.monotonic() + 4
            while (
                time.monotonic() < deadline
                and "Bob: from the session" not in alice.transcript.get("1.0", "end")
            ):
                pump(root, 0.05)
            self.assertIn("Bob: from the session", alice.transcript.get("1.0", "end"))
        finally:
            if root.winfo_exists():
                alice.close()

    def test_group_window_create_send_and_leave(self) -> None:
        root, alice = self._app("Alice")
        bob = self.login("Bob")
        try:
            alice.group_var.set("   ")
            alice.create_group()
            self.assertEqual(alice.status_var.get(), "group name must be one word")

            alice.group_var.set("networking")
            alice.create_group()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and "networking" not in alice._group_windows:
                pump(root, 0.05)
            window = alice._group_windows.get("networking")
            self.assertIsNotNone(window)
            assert window is not None
            window.top.withdraw()
            self.assertEqual(tuple(window.members.get(0, "end")), ("Alice",))

            window.member_var.set("Bob")
            window.add_member()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and tuple(window.members.get(0, "end")) != ("Alice", "Bob"):
                pump(root, 0.05)
            self.assertEqual(tuple(window.members.get(0, "end")), ("Alice", "Bob"))
            self.assertEqual(self.recv(bob).get("action"), "roster")

            window.message_var.set("   ")
            window.send()
            self.assertEqual(window.status_var.get(), "message is blank")

            window.message_var.set("hello group")
            window.send()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and "[Alice]: hello group" not in window.transcript_text():
                pump(root, 0.05)
            body = window.transcript_text()
            self.assertEqual(body.count("[Alice]: hello group"), 1)
            self.assertNotIn("hello group", alice.transcript.get("1.0", "end"))
            echoed = self.recv(bob)
            self.assertEqual(echoed.get("type"), "group")
            self.assertEqual(echoed.get("text"), "hello group")

            window._request_leave()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and "networking" in alice._group_windows:
                pump(root, 0.05)
            self.assertNotIn("networking", alice._group_windows)
        finally:
            if root.winfo_exists():
                alice.close()

    def test_file_button_and_an_incoming_file(self) -> None:
        root, bob = self._app("Bob")
        alice = self.login("Alice")
        source = self.workdir / "gui-send.txt"
        source.write_bytes(b"from-gui")
        original_dialog = gui_module.filedialog.askopenfilename
        try:
            bob.recipient_var.set("")
            called = {"dialog": False}

            def _fail_dialog(**_kwargs):
                called["dialog"] = True
                return ""

            gui_module.filedialog.askopenfilename = _fail_dialog
            bob.choose_file()
            self.assertEqual(bob.status_var.get(), "Choose a recipient first.")
            self.assertFalse(called["dialog"])

            bob.recipient_var.set("Alice")
            gui_module.filedialog.askopenfilename = lambda **_kwargs: str(source)
            bob.choose_file()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and bob.status_var.get() != "sent gui-send.txt to Alice":
                pump(root, 0.05)
            self.assertEqual(bob.status_var.get(), "sent gui-send.txt to Alice")
            message = self.recv(alice)
            saved = __import__("classchat.client_core", fromlist=["IncomingFiles"]).IncomingFiles().add(message)
            assert saved is not None
            self.assertEqual(saved.read_bytes(), b"from-gui")

            incoming = self.workdir / "gui-recv.txt"
            incoming.write_bytes(b"to-gui")
            send_file(alice, "Alice", "Bob", str(incoming))
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and "file arrived: received/gui-recv.txt" not in bob.transcript.get("1.0", "end"):
                pump(root, 0.05)
            transcript = bob.transcript.get("1.0", "end")
            self.assertIn("file arrived: received/gui-recv.txt", transcript)
            self.assertNotIn("dG8tZ3Vp", transcript)
            self.assertEqual((self.workdir / "received" / "gui-recv.txt").read_bytes(), b"to-gui")
            self.assertEqual(bob.status_var.get(), "file arrived: received/gui-recv.txt")
        finally:
            gui_module.filedialog.askopenfilename = original_dialog
            if root.winfo_exists():
                bob.close()

    def test_offline_direct_and_group_lines(self) -> None:
        alice = self.login("Alice")
        from classchat.cli import _handle_line

        _handle_line(alice, "Alice", "/group create networking")
        self.recv(alice)
        send_text(alice, "Alice", "Gina", "from-alice")
        self.assertEqual(self.recv(alice).get("text"), "stored for Gina")
        _handle_line(alice, "Alice", "/group add networking Hank")
        self.drain(alice, 0.4)
        _handle_line(alice, "Alice", "#networking saved")
        self.drain(alice, 0.4)

        root, gina = self._app("Gina")
        hank = None
        try:
            deadline = time.monotonic() + 4
            while (
                time.monotonic() < deadline
                and "offline Alice: from-alice" not in gina.transcript.get("1.0", "end")
            ):
                pump(root, 0.05)
            transcript = gina.transcript.get("1.0", "end")
            self.assertIn("offline Alice: from-alice", transcript)
            self.assertNotIn("\nAlice: from-alice\n", "\n" + transcript)

            hank_root = tk.Toplevel(root)
            hank = ClientApp(hank_root, "127.0.0.1", self.port)
            hank.root.withdraw()
            hank.name_var.set("Hank")
            hank.connect()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and "networking" not in hank._group_windows:
                pump(root, 0.05)
            window = hank._group_windows.get("networking")
            self.assertIsNotNone(window)
            assert window is not None
            window.top.withdraw()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and "offline Alice: saved" not in window.transcript_text():
                pump(root, 0.05)
            self.assertIn("[networking] offline Alice: saved", window.transcript_text())
            self.assertNotIn("offline Alice: saved", hank.transcript.get("1.0", "end"))
        finally:
            if hank is not None:
                try:
                    hank.close()
                except tk.TclError:
                    pass
            if root.winfo_exists():
                gina.close()


if __name__ == "__main__":
    import unittest

    unittest.main()
