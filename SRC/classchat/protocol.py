"""Length-prefixed JSON frames for ClassChat.

TCP is a byte stream. Every message on the wire is a 4-byte big-endian length
followed by one UTF-8 JSON object. The reader keeps calling recv until it has
that many bytes, then parses one object. A short recv is not a message.
"""

from __future__ import annotations

import json
import socket
import struct

HEADER_LENGTH = 4
_HEADER = struct.Struct(">I")

# Names reserved by the protocol. Later stages add fields; the frame stays this.
REGISTER = "register"
ACK = "ack"
ERROR = "error"
DIRECT = "direct"
GROUP = "group"
FILE = "file"
OFFLINE = "offline"
KEY_EXCHANGE = "key_exchange"

MESSAGE_TYPES = (
    REGISTER,
    ACK,
    ERROR,
    DIRECT,
    GROUP,
    FILE,
    OFFLINE,
    KEY_EXCHANGE,
)


class ProtocolError(Exception):
    """The bytes were not one complete UTF-8 JSON object."""


def direct_message(sender: str, receiver: str, text: str, status: str = "1") -> dict:
    """Build the direct-chat object. ``status`` stays a string, as in the assignment."""
    return {
        "type": DIRECT,
        "status": str(status),
        "sender": sender,
        "receiver": receiver,
        "text": text,
    }


def json_bytes(message: dict) -> bytes:
    """UTF-8 JSON for one object, without the length prefix."""
    if not isinstance(message, dict):
        raise ProtocolError("message must be a JSON object")
    try:
        body = json.dumps(message).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError("message is not JSON-serializable") from exc
    if len(body) > 0xFFFFFFFF:
        raise ProtocolError("message is longer than a 4-byte length can declare")
    return body


def encode(message: dict) -> bytes:
    """Return one frame: 4-byte big-endian length, then UTF-8 JSON."""
    body = json_bytes(message)
    return _HEADER.pack(len(body)) + body


def write_body(sock: socket.socket, body: bytes) -> None:
    """Write one frame whose body is already bytes. The body may be ciphertext."""
    if len(body) > 0xFFFFFFFF:
        raise ProtocolError("message is longer than a 4-byte length can declare")
    sock.sendall(_HEADER.pack(len(body)) + body)


def read_body(sock: socket.socket) -> bytes:
    """Read one frame body. The caller decrypts it when the session is up."""
    header = _recv_exact(sock, HEADER_LENGTH)
    (length,) = _HEADER.unpack(header)
    return _recv_exact(sock, length)


def decode(body: bytes) -> dict:
    """Parse the JSON object that followed a length header."""
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError("frame is not one UTF-8 JSON object") from exc
    if not isinstance(value, dict):
        raise ProtocolError("frame JSON must be an object")
    return value


def send_message(sock: socket.socket, message: dict) -> None:
    """Write one plaintext JSON frame. ``sendall`` finishes a partial send."""
    write_body(sock, json_bytes(message))


def read_message(sock: socket.socket) -> dict:
    """Read one plaintext JSON frame.

    This does not read past that frame, so the next message stays in the
    socket buffer. A closed connection before the frame is complete raises
    ``ProtocolError`` instead of returning a partial object.
    """
    return decode(read_body(sock))


class BodyReader:
    """Turn arbitrary ``recv`` chunks into whole frame bodies.

    The body is not parsed. A short read stays buffered and is not returned.
    """

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        if data:
            self._buffer.extend(data)
        bodies: list[bytes] = []
        while len(self._buffer) >= HEADER_LENGTH:
            (length,) = _HEADER.unpack_from(self._buffer, 0)
            frame_end = HEADER_LENGTH + length
            if len(self._buffer) < frame_end:
                break
            body = bytes(self._buffer[HEADER_LENGTH:frame_end])
            del self._buffer[:frame_end]
            bodies.append(body)
        return bodies


class MessageReader:
    """Turn arbitrary ``recv`` chunks into whole messages.

    Bytes past the last complete frame stay buffered. ``feed`` returns only
    objects whose declared length has fully arrived.
    """

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[dict]:
        if data:
            self._buffer.extend(data)
        messages: list[dict] = []
        while len(self._buffer) >= HEADER_LENGTH:
            (length,) = _HEADER.unpack_from(self._buffer, 0)
            frame_end = HEADER_LENGTH + length
            if len(self._buffer) < frame_end:
                break
            body = bytes(self._buffer[HEADER_LENGTH:frame_end])
            del self._buffer[:frame_end]
            messages.append(decode(body))
        return messages


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    parts: list[bytes] = []
    remaining = count
    while remaining:
        chunk = sock.recv(remaining)
        if not chunk:
            raise ProtocolError("connection closed before the declared message was complete")
        parts.append(chunk)
        remaining -= len(chunk)
    return b"".join(parts)
