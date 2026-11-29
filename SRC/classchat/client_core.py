"""Socket operations for one ClassChat client.

The command-line client and, later, the window both call this module.
It does not read stdin and it does not print.
"""

from __future__ import annotations

import base64
import binascii
import os
import socket
from pathlib import Path

from .crypto import decrypt, encrypt, generate_rsa, unwrap_aes_key
from .protocol import (
    ACK,
    ERROR,
    FILE,
    GROUP,
    KEY_EXCHANGE,
    REGISTER,
    MessageReader,
    ProtocolError,
    decode,
    direct_message,
    json_bytes,
    read_body,
    read_message,
    send_message,
    write_body,
)

MAX_FILE_BYTES = 4 * 1024 * 1024
CHUNK_BYTES = 48 * 1024


def connect(host: str, port: int) -> socket.socket:
    """Open a blocking TCP connection. A refused connection propagates."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect((host, port))
    except OSError:
        sock.close()
        raise
    return sock


class Session:
    """One connection: the socket, the RSA private key, and the AES key."""

    def __init__(self, sock: socket.socket, private_key: object, public_pem: str) -> None:
        self.sock = sock
        self._private = private_key
        self._public_pem = public_pem
        self.aes_key: bytes | None = None

    def register(self, username: str) -> dict:
        """Plaintext register, then key exchange, then the registration ack.

        An ``error`` is returned with ``aes_key`` still unset so the caller can
        try another name on this same session. After an ack, ``send`` and
        ``receive`` use ciphertext.
        """
        send_message(
            self.sock,
            {"type": REGISTER, "username": username, "public_key": self._public_pem},
        )
        first = read_message(self.sock)
        if first.get("type") == ERROR:
            return first
        if first.get("type") != KEY_EXCHANGE:
            raise ProtocolError("expected key_exchange")
        wrapped = first.get("key")
        if not isinstance(wrapped, str):
            raise ProtocolError("invalid key exchange")
        try:
            unwrapped = unwrap_aes_key(self._private, wrapped)
        except ValueError as exc:
            raise ProtocolError("invalid key exchange") from exc
        ack = read_message(self.sock)
        if ack.get("type") != ACK:
            raise ProtocolError("expected ack")
        self.aes_key = unwrapped
        return ack

    def send(self, message: dict) -> None:
        """Write one object. Ciphertext after the registration ack."""
        if self.aes_key is None:
            send_message(self.sock, message)
            return
        write_body(self.sock, encrypt(self.aes_key, json_bytes(message)))

    def receive(self) -> dict:
        """Read one object. Ciphertext after the registration ack."""
        return self.open_body(read_body(self.sock))

    def open_body(self, body: bytes) -> dict:
        """Decrypt one complete body when the AES key is set, then parse JSON."""
        if self.aes_key is None:
            return decode(body)
        return decode(decrypt(self.aes_key, body))


def open_session(host: str, port: int) -> Session:
    """Connect and generate an RSA key pair. Nothing is sent."""
    sock = connect(host, port)
    try:
        private_key, public_pem = generate_rsa()
    except Exception:
        sock.close()
        raise
    return Session(sock, private_key, public_pem)


def receive_ack(sock: socket.socket) -> dict:
    """Read the server's first frame. It must be an acknowledgement."""
    message = read_message(sock)
    if message.get("type") != ACK:
        raise ProtocolError(f"expected ack, got {message}")
    return message


def send_register(sock: socket.socket, username: str) -> None:
    """Send the username the user typed."""
    send_message(sock, {"type": REGISTER, "username": username})


def send_text(session: Session, sender: str, receiver: str, text: str) -> None:
    """Frame one direct message. The names and the text come from the caller."""
    session.send(direct_message(sender, receiver, text))


def send_group_create(session: Session, sender: str, group: str) -> None:
    """Ask the server to create ``group`` with ``sender`` as its first member."""
    session.send({"type": GROUP, "action": "create", "group": group, "sender": sender})


def send_group_add(session: Session, sender: str, group: str, member: str) -> None:
    """Ask the server to add ``member`` to ``group``. ``member`` may be offline."""
    session.send(
        {
            "type": GROUP,
            "action": "add",
            "group": group,
            "member": member,
            "sender": sender,
        }
    )


def send_group_leave(session: Session, sender: str, group: str) -> None:
    """Ask the server to remove ``sender`` from ``group``."""
    session.send({"type": GROUP, "action": "leave", "group": group, "sender": sender})


