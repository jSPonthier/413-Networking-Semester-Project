"""Command-line client. The main thread waits in select."""

from __future__ import annotations

import os
import selectors
import socket
import sys
import threading

from .client_core import (
    IncomingFiles,
    Session,
    open_session,
    send_file,
    send_group_add,
    send_group_create,
    send_group_leave,
    send_group_send,
    send_text,
)
from .crypto import DecryptError
from .protocol import ACK, DIRECT, FILE, GROUP, OFFLINE, BodyReader, ProtocolError


def run(host: str, port: int, gui: bool = False) -> None:
    """Connect, print the acknowledgement, then wait in select."""
    if gui:
        print("The windowed client is Stage 5. Run without --gui.", flush=True)
        raise SystemExit(1)

    try:
        session = open_session(host, port)
    except OSError as exc:
        print(exc, flush=True)
        raise SystemExit(1) from exc

    try:
        try:
            username = _register_username(session)
        except (ProtocolError, OSError) as exc:
            print(exc, flush=True)
            raise SystemExit(1) from exc
        print("receiver message:", flush=True)
        _select_loop(session, username)
    except KeyboardInterrupt:
        return
    finally:
        session.sock.close()


def _register_username(session: Session) -> str:
    """Ask for a one-word name until the server accepts it."""
    while True:
        try:
            username = input("username: ").strip()
        except EOFError:
            raise SystemExit(1) from None
        if username == "" or any(character.isspace() for character in username):
            print("username must be one word", flush=True)
            continue
        reply = session.register(username)
        if reply.get("type") == ACK:
            print(reply.get("text", ""), flush=True)
            return username
        _print_message(reply)


def _select_loop(session: Session, username: str) -> None:
    """Block in select until the server socket or the stdin socket is ready.

    Winsock select cannot wait on the console (WinError 10038), so a helper
    blocks in the stdin read and copies those bytes onto a socket pair.
    Ciphertext is split into frames here and decrypted. A partial frame stays
    buffered so this loop can return to select.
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
    reader = BodyReader()
    files = IncomingFiles()
    pending = bytearray()
    encoding = sys.stdin.encoding or "utf-8"
    sock = session.sock
    try:
        selector.register(sock, selectors.EVENT_READ, "server")
        selector.register(local, selectors.EVENT_READ, "stdin")
        while True:
            quit_after = False
            for key, _mask in selector.select():
                if key.data == "server":
                    chunk = sock.recv(4096)
                    if chunk == b"":
                        return
                    try:
                        for body in reader.feed(chunk):
                            _deliver(files, session.open_body(body))
                    except DecryptError:
                        print("message rejected", flush=True)
                        return
                else:
                    chunk = local.recv(4096)
                    if chunk:
                        pending.extend(chunk)
                    lines, quit_now = _take_lines(pending, encoding)
                    for line in lines:
                        _handle_line(session, username, line)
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


def _handle_line(session: Session, username: str, line: str) -> None:
    """Send one finished line. Group forms are handled before a direct split."""
    if line.startswith("#"):
        _send_hashed(session, username, line)
        return
    head = line.split(maxsplit=1)[0]
    if head == "/group":
        _send_slash_group(session, username, line)
        return
    if head == "/file":
        _send_file_command(session, username, line)
        return
    receiver, text = _split_command(line)
    if receiver is None or text is None:
        print("usage: receiver message", flush=True)
        return
    send_text(session, username, receiver, text)


def _send_hashed(session: Session, username: str, line: str) -> None:
    """``#networking hello there`` sends ``hello there`` to group ``networking``."""
    parts = line[1:].split(maxsplit=1)
    if len(parts) < 2 or parts[0] == "" or parts[1] == "":
        print("usage: #group message", flush=True)
        return
    send_group_send(session, username, parts[0], parts[1])


def _send_slash_group(session: Session, username: str, line: str) -> None:
    parts = line.split()
    if len(parts) == 3 and parts[1] == "create":
        send_group_create(session, username, parts[2])
        return
    if len(parts) == 4 and parts[1] == "add":
        send_group_add(session, username, parts[2], parts[3])
        return
    if len(parts) == 3 and parts[1] == "leave":
        send_group_leave(session, username, parts[2])
        return
    print("usage: /group create NAME", flush=True)
    print("usage: /group add NAME MEMBER", flush=True)
    print("usage: /group leave NAME", flush=True)


def _send_file_command(session: Session, username: str, line: str) -> None:
    """``/file Bob C:\\homework\\notes.txt`` sends that file to Bob."""
    parts = line.split(maxsplit=2)
    if len(parts) < 3 or parts[1] == "" or parts[2] == "":
        print("usage: /file RECEIVER PATH", flush=True)
        return
    try:
        send_file(session, username, parts[1], parts[2])
    except (ValueError, FileNotFoundError) as exc:
        print(exc, flush=True)


def _deliver(files: IncomingFiles, message: dict) -> None:
    if message.get("type") == FILE:
        _accept_file(files, message)
        return
    _print_message(message)


def _accept_file(files: IncomingFiles, message: dict) -> None:
    try:
        path = files.add(message)
    except ValueError as exc:
        print(exc, flush=True)
        return
    if path is not None:
        print(f"file arrived: {path.as_posix()}", flush=True)


def _split_command(line: str) -> tuple[str, str] | tuple[None, None]:
    """Split ``Bob hello there`` into a receiver and the rest of the line."""
    parts = line.split(maxsplit=1)
    if len(parts) < 2 or parts[0] == "" or parts[1] == "":
        return None, None
    return parts[0], parts[1]


def _print_message(message: dict) -> None:
    if message.get("type") == GROUP:
        _print_group(message)
        return
    if message.get("type") == OFFLINE:
        _print_offline(message)
        return
    if message.get("type") == DIRECT:
        print(f"{message.get('sender', '')}: {message.get('text', '')}", flush=True)
    elif "text" in message:
        print(message["text"], flush=True)
    else:
        print(message, flush=True)


def _print_offline(message: dict) -> None:
    sender = message.get("sender", "")
    text = message.get("text", "")
    group = message.get("group", "")
    if message.get("action") == "send" and isinstance(group, str) and group != "":
        print(f"[{group}] offline {sender}: {text}", flush=True)
        return
    print(f"offline {sender}: {text}", flush=True)


def _print_group(message: dict) -> None:
    action = message.get("action")
    group = message.get("group", "")
    if not isinstance(group, str):
        group = ""
    if action == "send":
        print(f"[{group}] {message.get('sender', '')}: {message.get('text', '')}", flush=True)
    elif action == "roster":
        members = message.get("members", [])
        if isinstance(members, list):
            shown = ", ".join(str(member) for member in members)
        else:
            shown = ""
        print(f"[{group}] members: {shown}", flush=True)
    elif action == "left":
        print(f"[{group}] you left", flush=True)
    else:
        print(message, flush=True)
