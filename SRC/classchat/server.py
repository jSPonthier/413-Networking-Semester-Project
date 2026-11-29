"""Stage 1 server: one blocking TCP client, then a reply for each line."""

from __future__ import annotations

import socket
import sys

from .protocol import ACK, ProtocolError, direct_message, read_message, send_message


def serve(host: str, port: int) -> None:
    """Bind, accept one client, acknowledge, then echo each framed line.

    Host and port come from the command line. The accepted socket is handled
    on this thread. A later stage loops on accept and starts a thread per client.
    """
    listening = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    conn = None
    try:
        # One listener owns the port. A second server must fail while this one
        # is running, and a later process must be able to bind the port again
        # after this socket closes. On Windows, SO_REUSEADDR allows the second
        # live bind, so the exclusive option is what matches those two rules.
        if sys.platform == "win32":
            listening.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listening.bind((host, port))
        listening.listen(1)
        print(f"listening on {host}:{port}", flush=True)
        conn, address = listening.accept()
        print(f"client joined from {address}", flush=True)
        send_message(conn, {"type": ACK, "text": "connected"})
        while True:
            message = read_message(conn)
            text = message.get("text", "")
            print(f"received: {text}", flush=True)
            receiver = message.get("receiver", "")
            if not isinstance(receiver, str):
                receiver = ""
            if not isinstance(text, str):
                text = str(text)
            send_message(conn, direct_message("server", receiver, text))
    except (ProtocolError, ConnectionError, OSError) as exc:
        if conn is None:
            print(exc, flush=True)
            raise SystemExit(1) from exc
        print("client left", flush=True)
    finally:
        if conn is not None:
            conn.close()
        listening.close()
