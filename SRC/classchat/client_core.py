"""Socket operations for one ClassChat client.

The command-line client and, later, the window both call this module.
It does not read stdin and it does not print.
"""

from __future__ import annotations

import socket

from .protocol import ACK, REGISTER, MessageReader, ProtocolError, direct_message, read_message, send_message


def connect(host: str, port: int) -> socket.socket:
    """Open a blocking TCP connection. A refused connection propagates."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect((host, port))
    except OSError:
        sock.close()
        raise
    return sock


def receive_ack(sock: socket.socket) -> dict:
    """Read the server's first frame. It must be an acknowledgement."""
    message = read_message(sock)
    if message.get("type") != ACK:
        raise ProtocolError(f"expected ack, got {message}")
    return message


def send_register(sock: socket.socket, username: str) -> None:
    """Send the username the user typed."""
    send_message(sock, {"type": REGISTER, "username": username})


def send_text(sock: socket.socket, sender: str, receiver: str, text: str) -> None:
    """Frame one direct message. The names and the text come from the caller."""
    send_message(sock, direct_message(sender, receiver, text))


def receive(sock: socket.socket) -> dict:
    """Read one reply frame."""
    return read_message(sock)


def recv_ready(sock: socket.socket, reader: MessageReader) -> list[dict] | None:
    """Read one ready chunk. ``None`` means the peer closed the connection.

    ``select`` has already reported ``sock`` readable, so this is a single
    ``recv``. An unfinished frame stays in ``reader`` and is not returned.
    """
    chunk = sock.recv(4096)
    if chunk == b"":
        return None
    return reader.feed(chunk)
