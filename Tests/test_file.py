"""Bonus B file transfer."""

from __future__ import annotations

import base64

from harness import ChatTest

from classchat.cli import _handle_line, _print_message
from classchat.client_core import CHUNK_BYTES, MAX_FILE_BYTES, IncomingFiles, send_file


class FileTests(ChatTest):
    def test_bytes_match_and_a_second_copy_is_not_overwritten(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        source = self.workdir / "notes.txt"
        payload = b"hello file\n"
        source.write_bytes(payload)
        send_file(alice, "Alice", "Bob", str(source))
        message = self.recv(bob)
        self.assertEqual(message.get("type"), "file")
        self.assertEqual(message.get("filename"), "notes.txt")
        self.assertEqual(message.get("size"), len(payload))
        path = IncomingFiles().add(message)
        self.assertIsNotNone(path)
        assert path is not None
        self.assertEqual(path.as_posix(), "received/notes.txt")
        self.assertEqual(path.read_bytes(), payload)
        self.wait_log(f"Alice to Bob file notes.txt {len(payload)}")
        encoded = base64.standard_b64encode(payload)
        self.assertFalse(any(encoded.decode("ascii") in line for line in self.logs))

        send_file(alice, "Alice", "Bob", str(source))
        second = IncomingFiles().add(self.recv(bob))
        assert second is not None
        self.assertEqual(second.as_posix(), "received/notes-2.txt")
        self.assertEqual(second.read_bytes(), payload)
        self.assertEqual((self.workdir / "received" / "notes.txt").read_bytes(), payload)

    def test_empty_file_and_a_multi_chunk_file(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        empty = self.workdir / "empty.txt"
        empty.write_bytes(b"")
        send_file(alice, "Alice", "Bob", str(empty))
        saved = IncomingFiles().add(self.recv(bob))
        assert saved is not None
        self.assertEqual(saved.read_bytes(), b"")
        self.wait_log("Alice to Bob file empty.txt 0")

        wide = self.workdir / "wide.bin"
        payload = bytes(index % 256 for index in range(CHUNK_BYTES + 50))
        wide.write_bytes(payload)
        send_file(alice, "Alice", "Bob", str(wide))
        files = IncomingFiles()
        written = None
        for message in [self.recv(bob), self.recv(bob)]:
            written = files.add(message) or written
        assert written is not None
        self.assertEqual(written.read_bytes(), payload)
        self.wait_log(f"Alice to Bob file wide.bin {len(payload)}")
        self.assertEqual(
            [line for line in self.logs if line.startswith("Alice to Bob file wide.bin")],
            [f"Alice to Bob file wide.bin {len(payload)}"],
        )

    def test_oversize_file_and_offline_receiver_are_not_stored(self) -> None:
        alice = self.login("Alice")
        big = self.workdir / "big.bin"
        with big.open("wb") as handle:
            handle.seek(MAX_FILE_BYTES)
            handle.write(b"x")
        with self.assertRaises(ValueError) as raised:
            send_file(alice, "Alice", "Bob", str(big))
        self.assertEqual(str(raised.exception), "file is larger than 4 MiB")
        self.assertFalse(any("big.bin" in line for line in self.logs))

        note = self.workdir / "note.txt"
        note.write_bytes(b"abc")
        send_file(alice, "Alice", "Nina", str(note))
        reply = self.recv(alice)
        self.assertEqual(reply.get("text"), "receiver is not online")
        self.wait_log("Alice to Nina file failed")
        nina = self.login("Nina")
        self.assertEqual(self.drain(nina, 0.4), [])

    def test_bad_filename_is_rejected(self) -> None:
        alice = self.login("Alice")
        bob = self.login("Bob")
        alice.send(
            {
                "type": "file",
                "sender": "Alice",
                "receiver": "Bob",
                "filename": "../notes.txt",
                "size": 1,
                "index": 0,
                "count": 1,
                "text": "YQ==",
            }
        )
        self.assertEqual(self.recv(alice).get("text"), "bad file chunk")
        self.assertEqual(self.drain(bob, 0.3), [])

    def test_cli_file_command_writes_the_same_bytes(self) -> None:
        source = self.workdir / "my notes.txt"
        payload = b"spaced-path"
        source.write_bytes(payload)
        alice_proc, alice_out = self.start_cli()
        bob_proc, bob_out = self.start_cli()
        self.cli_send(alice_proc, "Alice")
        self.cli_send(bob_proc, "Bob")
        self.wait_output(alice_out, "registered")
        self.wait_output(bob_out, "registered")
        self.cli_send(alice_proc, f"/file Bob {source}")
        self.wait_output(bob_out, "file arrived: received/my notes.txt")
        saved = self.workdir / "received" / "my notes.txt"
        self.assertEqual(saved.read_bytes(), payload)
        joined = "".join(bob_out)
        self.assertNotIn(base64.standard_b64encode(payload).decode("ascii"), joined)
        self.wait_log(f"Alice to Bob file my notes.txt {len(payload)}")
        self.stop_cli(alice_proc)
        self.stop_cli(bob_proc)

    def test_missing_file_prints_and_leaves_the_session_open(self) -> None:
        import io
        from contextlib import redirect_stdout

        alice = self.login("Alice")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            _handle_line(alice, "Alice", "/file Bob")
            _handle_line(alice, "Alice", "/file Bob C:\\no\\such\\file.txt")
            _print_message({"type": "error", "text": "receiver is not online"})
        text = buffer.getvalue()
        self.assertIn("usage: /file RECEIVER PATH", text)
        self.assertIn("No such file", text)
        self.assertIn("receiver is not online", text)
        alice.send({"type": "direct", "status": "1", "sender": "Alice", "receiver": "Bob", "text": "still"})
        # Bob is offline, so this is stored rather than failing the socket.
        self.assertEqual(self.recv(alice).get("text"), "stored for Bob")


if __name__ == "__main__":
    unittest.main()
