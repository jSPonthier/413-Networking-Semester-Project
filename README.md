# ClassChat

CMPS 413 semester project.

**Author:** Justin Ponthier
**ULID:** C00268293

ClassChat is a Python TCP chat system. Every client connects to one server, and the server forwards chat, files, and group messages. Clients do not connect to each other.

Run every command from the repository root. Python 3.8 or newer is required. `--host` and `--port` are required.

```text
python -m pip install -r requirements.txt
```

## Server

Start one server and leave it running. Stop the command-line server with Ctrl+C. Close the window to stop the server window.

```text
python SRC/main.py server --host 0.0.0.0 --port 5050
python SRC/main.py server --host 0.0.0.0 --port 5050 --gui
```

The log prints `listening on 0.0.0.0:5050`, then each join, leave, and routed message. The server window shows that log and the online names. A second server cannot use the same port while the first one is running. From another computer, point the client at this machine's address. The Windows firewall must allow inbound TCP on that port.

## Client

Open one client per person. A command-line client and a windowed client can run at the same time.

```text
python SRC/main.py client --host 127.0.0.1 --port 5050
python SRC/main.py client --host 127.0.0.1 --port 5050 --gui
```

At `username:` type a one-word name. The server answers `registered` when that name is free. A blank line quits the command-line client.

A direct message is the receiver, then the text. The first word is the receiver.

```text
Bob Hi, do you know how TCP works?
```

Bob's client prints `Alice: Hi, do you know how TCP works?`. The server log prints `Alice to Bob`. A message to a username that is not online is kept in server memory until that person registers, and a server restart clears it. In the window, type the name, press Connect, put the recipient in To, and press Send.

```text
/group create networking
/group add networking Bob
#networking hello there
/group leave networking
/file Bob C:\homework\notes.txt
```

`#networking` sends to the group. The window has Create, and each group opens its own window. `/file` sends a file to an online user. The receiver writes it under `received/` and prints `file arrived: received/notes.txt`. A file larger than 4 MiB is refused. Press File in the window to choose a file for the name in To.

After `registered`, chat, groups, files, and offline messages are encrypted with a fresh AES-256 key for that connection. Register and the key exchange stay plaintext.

## Tests

```text
python -m unittest discover -s tests -v
```
