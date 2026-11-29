"""Threaded relay: the main thread accepts, one thread per client."""

from __future__ import annotations

import socket
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from .client_core import MAX_FILE_BYTES
from .crypto import DecryptError, decrypt, encrypt, load_public_key, wrap_aes_key
from .protocol import (
    ACK,
    DIRECT,
    ERROR,
    FILE,
    GROUP,
    KEY_EXCHANGE,
    OFFLINE,
    REGISTER,
    ProtocolError,
    decode,
    json_bytes,
    read_body,
    read_message,
    send_message,
    write_body,
)

LISTEN_BACKLOG = 8


class _Client:
    """One accepted socket. ``username`` is set only after register succeeds."""

    def __init__(self, sock: socket.socket, address: tuple) -> None:
        self.sock = sock
        self.address = address
        self.username: str | None = None
        self.aes_key: bytes | None = None
        self.secure = False
        self.send_lock = threading.Lock()


# Socket -> connection, including clients that have not registered yet.
# Username -> connection, for clients online right now.
# Group name -> member usernames. A member may be offline. An empty set stays
# so the name remains taken for the life of this process.
_clients: dict[socket.socket, _Client] = {}
_by_name: dict[str, _Client] = {}
_groups: dict[str, set[str]] = {}
# Recipient username -> direct and group objects waiting for the next register.
# Process memory only. A restart drops the lists.
_offline: dict[str, list[dict]] = {}
_clients_lock = threading.Lock()
_log_listeners: list[Callable[[str], None]] = []
_log_listeners_lock = threading.Lock()


def add_log_listener(listener: Callable[[str], None]) -> None:
    """Receive each server log line. The callback must not call this module."""
    with _log_listeners_lock:
        _log_listeners.append(listener)


def online_names() -> list[str]:
    """Usernames that have registered and not yet left."""
    with _clients_lock:
        return sorted(_by_name)


def _log(line: str) -> None:
    print(line, flush=True)
    with _log_listeners_lock:
        listeners = list(_log_listeners)
    for listener in listeners:
        listener(line)


def serve(host: str, port: int) -> None:
    """Bind, then accept clients until the listening socket stops.

    Host and port come from the command line. Each accepted socket is handled
    on its own thread. The lock guards the client maps, not the socket reads.
    """
    listening = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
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
        listening.listen(LISTEN_BACKLOG)
    except OSError as exc:
        _log(str(exc))
        listening.close()
        raise SystemExit(1) from exc

    _log(f"listening on {host}:{port}")
    try:
        while True:
            try:
                conn, address = listening.accept()
            except KeyboardInterrupt:
                break
            except OSError:
                break
            _register(conn, address)
            worker = threading.Thread(
                target=_handle_client,
                args=(conn, address),
                name=f"client-{address[1]}",
                daemon=False,
            )
            try:
                worker.start()
            except RuntimeError:
                _forget(conn, address)
                raise
    except KeyboardInterrupt:
        return
    finally:
        listening.close()
        with _clients_lock:
            open_sockets = list(_clients)
        for conn in open_sockets:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _register(conn: socket.socket, address: tuple) -> None:
    with _clients_lock:
        _clients[conn] = _Client(conn, address)
        _log(f"client joined from {address}")


def _handle_client(conn: socket.socket, address: tuple) -> None:
    """Read frames for this socket. Relay only after its username is online."""
    try:
        while True:
            message = _read_frame(conn, address)
            if message is None:
                return
            if _username_of(conn) is None:
                _handle_register(conn, message)
            elif message.get("type") == GROUP:
                _group(conn, message)
            elif message.get("type") == FILE:
                _file(conn, message)
            else:
                _relay(conn, message)
    except (ProtocolError, ConnectionError, OSError):
        pass
    finally:
        _forget(conn, address)


