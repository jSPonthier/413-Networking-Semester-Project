"""tkinter windows. Sockets and frames stay in client_core and the server."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, scrolledtext, ttk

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
from .protocol import ACK, DIRECT, ERROR, FILE, GROUP, OFFLINE, ProtocolError
from .server import add_log_listener, online_names, serve


class ClientApp:
    """Name prompt, transcript, recipient, message, and Send."""

    def __init__(self, root: tk.Tk, host: str, port: int) -> None:
        self.root = root
        self.host = host
        self.port = port
        self.sock = None
        self.session: Session | None = None
        self.username = ""
        self._connecting = False
        self._receiving = False
        self._after_id: str | None = None
        self.events: queue.Queue = queue.Queue()
        self._group_windows: dict[str, _GroupWindow] = {}
        self._seen_groups: set[str] = set()
        self._files = IncomingFiles()
        self._send_lock = threading.Lock()

        root.title("ClassChat")
        root.geometry("640x480")
        root.protocol("WM_DELETE_WINDOW", self.close)

        name_row = ttk.Frame(root, padding=8)
        name_row.pack(fill="x")
        ttk.Label(name_row, text="Name").pack(side="left")
        self.name_var = tk.StringVar()
        self.name_entry = ttk.Entry(name_row, textvariable=self.name_var, width=24)
        self.name_entry.pack(side="left", padx=6)
        self.connect_button = ttk.Button(name_row, text="Connect", command=self.connect)
        self.connect_button.pack(side="left")

        self.status_var = tk.StringVar(value="Enter a one-word name.")
        ttk.Label(root, textvariable=self.status_var, padding=(8, 0)).pack(fill="x")

        self.transcript = scrolledtext.ScrolledText(root, height=16, state="disabled")
        self.transcript.pack(fill="both", expand=True, padx=8, pady=8)

        group_row = ttk.Frame(root, padding=(8, 0))
        group_row.pack(fill="x")
        ttk.Label(group_row, text="Group").pack(side="left")
        self.group_var = tk.StringVar()
        self.group_entry = ttk.Entry(group_row, textvariable=self.group_var, width=16)
        self.group_entry.pack(side="left", padx=6)
        self.create_button = ttk.Button(group_row, text="Create", command=self.create_group)
        self.create_button.pack(side="left")

        message_row = ttk.Frame(root, padding=8)
        message_row.pack(fill="x")
        ttk.Label(message_row, text="To").pack(side="left")
        self.recipient_var = tk.StringVar()
        self.recipient_entry = ttk.Entry(message_row, textvariable=self.recipient_var, width=16)
        self.recipient_entry.pack(side="left", padx=6)
        self.message_var = tk.StringVar()
        self.message_entry = ttk.Entry(message_row, textvariable=self.message_var)
        self.message_entry.pack(side="left", fill="x", expand=True, padx=6)
        self.message_entry.bind("<Return>", self._send_event)
        self.send_button = ttk.Button(message_row, text="Send", command=self.send)
        self.send_button.pack(side="left")
        self.file_button = ttk.Button(message_row, text="File", command=self.choose_file)
        self.file_button.pack(side="left", padx=(6, 0))
        self._set_chat_enabled(False)
        self._drain()

    def connect(self) -> None:
        if self._connecting or self._receiving:
            return
        username = self.name_var.get().strip()
        if username == "" or any(character.isspace() for character in username):
            self.status_var.set("username must be one word")
            return
        self.username = username
        self._connecting = True
        self.connect_button.configure(state="disabled")
        self.status_var.set("Connecting...")
        threading.Thread(target=self._connect_worker, name="connect", daemon=True).start()

    def send(self) -> None:
        if self.session is None or not self._receiving:
            return
        receiver = self.recipient_var.get().strip()
        text = self.message_var.get().strip()
        if receiver == "" or text == "":
            self.status_var.set("Enter a receiver and a message.")
            return
        try:
            with self._send_lock:
                send_text(self.session, self.username, receiver, text)
        except OSError as exc:
            self.status_var.set(str(exc))
            return
        self._append(f"You to {receiver}: {text}")
        self.message_var.set("")

    def create_group(self) -> None:
        if self.session is None or not self._receiving:
            return
        group = self.group_var.get().strip()
        if group == "" or any(character.isspace() for character in group):
            self.status_var.set("group name must be one word")
            return
        try:
            with self._send_lock:
                send_group_create(self.session, self.username, group)
        except OSError as exc:
            self.status_var.set(str(exc))

    def choose_file(self) -> None:
        if self.session is None or not self._receiving:
            return
        receiver = self.recipient_var.get().strip()
        if receiver == "":
            self.status_var.set("Choose a recipient first.")
            return
        path = filedialog.askopenfilename(parent=self.root)
        if not path:
            return
        threading.Thread(
            target=self._send_file_worker,
            args=(receiver, path),
            name="file",
            daemon=True,
        ).start()

    def close(self) -> None:
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None
        sock = self.sock
        self.sock = None
        self.session = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        self.root.destroy()

    def _connect_worker(self) -> None:
        try:
            if self.session is None:
                self.session = open_session(self.host, self.port)
                self.sock = self.session.sock
            reply = self.session.register(self.username)
        except (ProtocolError, OSError) as exc:
            sock = self.sock
            self.sock = None
            self.session = None
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            self.events.put(("connect_failed", str(exc)))
            return
        self.events.put(("register_reply", reply))

    def _receive_loop(self) -> None:
        session = self.session
        try:
            while session is not None and session is self.session:
                self.events.put(("incoming", session.receive()))
        except DecryptError:
            self.events.put(("rejected", "message rejected"))
        except (ProtocolError, OSError):
            self.events.put(("closed", "disconnected"))

    def _drain(self) -> None:
        if not self.root.winfo_exists():
            return
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "register_reply":
                self._on_register(payload)
            elif kind == "connect_failed":
                self._connecting = False
                self.connect_button.configure(state="normal")
                self.status_var.set(payload)
            elif kind == "incoming":
                self._on_incoming(payload)
            elif kind == "file_status":
                self.status_var.set(payload)
            elif kind == "rejected":
                self._receiving = False
                self._set_chat_enabled(False)
                self.status_var.set(payload)
                self._drop_socket()
            elif kind == "closed":
                self._receiving = False
                self._set_chat_enabled(False)
                self.status_var.set(payload)
        self._after_id = self.root.after(100, self._drain)

    def _on_register(self, reply: dict) -> None:
        self._connecting = False
        if reply.get("type") == ACK:
            self.status_var.set("registered")
            self.name_entry.configure(state="disabled")
            self.connect_button.configure(state="disabled")
            self._set_chat_enabled(True)
            if not self._receiving:
                self._receiving = True
                threading.Thread(target=self._receive_loop, name="receive", daemon=True).start()
            return
        text = reply.get("text", "")
        if not isinstance(text, str) or text == "":
            text = "register failed"
        self.status_var.set(text)
        self.connect_button.configure(state="normal")

    def _drop_socket(self) -> None:
        sock = self.sock
        self.sock = None
        self.session = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _on_incoming(self, message: dict) -> None:
        if message.get("type") == GROUP:
            self._on_group(message)
            return
        if message.get("type") == FILE:
            self._on_file(message)
            return
        if message.get("type") == OFFLINE:
            self._on_offline(message)
            return
        self._append(_format_incoming(message))

    def _on_offline(self, message: dict) -> None:
        line = _format_offline(message)
        group = message.get("group", "")
        if message.get("action") == "send" and isinstance(group, str) and group != "":
            if group in self._group_windows or group in self._seen_groups:
                self._ensure_group(group).append(line)
                return
        self._append(line)

    def _on_file(self, message: dict) -> None:
        try:
            path = self._files.add(message)
        except ValueError as exc:
            self.status_var.set(str(exc))
            return
        if path is None:
            return
        line = f"file arrived: {path.as_posix()}"
        self._append(line)
        self.status_var.set(line)

    def _send_file_worker(self, receiver: str, path: str) -> None:
        try:
            with self._send_lock:
                session = self.session
                if session is None:
                    raise OSError("disconnected")
                send_file(session, self.username, receiver, path)
        except (ValueError, OSError) as exc:
            self.events.put(("file_status", str(exc)))
            return
        self.events.put(("file_status", f"sent {Path(path).name} to {receiver}"))

    def _on_group(self, message: dict) -> None:
        group = message.get("group", "")
        if not isinstance(group, str) or group == "":
            return
        action = message.get("action")
        if action == "roster":
            self._seen_groups.add(group)
            window = self._ensure_group(group)
            window.set_members(_member_names(message))
        elif action == "left":
            self._drop_group(group)
        elif action == "send":
            window = self._ensure_group(group)
            sender = message.get("sender", "")
            text = message.get("text", "")
            window.append(f"[{sender}]: {text}")

    def _ensure_group(self, group: str) -> _GroupWindow:
        window = self._group_windows.get(group)
        if window is None:
            window = _GroupWindow(self, group)
            self._group_windows[group] = window
        return window

    def _drop_group(self, group: str) -> None:
        window = self._group_windows.pop(group, None)
        if window is not None:
            window.destroy()

    def add_member(self, group: str, member: str) -> None:
        if self.session is None or not self._receiving:
            return
        try:
            with self._send_lock:
                send_group_add(self.session, self.username, group, member)
        except OSError as exc:
            self.status_var.set(str(exc))

    def leave_group(self, group: str) -> None:
        if self.session is None or not self._receiving:
            return
        try:
            with self._send_lock:
                send_group_leave(self.session, self.username, group)
        except OSError as exc:
            self.status_var.set(str(exc))

    def send_group(self, group: str, text: str) -> None:
        if self.session is None or not self._receiving:
            return
        try:
            with self._send_lock:
                send_group_send(self.session, self.username, group, text)
        except OSError as exc:
            self.status_var.set(str(exc))

    def _set_chat_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.recipient_entry.configure(state=state)
        self.message_entry.configure(state=state)
        self.send_button.configure(state=state)
        self.group_entry.configure(state=state)
        self.create_button.configure(state=state)
        self.file_button.configure(state=state)

    def _append(self, line: str) -> None:
        self.transcript.configure(state="normal")
        self.transcript.insert("end", line + "\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def _send_event(self, _event: object) -> str:
        self.send()
        return "break"


class _GroupWindow:
    """One group's members, transcript, and the add, leave, and send controls."""

    def __init__(self, app: ClientApp, group: str) -> None:
        self.app = app
        self.group = group
        self._closing = False
        self.top = tk.Toplevel(app.root)
        self.top.title(group)
        self.top.geometry("480x420")
        self.top.protocol("WM_DELETE_WINDOW", self._request_leave)

        ttk.Label(self.top, text="Members", padding=(8, 8, 8, 0)).pack(anchor="w")
        self.members = tk.Listbox(self.top, height=5)
        self.members.pack(fill="x", padx=8)

        ttk.Label(self.top, text="Transcript", padding=(8, 8, 8, 0)).pack(anchor="w")
        self.transcript = scrolledtext.ScrolledText(self.top, height=10, state="disabled")
        self.transcript.pack(fill="both", expand=True, padx=8, pady=4)

        self.status_var = tk.StringVar(value="")
        ttk.Label(self.top, textvariable=self.status_var, padding=(8, 0)).pack(fill="x")

        member_row = ttk.Frame(self.top, padding=8)
        member_row.pack(fill="x")
        self.member_var = tk.StringVar()
        self.member_entry = ttk.Entry(member_row, textvariable=self.member_var, width=16)
        self.member_entry.pack(side="left")
        ttk.Button(member_row, text="Add", command=self.add_member).pack(side="left", padx=6)
        ttk.Button(member_row, text="Leave", command=self._request_leave).pack(side="left")

        message_row = ttk.Frame(self.top, padding=(8, 0, 8, 8))
        message_row.pack(fill="x")
        self.message_var = tk.StringVar()
        self.message_entry = ttk.Entry(message_row, textvariable=self.message_var)
        self.message_entry.pack(side="left", fill="x", expand=True)
        self.message_entry.bind("<Return>", self._send_event)
        ttk.Button(message_row, text="Send", command=self.send).pack(side="left", padx=6)

    def set_members(self, names: list[str]) -> None:
        self.members.delete(0, "end")
        for name in names:
            self.members.insert("end", name)

    def append(self, line: str) -> None:
        self.transcript.configure(state="normal")
        self.transcript.insert("end", line + "\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def transcript_text(self) -> str:
        return self.transcript.get("1.0", "end-1c")

    def add_member(self) -> None:
        member = self.member_var.get().strip()
        if member == "":
            self.status_var.set("member name is blank")
            return
        if any(character.isspace() for character in member):
            self.status_var.set("member name must be one word")
            return
        self.status_var.set("")
        self.app.add_member(self.group, member)
        self.member_var.set("")

    def send(self) -> None:
        text = self.message_var.get().strip()
        if text == "":
            self.status_var.set("message is blank")
            return
        self.status_var.set("")
        self.app.send_group(self.group, text)
        self.message_var.set("")

    def _send_event(self, _event: object) -> str:
        self.send()
        return "break"

    def _request_leave(self) -> None:
        if self._closing:
            return
        self.app.leave_group(self.group)

    def destroy(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.top.destroy()
        except tk.TclError:
            pass


def _member_names(message: dict) -> list[str]:
    members = message.get("members", [])
    if not isinstance(members, list):
        return []
    return [member for member in members if isinstance(member, str)]


class ServerApp:
    """Scrolling connection log and the online names."""

    def __init__(self, root: tk.Tk, host: str, port: int) -> None:
        self.root = root
        self.lines: queue.Queue[str] = queue.Queue()
        self._after_id: str | None = None
        add_log_listener(self.lines.put)

        root.title("ClassChat server")
        root.geometry("720x480")
        root.protocol("WM_DELETE_WINDOW", self.close)
        body = ttk.Frame(root, padding=8)
        body.pack(fill="both", expand=True)
        log_frame = ttk.Frame(body)
        log_frame.pack(side="left", fill="both", expand=True)
        ttk.Label(log_frame, text="Log").pack(anchor="w")
        self.log = scrolledtext.ScrolledText(log_frame, height=20, state="disabled")
        self.log.pack(fill="both", expand=True)
        names_frame = ttk.Frame(body, padding=(8, 0, 0, 0))
        names_frame.pack(side="right", fill="y")
        ttk.Label(names_frame, text="Online").pack(anchor="w")
        self.names = tk.Listbox(names_frame, width=22, height=20)
        self.names.pack(fill="y", expand=True)

        threading.Thread(
            target=self._serve,
            args=(host, port),
            name="serve",
            daemon=True,
        ).start()
        self.refresh()

    def refresh(self) -> None:
        if not self.root.winfo_exists():
            return
        while True:
            try:
                line = self.lines.get_nowait()
            except queue.Empty:
                break
            self.log.configure(state="normal")
            self.log.insert("end", line + "\n")
            self.log.configure(state="disabled")
            self.log.see("end")
        current = online_names()
        self.names.delete(0, "end")
        for name in current:
            self.names.insert("end", name)
        self._after_id = self.root.after(200, self.refresh)

    def close(self) -> None:
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None
        self.root.destroy()

    def _serve(self, host: str, port: int) -> None:
        try:
            serve(host, port)
        except SystemExit:
            return


def run_client(host: str, port: int) -> None:
    root = tk.Tk()
    ClientApp(root, host, port)
    root.mainloop()


def run_server(host: str, port: int) -> None:
    root = tk.Tk()
    ServerApp(root, host, port)
    root.mainloop()


def _format_offline(message: dict) -> str:
    sender = message.get("sender", "")
    text = message.get("text", "")
    group = message.get("group", "")
    if message.get("action") == "send" and isinstance(group, str) and group != "":
        return f"[{group}] offline {sender}: {text}"
    return f"offline {sender}: {text}"


def _format_incoming(message: dict) -> str:
    if message.get("type") == OFFLINE:
        return _format_offline(message)
    if message.get("type") == DIRECT:
        return f"{message.get('sender', '')}: {message.get('text', '')}"
    if message.get("type") == ERROR or "text" in message:
        text = message.get("text", "")
        if isinstance(text, str):
            return text
    return str(message)
