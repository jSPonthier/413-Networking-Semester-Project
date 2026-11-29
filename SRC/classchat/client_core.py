"""Socket operations for one ClassChat client.

The command-line client and, later, the window both call this module.
It does not read stdin and it does not print.
"""

from __future__ import annotations

import socket

from .protocol import ACK, ProtocolError, direct_message, read_message, send_message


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


def send_text(sock: socket.socket, text: str) -> None:
    """Frame one typed line. Names are filled in by a later stage."""
    send_message(sock, direct_message("", "", text))


def receive(sock: socket.socket) -> dict:
    """Read one reply frame."""
    return read_message(sock)