def _read_frame(conn: socket.socket, address: tuple) -> dict | None:
    """Plaintext until the session is up, then AES-GCM. ``None`` means drop."""
    client = _client_of(conn)
    if client is None or not client.secure or client.aes_key is None:
        return read_message(conn)
    body = read_body(conn)
    try:
        plain = decrypt(client.aes_key, body)
    except DecryptError:
        name = client.username if client.username is not None else "unknown"
        _log(f"decrypt failed for {name}")
        _forget(conn, address)
        return None
    return decode(plain)


def _username_of(conn: socket.socket) -> str | None:
    with _clients_lock:
        client = _clients.get(conn)
        if client is None:
            return None
        return client.username


def _handle_register(conn: socket.socket, message: dict) -> None:
    client = _client_of(conn)
    if client is None:
        return
    if message.get("type") != REGISTER:
        _send(client, _error("register first"))
        return
    username = message.get("username", "")
    if not isinstance(username, str):
        username = ""
    else:
        username = username.strip()
    pem = message.get("public_key", "")
    try:
        public_key = load_public_key(pem)
    except ValueError:
        _send(client, _error("invalid public key"))
        return
    with _clients_lock:
        failure = _claim_failure(conn, username)
        if failure is None:
            try:
                aes_key, wrapped = wrap_aes_key(public_key)
            except (ValueError, TypeError):
                failure = "invalid public key"
            else:
                current = _clients.get(conn)
                if current is None:
                    return
                current.username = username
                current.aes_key = aes_key
                _by_name[username] = current
                _log(f"{username} registered")
                send_message(current.sock, {"type": KEY_EXCHANGE, "key": wrapped})
                send_message(current.sock, {"type": ACK, "text": "registered"})
                current.secure = True
    if failure is not None:
        _send(client, _error(failure))
        return
    # The ack is already on the wire. Rosters and stored messages are ciphertext.
    _send_joined_rosters(username)
    _deliver_offline(username)


def _claim_failure(conn: socket.socket, username: str) -> str | None:
    """Caller holds ``_clients_lock``. Check the name and do not publish it."""
    if username.strip() == "":
        return "username cannot be blank"
    if any(character.isspace() for character in username):
        return "username must be one word"
    current = _clients.get(conn)
    if current is None:
        return "connection closed"
    if current.username is not None:
        return "already registered"
    if username in _by_name:
        return "username taken"
    return None


def _group(conn: socket.socket, message: dict) -> None:
    """Create, add, leave, or send. Membership changes fan out after the lock."""
    origin = _client_of(conn)
    if origin is None or origin.username is None:
        return
    username = origin.username
    action = message.get("action")
    if action == "create":
        _group_create(origin, username, message)
    elif action == "add":
        _group_add(origin, username, message)
    elif action == "leave":
        _group_leave(origin, username, message)
    elif action == "send":
        _group_send(origin, username, message)
    else:
        _send(origin, _error("unknown group action"))


def _group_create(origin: _Client, username: str, message: dict) -> None:
    group = _one_word(message.get("group"))
    if group is None:
        _send(origin, _error("group name must be one word"))
        return
    with _clients_lock:
        if group in _groups:
            taken = True
            members: list[str] = []
            online: list[_Client] = []
        else:
            taken = False
            _groups[group] = {username}
            members = sorted(_groups[group])
            online = _online_members(members)
            _log(f"{username} created group {group}")
    if taken:
        _send(origin, _error("group already exists"))
        return
    _send_roster(group, members, online)


def _group_add(origin: _Client, username: str, message: dict) -> None:
    group = _one_word(message.get("group"))
    if group is None:
        _send(origin, _error("group name must be one word"))
        return
    member = _one_word(message.get("member"))
    if member is None:
        raw = message.get("member", "")
        if isinstance(raw, str) and raw.strip() != "":
            _send(origin, _error("member name must be one word"))
        else:
            _send(origin, _error("member name is blank"))
        return
    with _clients_lock:
        current = _groups.get(group)
        if current is None:
            outcome = "missing"
            members = []
            online = []
        elif username not in current:
            outcome = "outsider"
            members = []
            online = []
        elif member in current:
            outcome = "already"
            members = []
            online = []
        else:
            outcome = "added"
            current.add(member)
            members = sorted(current)
            online = _online_members(members)
            _log(f"{username} added {member} to {group}")
    if outcome == "missing":
        _send(origin, _error("no such group"))
        return
    if outcome == "outsider":
        _send(origin, _error(f"not a member of {group}"))
        return
    if outcome == "already":
        _send(origin, _error(f"{member} is already in {group}"))
        return
    _send_roster(group, members, online)


