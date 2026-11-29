"""Threaded relay: the main thread accepts, one thread per client."""

from __future__ import annotations

import socket
import sys
import threading

from .protocol import ACK, DIRECT, ERROR, REGISTER, ProtocolError, read_message, send_message

LISTEN_BACKLOG = 8


class _Client:
    """One accepted socket. ``username`` is set only after register succeeds."""

    def __init__(self, sock: socket.socket, address: tuple) -> None:
        self.sock = sock
        self.address = address
        self.username: str | None = None
        self.send_lock = threading.Lock()


# Socket -> connection, including clients that have not registered yet.
# Username -> connection, for clients online right now.
# The lock is the one later stages will use for the group map and offline store.
_clients: dict[socket.socket, _Client] = {}
_by_name: dict[str, _Client] = {}
_clients_lock = threading.Lock()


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
        print(exc, flush=True)
        listening.close()
        raise SystemExit(1) from exc

    print(f"listening on {host}:{port}", flush=True)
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
        print(f"client joined from {address}", flush=True)


def _handle_client(conn: socket.socket, address: tuple) -> None:
    """Read frames for this socket. Relay only after its username is online."""
    try:
        while True:
            message = read_message(conn)
            if _username_of(conn) is None:
                _handle_register(conn, message)
            else:
                _relay(conn, message)
    except (ProtocolError, ConnectionError, OSError):
        pass
    finally:
        _forget(conn, address)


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
    failure = _claim_name(conn, username)
    if failure is not None:
        _send(client, _error(failure))
        return
    _send(client, {"type": ACK, "text": "registered"})


def _claim_name(conn: socket.socket, username: str) -> str | None:
    """Publish ``username`` for this socket. Return an error text, or None."""
    if username.strip() == "":
        return "username cannot be blank"
    if any(character.isspace() for character in username):
        return "username must be one word"
    with _clients_lock:
        client = _clients.get(conn)
        if client is None:
            return "connection closed"
        if client.username is not None:
            return "already registered"
        if username in _by_name:
            return "username taken"
        client.username = username
        _by_name[username] = client
        print(f"{username} registered", flush=True)
        return None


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
        print(f"{sender} to (blank) failed", flush=True)
        return
    with _clients_lock:
        target = _by_name.get(receiver)
    if target is None:
        _send(origin, _error("receiver is not online"))
        print(f"{sender} to {receiver} failed", flush=True)
        return
    try:
        _send(target, message)
    except OSError:
        print(f"{sender} to {receiver} failed", flush=True)
        _send(origin, _error("receiver is not online"))
        return
    print(f"{sender} to {receiver}", flush=True)


def _forget(conn: socket.socket, address: tuple) -> None:
    with _clients_lock:
        client = _clients.pop(conn, None)
        if client is None:
            return
        if client.username is not None and _by_name.get(client.username) is client:
            del _by_name[client.username]
        username = client.username
        print(f"client left from {address}", flush=True)
        if username is not None:
            print(f"{username} left", flush=True)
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
        send_message(client.sock, message)


def _error(text: str) -> dict:
    return {"type": ERROR, "text": text}


def _as_text(value: object) -> str:
    if isinstance(value, str):
        return value
    return ""