def send_group_send(session: Session, sender: str, group: str, text: str) -> None:
    """Frame one group message. The server copies it to every online member."""
    session.send(
        {
            "type": GROUP,
            "action": "send",
            "group": group,
            "sender": sender,
            "text": text,
        }
    )


def send_file(session: Session, sender: str, receiver: str, path: str) -> None:
    """Send every chunk of ``path``. A file over the cap is not started.

    ``FileNotFoundError`` propagates. A file larger than ``MAX_FILE_BYTES``
    raises ``ValueError`` and leaves the socket unused for this transfer.
    """
    file_path = Path(path)
    filename = safe_filename(file_path.name)
    if filename is None:
        raise ValueError("bad file chunk")
    pieces: list[bytes] = []
    total = 0
    with file_path.open("rb") as handle:
        while True:
            piece = handle.read(CHUNK_BYTES)
            if not piece:
                break
            total += len(piece)
            if total > MAX_FILE_BYTES:
                raise ValueError("file is larger than 4 MiB")
            pieces.append(piece)
    if not pieces:
        pieces = [b""]
    count = len(pieces)
    for index, piece in enumerate(pieces):
        session.send(
            {
                "type": FILE,
                "sender": sender,
                "receiver": receiver,
                "filename": filename,
                "size": total,
                "index": index,
                "count": count,
                "text": base64.standard_b64encode(piece).decode("ascii"),
            }
        )


class IncomingFiles:
    """Reassemble one sender's file chunks and write them under ``received/``."""

    def __init__(self) -> None:
        self._partial: dict[tuple[str, str, int, int], dict[int, bytes]] = {}

    def add(self, message: dict) -> Path | None:
        """Return the written path once every chunk is present, else ``None``.

        A bad chunk or a completed file whose bytes do not match ``size``
        raises ``ValueError`` and is not kept.
        """
        filename = safe_filename(message.get("filename"))
        sender = message.get("sender")
        size = _usable_int(message.get("size"))
        index = _usable_int(message.get("index"))
        count = _usable_int(message.get("count"))
        text = message.get("text", "")
        if (
            not isinstance(sender, str)
            or sender.strip() == ""
            or filename is None
            or size is None
            or index is None
            or count is None
            or size < 0
            or size > MAX_FILE_BYTES
            or count < 1
            or index < 0
            or index >= count
            or not isinstance(text, str)
        ):
            raise ValueError("bad file chunk")
        try:
            raw = _decode_chunk(text)
        except ValueError:
            raise ValueError("bad file chunk") from None
        key = (sender, filename, size, count)
        if index == 0:
            chunks = {0: raw}
            self._partial[key] = chunks
        else:
            chunks = self._partial.setdefault(key, {})
            chunks[index] = raw
        if any(position not in chunks for position in range(count)):
            return None
        data = b"".join(chunks[position] for position in range(count))
        self._partial.pop(key, None)
        if len(data) != size:
            raise ValueError("bad file chunk")
        return _write_received(filename, data)


def safe_filename(value: object) -> str | None:
    """A single path segment: no directory, no ``..``, no slash."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if name in ("", ".", ".."):
        return None
    if "/" in name or "\\" in name or ".." in name:
        return None
    if Path(name).name != name:
        return None
    return name


def _usable_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _decode_chunk(text: str) -> bytes:
    if text == "":
        return b""
    try:
        return base64.standard_b64decode(text, validate=True)
    except TypeError:
        try:
            raw = base64.standard_b64decode(text)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("bad file chunk") from exc
        if base64.standard_b64encode(raw).decode("ascii") != text:
            raise ValueError("bad file chunk")
        return raw
    except (ValueError, binascii.Error) as exc:
        raise ValueError("bad file chunk") from exc


def _write_received(filename: str, data: bytes) -> Path:
    """Write ``data`` without replacing a file that is already there."""
    directory = Path("received")
    directory.mkdir(parents=True, exist_ok=True)
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    number = 1
    while True:
        if number == 1:
            candidate = directory / filename
        else:
            candidate = directory / f"{stem}-{number}{suffix}"
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        try:
            descriptor = os.open(str(candidate), flags)
        except FileExistsError:
            number += 1
            continue
        try:
            view = memoryview(data)
            while view:
                wrote = os.write(descriptor, view)
                view = view[wrote:]
        finally:
            os.close(descriptor)
        return candidate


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
