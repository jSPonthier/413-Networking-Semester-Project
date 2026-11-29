"""Blocking command-line client. Stage 2 replaces this loop with select."""

from __future__ import annotations

from .client_core import connect, receive, receive_ack, send_text
from .protocol import ProtocolError


def run(host: str, port: int, gui: bool = False) -> None:
    """Connect, print the acknowledgement, then exchange one line at a time."""
    if gui:
        print("The windowed client is Stage 5. Run without --gui.", flush=True)
        raise SystemExit(1)

    try:
        sock = connect(host, port)
    except OSError as exc:
        print(exc, flush=True)
        raise SystemExit(1) from exc

    try:
        try:
            ack = receive_ack(sock)
        except (ProtocolError, OSError) as exc:
            print(exc, flush=True)
            raise SystemExit(1) from exc
        print(ack.get("text", ""), flush=True)
        while True:
            try:
                line = input()
            except EOFError:
                break
            if line == "":
                break
            send_text(sock, line)
            reply = receive(sock)
            if "text" in reply:
                print(reply["text"], flush=True)
            else:
                print(reply, flush=True)
    except KeyboardInterrupt:
        return
    finally:
        sock.close()
