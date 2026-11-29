"""tkinter windows. Sockets and frames stay in client_core and the server."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import scrolledtext, ttk

from .client_core import connect, receive, send_register, send_text
from .protocol import ACK, DIRECT, ERROR, ProtocolError
from .server import add_log_listener, online_names, serve


class ClientApp:
    """Name prompt, transcript, recipient, message, and Send."""

    def __init__(self, root: tk.Tk, host: str, port: int) -> None:
        self.root = root
        self.host = host
        self.port = port
        self.sock = None
        self.username = ""
        self._connecting = False
        self._receiving = False
        self._after_id: str | None = None
        self.events: queue.Queue = queue.Queue()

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
        if self.sock is None or not self._receiving:
            return
        receiver = self.recipient_var.get().strip()
        text = self.message_var.get().strip()
        if receiver == "" or text == "":
            self.status_var.set("Enter a receiver and a message.")
            return
        try:
            send_text(self.sock, self.username, receiver, text)
        except OSError as exc:
            self.status_var.set(str(exc))
            return
        self._append(f"You to {receiver}: {text}")
        self.message_var.set("")

    def close(self) -> None:
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None
        sock = self.sock
        self.sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        self.root.destroy()

    def _connect_worker(self) -> None:
        try:
            if self.sock is None:
                self.sock = connect(self.host, self.port)
            send_register(self.sock, self.username)
            reply = receive(self.sock)
        except (ProtocolError, OSError) as exc:
            sock = self.sock
            self.sock = None
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            self.events.put(("connect_failed", str(exc)))
            return
        self.events.put(("register_reply", reply))

    def _receive_loop(self) -> None:
        sock = self.sock
        try:
            while sock is not None and sock is self.sock:
                self.events.put(("incoming", receive(sock)))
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
                self._append(_format_incoming(payload))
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

    def _set_chat_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.recipient_entry.configure(state=state)
        self.message_entry.configure(state=state)
        self.send_button.configure(state=state)

    def _append(self, line: str) -> None:
        self.transcript.configure(state="normal")
        self.transcript.insert("end", line + "\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def _send_event(self, _event: object) -> str:
        self.send()
        return "break"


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


def _format_incoming(message: dict) -> str:
    if message.get("type") == DIRECT:
        return f"{message.get('sender', '')}: {message.get('text', '')}"
    if message.get("type") == ERROR or "text" in message:
        text = message.get("text", "")
        if isinstance(text, str):
            return text
    return str(message)
