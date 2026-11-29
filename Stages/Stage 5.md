# Stage 5 — implementation plan

**Goal.** A tkinter window for the client and a tkinter window for the server, on the same core as the command line. The default command stays the Stage 4 CLI. A GUI client and a CLI client can exchange a direct message in both directions.

The windows are plain: name, transcript, recipient, message, and Send on the client; a scrolling log and the online names on the server. No group chat, file dialog, or encryption.

## What stays

`cli.py` stays the command-line client, including its refusal of `gui=True`. `main.py` is what honors `--gui`. Without the flag, `server` calls `serve` and `client` calls `cli.run`, as they do now.

`client_core` is the only socket API the client window uses: `connect`, `send_register`, `receive`, `send_text`. The window does not build frames, call `socket`, or branch on routing. Display uses the fields already in the object: `direct` prints `{sender}: {text}`, and any other object with `text` prints that text.

The server accept loop, register rules, and relay do not change. Headless `serve` still prints the same lines.

## Server hooks

Two additions in `server.py`, used by the window and safe to ignore otherwise:

- `online_names()` returns the sorted usernames in `_by_name`, under `_clients_lock`.
- `_log(line)` replaces every server `print`. It prints the line and then calls listeners. `add_log_listener(callback)` registers one. The callback receives the string and must not call back into the server. `_log` runs while the client-map lock is held for joins, registrations, and leaves, so a listener that takes that lock would deadlock. The window listener only does `queue.put`.

## Client window

`ClientApp` in `gui.py`. `run_client(host, port)` creates a `Tk` root, builds the app, and runs `mainloop`.

Widgets, top to bottom:

- Name label, name entry, Connect.
- A status line.
- A scrolled transcript, disabled so keystrokes do not edit it.
- To label, recipient entry, message entry, Send. Return in the message entry sends.

Connect checks the name on the UI thread. An empty name or a name with whitespace sets the status to `username must be one word` and does not open a socket. Otherwise a worker thread connects if this window has no socket yet, calls `send_register`, then `receive`. The result is a queue item. The worker does not touch widgets.

The main thread drains the queue every 100 milliseconds with `after`:

- An `ack` sets the status to `registered`, disables the name and Connect, enables To, the message, and Send, and starts one receiver thread.
- An `error` sets the status to that text and leaves the socket open so Connect can send another `register`.
- A connection failure sets the status to the error, drops the socket, and enables Connect again.
- An incoming object is appended to the transcript.
- A closed socket sets the status to `disconnected` and disables Send.

The receiver thread blocks in `receive` and posts each object. It is the only reader. Send runs on the main thread and is the writer. The receiver starts only after `registered`, so it does not race the register reply.

Send reads the recipient and the message. If either is empty, the status says `Enter a receiver and a message.` Otherwise `send_text(sock, username, receiver, text)`. On success the transcript gains `You to {receiver}: {text}` and the message entry clears. The server does not echo, so this local line is how the sender sees their own text. On `OSError`, the status shows the error.

Closing the window closes the socket and destroys the root. The worker and the receiver are daemon threads.

## Server window

`ServerApp`. `run_server(host, port)` creates the root, builds the app, and runs `mainloop`.

A scrolled log on the left and a listbox labeled `Online` on the right. The listener queues log lines before a daemon thread calls `serve`. Every 200 milliseconds the main thread appends queued lines and rebuilds the listbox from `online_names()`. Closing the window ends `mainloop`. The daemon `serve` thread ends with the process, which drops the clients. Without `--gui`, that thread is never started.

## Entry point

Both subcommands take `--gui`.

- `server --gui` calls `run_server`.
- `client --gui` calls `run_client`.
- Omitting `--gui` is unchanged.

## README

Add the two `--gui` commands under how to run. One sentence: the window has the same register and direct-message behavior as the command line, and the server window shows the log and the online names. The command without `--gui` remains the CLI.

## What this stage does not do

No group transcript, file picker, or styling beyond padding and a 640 by 480 client window (720 by 480 for the server). No second protocol and no `select` in the GUI.

## Implementation order

1. `_log`, listeners, and `online_names` in `server.py`.
2. `gui.py` client and server windows.
3. `main.py` flag on both subcommands.
4. README.
5. The checks below.

## Done when

Headless server, then:

- A CLI client registers `Bob`. A GUI client registers `Alice` and sends `gui to cli` to Bob. Bob's terminal shows `Alice: gui to cli`.
- Bob sends `Alice cli to gui`. Alice's transcript shows `Bob: cli to gui`.
- Alice's transcript also shows `You to Bob: gui to cli`.
- The server window's log shows `Alice registered` and `Bob registered`, and its online list shows both names while they are connected.
- `python SRC/main.py client --host 127.0.0.1 --port 5050` still registers and sends from the terminal, and it exits on a blank line instead of opening a window.

The screenshot for the report is the GUI client, the CLI client, and the server window. It is not a source file.