def _group_leave(origin: _Client, username: str, message: dict) -> None:
    group = _one_word(message.get("group"))
    if group is None:
        _send(origin, _error("group name must be one word"))
        return
    with _clients_lock:
        current = _groups.get(group)
        if current is None:
            outcome = "missing"
            members = []
            online = []
            leaver = None
        elif username not in current:
            outcome = "outsider"
            members = []
            online = []
            leaver = None
        else:
            outcome = "left"
            current.remove(username)
            members = sorted(current)
            online = _online_members(members)
            leaver = _by_name.get(username)
            _log(f"{username} left group {group}")
    if outcome == "missing":
        _send(origin, _error("no such group"))
        return
    if outcome == "outsider":
        _send(origin, _error(f"not a member of {group}"))
        return
    _send_roster(group, members, online)
    if leaver is not None:
        try:
            _send(leaver, _group_left(group))
        except OSError:
            pass


def _group_send(origin: _Client, username: str, message: dict) -> None:
    group = _one_word(message.get("group"))
    if group is None:
        _send(origin, _error("group name must be one word"))
        return
    with _clients_lock:
        current = _groups.get(group)
        if current is None:
            outcome = "missing"
            online = []
            offline: list[str] = []
        elif username not in current:
            outcome = "outsider"
            online = []
            offline = []
        else:
            outcome = "ok"
            online = []
            offline = []
            for name in sorted(current):
                client = _by_name.get(name)
                if client is None:
                    offline.append(name)
                else:
                    online.append(client)
    if outcome == "missing":
        _send(origin, _error("no such group"))
        return
    if outcome == "outsider":
        _send(origin, _error(f"not a member of {group}"))
        return
    text = message.get("text", "")
    if not isinstance(text, str) or text.strip() == "":
        _send(origin, _error("message is blank"))
        return
    _log(f"{username} to group {group}")
    for client in online:
        try:
            _send(client, message)
        except OSError:
            pass
    if offline:
        with _clients_lock:
            for name in offline:
                _offline.setdefault(name, []).append(dict(message))
        names = ", ".join(offline)
        _send(origin, {"type": ACK, "text": f"stored for {names}"})
        _log(f"{username} to group {group} stored {names}")


def _send_joined_rosters(username: str) -> None:
    """After the registration ack, open groups this user already belongs to."""
    with _clients_lock:
        client = _by_name.get(username)
        if client is None:
            return
        pending = [
            (group, sorted(members))
            for group, members in _groups.items()
            if username in members
        ]
    for group, members in sorted(pending):
        try:
            _send(client, _group_roster(group, members))
        except OSError:
            return


def _send_roster(group: str, members: list[str], online: list[_Client]) -> None:
    roster = _group_roster(group, members)
    for client in online:
        try:
            _send(client, roster)
        except OSError:
            pass


def _online_members(members: list[str]) -> list[_Client]:
    """Caller holds ``_clients_lock``. One client per online member, name order."""
    online: list[_Client] = []
    for name in members:
        client = _by_name.get(name)
        if client is not None:
            online.append(client)
    return online


def _group_roster(group: str, members: list[str]) -> dict:
    return {
        "type": GROUP,
        "action": "roster",
        "group": group,
        "members": list(members),
        "sender": "server",
    }


def _group_left(group: str) -> dict:
    return {"type": GROUP, "action": "left", "group": group, "sender": "server"}


