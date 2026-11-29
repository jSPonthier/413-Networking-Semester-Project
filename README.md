# ClassChat

CMPS 413 semester project.

**Author:** Justin Ponthier
**ULID:** C00268293

ClassChat is a Python TCP chat system for a class. Students and the instructor connect to one server, and the server forwards the conversation. Clients do not connect to each other directly.

The work is staged in [stages.md](Stages/stages.md). The required path is a command-line client and a threaded server: connect, send and receive at the same time with `select`, support many clients, and relay a JSON message from one named user to another. The command line is the default and is where I/O multiplexing is demonstrated.

A tkinter GUI uses the same protocol, so a command-line user and a GUI user can chat with each other. Bonus work on that same path adds group chat, file transfer, delivery of messages that arrived while someone was offline, and encrypted sessions.

## How to run

Start the server in one terminal, then the client in another, from the repository root:

```text
python SRC/main.py server --host 0.0.0.0 --port 5050
python SRC/main.py client --host 127.0.0.1 --port 5050
python SRC/main.py server --host 0.0.0.0 --port 5050 --gui
python SRC/main.py client --host 127.0.0.1 --port 5050 --gui
```

A line names a receiver and a message, and the server forwards that message. Start one server, then a client in each terminal. At `username:` type a one-word name. Then type a receiver and a message:

```text
username: Alice
Bob Hi, do you know how TCP works?
```

Bob's client prints that message. An unknown name prints an error on Alice's client. The server log shows `sender to receiver` both when the message is delivered and when it is not. `--gui` opens the same register and direct-message behavior in a window, and the server window shows that log and the online names. Without `--gui`, the client stays in the terminal and waits in `select`. `epoll` is not available on Windows.

A line that starts with `#` sends to a group. The sender sees it too, in a transcript labeled with the group name. The GUI Create button opens a window for that group; Add, Leave, and Send on the window use the same messages. A member who is offline receives that group message at their next register. Groups last only until the server process stops.

Messages sent to a username that is not online are kept in server memory and delivered at that user's next `register`, and a server restart clears them. A blank receiver is still an error.

```text
/group create networking
/group add networking Bob
#networking hello there
/group leave networking
```

The server log shows `Alice created group networking` and `Alice to group networking`. Bob's client prints `[networking] Alice: hello there`.

`/file` sends a file to one online user. The receiver writes it under `received/` and prints the path that was written. A second file with the same name is saved beside the first, not over it. The server log names the sender, receiver, filename, and size, and does not include the file bytes. A file larger than 4 MiB is refused, and a file for someone who is offline is not stored. The File button on the window uses the To field and the same send path.

```text
/file Bob C:\homework\notes.txt
```

After a client registers, direct chat, group traffic, file chunks, and offline replays are encrypted with a fresh AES-256 key for that connection. The register message and the key exchange stay plaintext. A server restart still drops groups and offline messages.

Screenshots and a technical report are required before this project can be graded. Those will be added as the later stages in [stages.md](Stages/stages.md) are implemented.
