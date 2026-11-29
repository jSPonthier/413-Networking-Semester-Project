"""Shared setup for the ClassChat tests.

Run from the repository root:

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "SRC"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from classchat.client_core import open_session  # noqa: E402
from classchat.protocol import BodyReader  # noqa: E402
from classchat.server import add_log_listener, serve  # noqa: E402
import classchat.server as server_module  # noqa: E402


def free_port() -> int:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


def reset_state() -> None:
    """Drop in-memory clients, groups, and offline mail from a previous test."""
    with server_module._log_listeners_lock:
        server_module._log_listeners.clear()
    with server_module._clients_lock:
        sockets = [client.sock for client in server_module._clients.values()]
        server_module._clients.clear()
        server_module._by_name.clear()
        server_module._groups.clear()
        server_module._offline.clear()
    for sock in sockets:
        try:
            sock.close()
        except OSError:
            pass


def pump(root, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not root.winfo_exists():
            return
        root.update()
        time.sleep(0.02)


def wait_until(predicate, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(0.05)
    raise AssertionError(last)


class ChatTest(unittest.TestCase):
    """One server process-thread, a temp directory, and helpers for both UIs."""

    def setUp(self) -> None:
        reset_state()
        self._old_cwd = Path.cwd()
        self._tmp = tempfile.TemporaryDirectory(prefix="classchat-test-")
        self.workdir = Path(self._tmp.name)
        os.chdir(self.workdir)
        self.logs: list[str] = []
        add_log_listener(self.logs.append)
        self.port = free_port()
        self.sessions = []
        self.processes: list[subprocess.Popen] = []
        threading.Thread(
            target=serve,
            args=("127.0.0.1", self.port),
            daemon=True,
        ).start()
        wait_until(lambda: any(line.startswith("listening on") for line in self.logs), 3)

    def tearDown(self) -> None:
        for proc in self.processes:
            self.stop_cli(proc)
        for session in self.sessions:
            try:
                session.sock.close()
            except OSError:
                pass
        os.chdir(self._old_cwd)
        self._tmp.cleanup()
        reset_state()

    def login(self, name: str):
        session = open_session("127.0.0.1", self.port)
        self.sessions.append(session)
        reply = session.register(name)
        self.assertEqual(reply.get("type"), "ack", reply)
        self.assertEqual(reply.get("text"), "registered", reply)
        self.assertIsNotNone(session.aes_key)
        return session

    def recv(self, session, timeout: float = 3.0) -> dict:
        session.sock.settimeout(timeout)
        try:
            return session.receive()
        finally:
            session.sock.settimeout(None)

    def drain(self, session, timeout: float = 0.6) -> list[dict]:
        found: list[dict] = []
        reader = BodyReader()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            ready, _, _ = select.select([session.sock], [], [], remaining)
            if not ready:
                break
            chunk = session.sock.recv(4096)
            if chunk == b"":
                break
            for body in reader.feed(chunk):
                found.append(session.open_body(body))
        return found

    def wait_log(self, text: str, timeout: float = 3.0) -> None:
        wait_until(lambda: text in self.logs, timeout)

    def start_cli(self) -> tuple[subprocess.Popen, list[str]]:
        proc = subprocess.Popen(
            [
                sys.executable,
                str(SRC / "main.py"),
                "client",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            cwd=self.workdir,
        )
        lines: list[str] = []

        def _read() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.append(line)

        threading.Thread(target=_read, daemon=True).start()
        self.processes.append(proc)
        return proc, lines

    def cli_send(self, proc: subprocess.Popen, line: str) -> None:
        assert proc.stdin is not None
        proc.stdin.write(line + "\n")
        proc.stdin.flush()

    def wait_output(self, lines: list[str], needle: str, timeout: float = 8.0) -> None:
        wait_until(lambda: any(needle in line for line in list(lines)), timeout)

    def stop_cli(self, proc: subprocess.Popen) -> None:
        if proc.poll() is not None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.write("\n")
                proc.stdin.flush()
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
        if proc.stdout is not None:
            proc.stdout.close()
