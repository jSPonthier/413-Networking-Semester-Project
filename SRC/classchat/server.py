"""Threaded server: the main thread accepts, one thread per client."""

from __future__ import annotations

import socket
import sys
import threading

from .protocol import ACK, ProtocolError, direct_message, read_message, send_message

LISTEN_BACKLOG = 8

# Socket -> accept address. Stage 4 replaces the socket key with a username.
# The lock is the one later stages will use for the group map and offline store.
_clients: dict[socket.socket, tuple] = {}
_clients_lock = threading.Lock()


def serve(host: str, port: int) -> None:
    """Bind, then accept clients until the listening socket stops.

    Host and port come from the command line. Each accepted socket is handled
    on its own thread. The lock guards the client map only, not the socket reads.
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
        _clients[conn] = address
        print(f"client joined from {address}", flush=True)


def _handle_client(conn: socket.socket, address: tuple) -> None:
    """Acknowledge, then echo frames to this socket only."""
    try:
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
    except (ProtocolError, ConnectionError, OSError):
        pass
    finally:
        _forget(conn, address)


def _forget(conn: socket.socket, address: tuple) -> None:
    with _clients_lock:
        present = _clients.pop(conn, None) is not None
        if present:
            print(f"client left from {address}", flush=True)
    try:
        conn.close()
    except OSError:
        pass