def _one_word(value: object) -> str | None:
    """A username or group name: non-blank after strip, with no whitespace inside."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if name == "" or any(character.isspace() for character in name):
        return None
    return name


def _file(conn: socket.socket, message: dict) -> None:
    """Forward one file chunk. An offline receiver is an error and is not stored."""
    origin = _client_of(conn)
    if origin is None or origin.username is None:
        return
    sender = origin.username
    receiver = message.get("receiver", "")
    if not isinstance(receiver, str) or receiver.strip() == "":
        _send(origin, _error("receiver is blank"))
        _log(f"{sender} to (blank) file failed")
        return
    receiver = receiver.strip()
    filename = _safe_filename(message.get("filename"))
    size = _usable_int(message.get("size"))
    index = _usable_int(message.get("index"))
    count = _usable_int(message.get("count"))
    if (
        filename is None
        or size is None
        or index is None
        or count is None
        or size < 0
        or count < 1
        or index < 0
        or index >= count
    ):
        _send(origin, _error("bad file chunk"))
        return
    if size > MAX_FILE_BYTES:
        _send(origin, _error("file is larger than 4 MiB"))
        return
    with _clients_lock:
        target = _by_name.get(receiver)
    if target is None:
        _send(origin, _error("receiver is not online"))
        _log(f"{sender} to {receiver} file failed")
        return
    try:
        _send(target, message)
    except OSError:
        _log(f"{sender} to {receiver} file failed")
        _send(origin, _error("receiver is not online"))
        return
    if index == 0:
        _log(f"{sender} to {receiver} file {filename} {size}")


def _safe_filename(value: object) -> str | None:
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


def _relay(conn: socket.socket, message: dict) -> None:
    """Forward one direct object, or tell the sender why it was not delivered."""
    origin = _client_of(conn)
    if origin is None:
        return
    if message.get("type") != DIRECT:
        _send(origin, _error("expected direct"))
        return
    sender = _as_text(message.get("sender", ""))
    receiver = _as_text(message.get("receiver", ""))
    if receiver.strip() == "":
        _send(origin, _error("receiver is blank"))
        _log(f"{sender} to (blank) failed")
        return
    with _clients_lock:
        target = _by_name.get(receiver)
    if target is None:
        with _clients_lock:
            _offline.setdefault(receiver, []).append(dict(message))
        _send(origin, {"type": ACK, "text": f"stored for {receiver}"})
        _log(f"{sender} to {receiver} stored")
        return
    try:
        _send(target, message)
    except OSError:
        _log(f"{sender} to {receiver} failed")
        _send(origin, _error("receiver is not online"))
        return
    _log(f"{sender} to {receiver}")


def _deliver_offline(username: str) -> None:
    """Send stored messages after the registration ack. Do not put them back."""
    with _clients_lock:
        client = _by_name.get(username)
        pending = _offline.pop(username, [])
    if client is None:
        return
    for item in pending:
        outgoing = dict(item)
        outgoing["type"] = OFFLINE
        try:
            _send(client, outgoing)
        except OSError:
            return


def _forget(conn: socket.socket, address: tuple) -> None:
    with _clients_lock:
        client = _clients.pop(conn, None)
        if client is None:
            return
        if client.username is not None and _by_name.get(client.username) is client:
            del _by_name[client.username]
        username = client.username
        _log(f"client left from {address}")
        if username is not None:
            _log(f"{username} left")
    with client.send_lock:
        try:
            conn.close()
        except OSError:
            pass


def _client_of(conn: socket.socket) -> _Client | None:
    with _clients_lock:
        return _clients.get(conn)


def _send(client: _Client, message: dict) -> None:
    with client.send_lock:
        if client.secure and client.aes_key is not None:
            write_body(client.sock, encrypt(client.aes_key, json_bytes(message)))
        else:
            send_message(client.sock, message)


def _error(text: str) -> dict:
    return {"type": ERROR, "text": text}


def _as_text(value: object) -> str:
    if isinstance(value, str):
        return value
    return ""
