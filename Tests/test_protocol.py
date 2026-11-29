"""Framing and the command-line parser."""

from __future__ import annotations

import socket
import unittest

from harness import SRC, free_port  # noqa: E402

import sys

sys.path.insert(0, str(SRC))

from classchat.protocol import (  # noqa: E402
    BodyReader,
    MessageReader,
    ProtocolError,
    decode,
    direct_message,
    encode,
    json_bytes,
    read_body,
    read_message,
    write_body,
)
from main import main  # noqa: E402


class ProtocolTests(unittest.TestCase):
    def test_direct_message_shape(self) -> None:
        message = direct_message("Alice", "Bob", "hello")
        self.assertEqual(
            message,
            {
                "type": "direct",
                "status": "1",
                "sender": "Alice",
                "receiver": "Bob",
                "text": "hello",
            },
        )

    def test_frame_round_trip_on_a_socket_pair(self) -> None:
        left, right = socket.socketpair()
        try:
            write_body(left, json_bytes({"type": "ack", "text": "registered"}))
            self.assertEqual(read_message(right), {"type": "ack", "text": "registered"})
            encoded = encode({"type": "direct", "text": "hi"})
            left.sendall(encoded)
            self.assertEqual(read_body(right), encoded[4:])
            self.assertEqual(decode(encoded[4:]), {"type": "direct", "text": "hi"})
        finally:
            left.close()
            right.close()

    def test_partial_reads_stay_buffered(self) -> None:
        message = {"type": "direct", "text": "partial"}
        frame = encode(message)
        bodies = BodyReader()
        self.assertEqual(bodies.feed(frame[:3]), [])
        self.assertEqual(bodies.feed(frame[3:]), [frame[4:]])
        reader = MessageReader()
        self.assertEqual(reader.feed(frame[:5]), [])
        self.assertEqual(reader.feed(frame[5:]), [message])

    def test_bad_json_is_a_protocol_error(self) -> None:
        left, right = socket.socketpair()
        try:
            write_body(left, b"not-json")
            with self.assertRaises(ProtocolError):
                read_message(right)
        finally:
            left.close()
            right.close()

    def test_closed_socket_before_a_full_frame(self) -> None:
        left, right = socket.socketpair()
        left.sendall(b"\x00\x00")
        left.close()
        with self.assertRaises(ProtocolError):
            read_body(right)
        right.close()

    def test_port_must_be_in_range(self) -> None:
        with self.assertRaises(SystemExit):
            main(["client", "--host", "127.0.0.1", "--port", "0"])
        with self.assertRaises(SystemExit):
            main(["client", "--host", "127.0.0.1", "--port", "65536"])
        with self.assertRaises(SystemExit):
            main(["server", "--host", "127.0.0.1", "--port", "nope"])
        with self.assertRaises(SystemExit):
            main(["client", "--port", str(free_port())])


if __name__ == "__main__":
    unittest.main()
