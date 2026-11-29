# ClassChat

CMPS 413 semester project.

**Author:** Justin Ponthier
**ULID:** C00268293

ClassChat is a Python TCP chat system for a class. Students and the instructor connect to one server, and the server forwards the conversation. Clients do not connect to each other directly.

The build plan is [Docs/Stages/stages.md](Docs/Stages/stages.md). The command-line client is the default and is where I/O multiplexing is demonstrated. A tkinter window uses the same protocol, so a command-line user and a window user can chat with each other. Group chat, file transfer, offline delivery, and encrypted sessions are on that same path.

What is still required before the project can be graded is written in [Docs/Stages/Remaining work.md](Docs/Stages/Remaining%20work.md).

## Requirements

Python 3.8 or newer. Windows needs that version because the command-line client uses `socket.socketpair`. tkinter ships with the Windows Python installer. The only package to install is `cryptography`.

From the repository root:

```text
python -m pip install -r requirements.txt
```

Every command below is run from the repository root. `SRC/main.py` is the only entry point. `--host` and `--port` are required. The port must be an integer from 1 through 65535.

## Start the server

One server, then one client process per person. Use the same port in every command.

Command-line server. Leave this terminal open. Stop it with Ctrl+C.

```text
python SRC/main.py server --host 0.0.0.0 --port 5050
```

The log prints `listening on 0.0.0.0:5050`, then a line for each join, leave, and routed message.

Server window. The log is on the left and the online names are on the right. Close the window to stop it.

```text
python SRC/main.py server --host 0.0.0.0 --port 5050 --gui
```

A second server cannot bind that port while the first one is running.

On another computer, point the client at this machine's address instead of `127.0.0.1`. The server host stays `0.0.0.0` so it accepts that connection. The Windows firewall has to allow inbound TCP on the chosen port.

## Start a client

Command-line client:

```text
python SRC/main.py client --host 127.0.0.1 --port 5050
```

Windowed client:

```text
python SRC/main.py client --host 127.0.0.1 --port 5050 --gui
```

Open one client per person. A command-line client and a windowed client can be used at the same time.

### Command-line client

At `username:` type a one-word name. The server answers `registered` when the name is free among the people who are online. A name with a space is rejected. A name someone else is using right now is rejected, and the prompt asks again. When that person disconnects, the name can be used.

After `receiver message:` each line is one action. A blank line quits and is not sent. The client waits in `select` until the keyboard or the server has something to do, so a message can arrive while you are typing. `select` is the multiplexing call on Windows.

Direct message. The first word is the receiver. The rest of the line is the text.

```text
username: Alice
Bob Hi, do you know how TCP works?
```

Bob's client prints `Alice: Hi, do you know how TCP works?`. The server log prints `Alice to Bob`.

A message to a username that is not online is kept in server memory. Alice's client prints `stored for Bob`, and the server log prints `Alice to Bob stored`. Bob receives it on his next `register`, oldest first, printed as `offline Alice: Hi, do you know how TCP works?`. A server restart drops those messages. A blank receiver is an error: Alice sees `receiver is blank`, and the log prints `Alice to (blank) failed`.

Group chat. The `#` is the command marker and is not part of the group name.

```text
/group create networking
/group add networking Bob
#networking hello there
/group leave networking
```

The server log prints `Alice created group networking`, `Alice added Bob to networking`, and `Alice to group networking`. Bob's client prints `[networking] members: Alice, Bob` and `[networking] Alice: hello there`. Alice sees that group line too. A member who is offline receives it at the next register as `[networking] offline Alice: hello there`. Creating the same name again prints `group already exists`. The group stays in server memory until the server process stops, including after the last member leaves.

File transfer. The first word after `/file` is the receiver. The rest of the line is the path, including spaces.

```text
/file Bob C:\homework\notes.txt
```

Bob's client writes the file under `received/` in the directory where that client was started and prints `file arrived: received/notes.txt`. A second file with the same name is saved as `received/notes-2.txt`. The server log prints `Alice to Bob file notes.txt` and the size, and it does not print the file bytes. A file larger than 4 MiB is refused before any chunk is sent. A file for someone who is offline is not stored: Alice sees `receiver is not online`, and the log prints `Alice to Bob file failed`.

### Windowed client

Type a one-word name and press Connect. The status line shows `registered`.

Type the other person's name in To, type the message, and press Send or Enter. Your own window shows `You to Bob: ...`. Bob's window shows `Alice: ...`.

Type a group name and press Create. A window opens with that group's members and transcript. Add, Leave, and Send on that window use the same messages as the commands above. A group message appears in the group window.

Press File to send the file chosen in the dialog to the name in To. If To is empty, the status line says `Choose a recipient first.` An incoming file is written under `received/` and the transcript prints the path.

An offline direct message appears as `offline Alice: ...` in the main transcript. An offline group message appears in that group's window when you already belong to the group.

Close the window to disconnect. The server log then shows that the name left.

## Encryption

Nothing extra is typed to turn encryption on. After `registered`, direct chat, group traffic, file chunks, and offline replays travel as ciphertext. Each connection has its own AES-256 key. The register message, the key exchange, and the registration acknowledgement stay plaintext so the session can be established. The server log still shows names and filenames. It does not print message text, file bytes, or keys.

## Tests

The tests cover the command-line client, the windows, direct chat, groups, files, offline delivery, and encryption. From the repository root:

```text
python -m unittest discover -s tests -v
```

They open a temporary directory and a server on a free local port. Received files from a normal run stay in `received/` under the directory where the client was started. That folder is listed in `.gitignore`.
