"""Command-line client. The main thread waits in select."""

from __future__ import annotations

import os
import selectors
import socket
import sys
import threading

from .client_core import connect, recv_ready, receive_ack, send_text
from .protocol import MessageReader, ProtocolError


def run(host: str, port: int, gui: bool = False) -> None:
    """Connect, print the acknowledgement, then wait in select."""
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
        _select_loop(sock)
    except KeyboardInterrupt:
        return
    finally:
        sock.close()


def _select_loop(sock: socket.socket) -> None:
    """Block in select until the server socket or the stdin socket is ready.

    Winsock select cannot wait on the console (WinError 10038), so a helper
    blocks in the stdin read and copies those bytes onto a socket pair.
    """
    local, remote = socket.socketpair()
    pump = threading.Thread(
        target=_forward_stdin,
        args=(remote,),
        name="stdin",
        daemon=True,
    )
    pump.start()
    selector = selectors.DefaultSelector()
    reader = MessageReader()
    pending = bytearray()
    encoding = sys.stdin.encoding or "utf-8"
    try:
        selector.register(sock, selectors.EVENT_READ, "server")
        selector.register(local, selectors.EVENT_READ, "stdin")
        while True:
            quit_after = False
            for key, _mask in selector.select():
                if key.data == "server":
                    messages = recv_ready(sock, reader)
                    if messages is None:
                        return
                    for message in messages:
                        _print_message(message)
                else:
                    chunk = local.recv(4096)
                    if chunk:
                        pending.extend(chunk)
                    lines, quit_now = _take_lines(pending, encoding)
                    for line in lines:
                        send_text(sock, line)
                    if quit_now or not chunk:
                        quit_after = True
            if quit_after:
                return
    except (ProtocolError, OSError) as exc:
        print(exc, flush=True)
        raise SystemExit(1) from exc
    finally:
        selector.close()
        local.close()
        remote.close()
        sock.close()


def _forward_stdin(destination: socket.socket) -> None:
    """Block in one stdin read and write that chunk to the selector socket.

    ``buffer.read`` would wait until its buffer filled or the pipe closed, so a
    short line would never be forwarded. One ``os.read`` returns the bytes the
    operating system has ready.
    """
    try:
        while True:
            chunk = os.read(sys.stdin.fileno(), 1024)
            if not chunk:
                break
            destination.sendall(chunk)
    except OSError:
        return
    finally:
        try:
            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _take_lines(pending: bytearray, encoding: str) -> tuple[list[str], bool]:
    """Pull complete lines out of ``pending``. A blank line asks to quit."""
    lines: list[str] = []
    while True:
        newline = pending.find(b"\n")
        if newline < 0:
            return lines, False
        raw = bytes(pending[:newline])
        del pending[: newline + 1]
        text = raw.decode(encoding, errors="replace").rstrip("\r")
        if text == "":
            return lines, True
        lines.append(text)


def _print_message(message: dict) -> None:
    if "text" in message:
        print(message["text"], flush=True)
    else:
        print(message, flush=True)
