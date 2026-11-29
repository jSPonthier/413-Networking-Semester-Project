# ClassChat — implementation stages

**Course:** CMPS 413
**Project:** ClassChat
**Author:** Justin Ponthier
**ULID:** C00268293

This document is the build plan. It is not the technical report. The report, screenshots, and a how-to-run section are written after the stages below are implemented. Grading follows [Docs/Networking Semester Project Instruction.pdf](Docs/Networking%20Semester%20Project%20Instruction.pdf): 100 points for the required work and 10 points for each bonus (40). [Docs/Sample Report.pdf](Docs/Sample%20Report.pdf) is the shape of the later write-up: a feature checklist, how to run the server then a client, and one screenshot-backed section per task.

Clients never open sockets to each other. Every chat, file, and key exchange goes through the ClassChat server.

## Architecture

One protocol, one client core, two front ends, one server. The command-line client is the default. It stays complete if the GUI is never started. A CLI user and a GUI user speak the same messages and can chat with each other.

```mermaid
flowchart LR
  cli[CLI client]
  gui[GUI client]
  core[Client core]
  proto[Length-prefixed JSON]
  server[Threaded TCP server]
  cli --> core
  gui --> core
  core --> proto
  proto --> server
  server --> registry[Client registry]
  server --> groups[Groups]
  server --> offline[Offline store]
  server --> crypto[Session keys]
```

### Repository layout

Source lives under `SRC`. `SRC/main.py` is the only entry point. It chooses server or client, and it forwards `--host`, `--port`, and `--gui` to the package. The default client is the command line.

```text
413-Networking-Semester-Project/
├── README.md
├── stages.md
├── requirements.txt
├── Docs/
│   ├── Networking Semester Project Instruction.pdf
│   └── Sample Report.pdf
└── SRC/
    ├── main.py
    └── classchat/
        ├── __init__.py
        ├── protocol.py
        ├── server.py
        ├── client_core.py
        ├── cli.py
        ├── gui.py
        └── crypto.py
```

| Path | Role | When it appears |
| --- | --- | --- |
| `README.md` | Intent now; how to run once the commands exist | Present |
| `stages.md` | This build plan | Present |
| `Docs/Networking Semester Project Instruction.pdf` | Assignment | Present |
| `Docs/Sample Report.pdf` | Shape of the later technical report | Present |
| `SRC/main.py` | Entry point for the server and the client | Present (wire it up in Stage 1) |
| `SRC/classchat/__init__.py` | Marks the package | Stage 1 |
| `SRC/classchat/protocol.py` | Frame and parse length-prefixed JSON | Stage 1 |
| `SRC/classchat/server.py` | Accept loop and one thread per client | Stage 1 |
| `SRC/classchat/client_core.py` | Connect, handshake, send, and receive | Stage 1 |
| `SRC/classchat/cli.py` | stdin and the socket via `selectors` (`select`) | Stage 1, multiplexing in Stage 2 |
| `SRC/classchat/gui.py` | Presentation only | Stage 5 |
| `SRC/classchat/crypto.py` | Bonus session crypto | Bonus D |
| `requirements.txt` | The `cryptography` library only | Bonus D |

The GUI uses tkinter, which ships with Python on Windows and needs no install step. PyQt5, used in the sample report, is not the plan. `gui.py` must not own protocol logic, routing, or crypto. It calls `client_core` and draws the result.

The technical report and its screenshots are added under `Docs` when the stages you submit are working. They are not part of the source tree above.

### Server concurrency

Use a thread plus a socket. The main thread accepts connections. Each accepted socket gets its own thread. A lock guards the shared client map, group map, and offline store.

`socketserver` is the simpler library option from the assignment and is not the plan. Per-client state (name, groups, offline queue, session key) is clearer on an explicit thread. A single-threaded `select` server is the third option from the assignment and is not the plan.

### Command line and GUI

Graded I/O multiplexing lives in the CLI. `selectors.DefaultSelector` watches the socket and stdin, which uses `select` on Windows. The process blocks in `select` until the socket or the keyboard is ready, so send and receive overlap without a busy-wait.

`epoll` does not exist on Windows. `poll` is a poor fit on this machine. The report should say that `select` is the multiplexing call used here, and that `epoll` was not available.

The GUI does not read stdin. The tkinter event loop runs on the main thread. A receiver thread reads the socket through `client_core` and posts results on a `queue.Queue`. The main thread drains that queue on a short timer and updates widgets. Both paths call the same `client_core`.

Launch the CLI by default. A flag (for example `--gui`) opens the window. No chat feature may exist only in the GUI. File send is a path argument on the CLI and a file dialog in the GUI. Group create, join, and send are commands on the CLI and buttons in the GUI, and they emit the same JSON.

## Protocol

Design this before Stage 1 code. TCP is a byte stream, so every message is a 4-byte big-endian length followed by one UTF-8 JSON object. The reader loops until it has the declared number of bytes, then parses one object. A partial `recv` must not be treated as a full message.

Direct chat keeps the fields required by the assignment. A `type` field lets later stages add groups, files, and keys without changing the frame.

```json
{
  "type": "direct",
  "status": "1",
  "sender": "Alice",
  "receiver": "Bob",
  "text": "Hi, do you know how TCP works?"
}
```

Message types:

| `type` | When it is used |
| --- | --- |
| `register` | Client sends its username after connect. Bonus D also sends the RSA public key here. |
| `ack` | Server accepts the connection or the username. |
| `error` | Server rejects a request. Always delivered to the sender. |
| `direct` | One client to one other client. |
| `group` | Create, join, leave, or broadcast. |
| `file` | Metadata, then chunked file bytes. |
| `offline` | Server delivers a message that was stored while the recipient was away. |
| `key_exchange` | Server wraps the AES session key for this connection. |

Rules that stay fixed across stages:

- Usernames are unique among clients registered since the server process started.
- Through Stage 4, a receiver who is not online produces an `error` to the sender. The server does not drop that case silently. Bonus C replaces that error with store-and-deliver, including a student who has never connected. A blank receiver stays an `error`.
- The server log shows joins, leaves, and routed messages. It does not print file contents or session keys.
- Until Bonus D, message bodies are plaintext JSON. After Bonus D, only the handshake messages listed in that stage stay plaintext.

## Stage 1 — TCP client and server (30 points)

**Goal.** One server and one client exchange bytes over TCP.

**Server steps**, in this order:

1. Create a TCP socket.
2. Bind the address and port given on the command line.
3. Listen for connections.
4. Accept one client.
5. Send an acknowledgement.
6. Receive a message.
7. Send a message back.

**Client steps**, in this order:

1. Create a TCP socket.
2. Connect to the server host and port given on the command line.
3. Wait for the acknowledgement.
4. Send a message.
5. Receive the reply.

Use blocking sockets and the command line. Read a line from stdin, frame it with `protocol.py`, and write it to the socket. Print what comes back.

Host and port are arguments, not constants in the source. The server takes the bind address and port, for example `--host 0.0.0.0 --port 5050`. The client takes the server host and port, for example `--host 127.0.0.1 --port 5050`. The GUI in Stage 5 uses the same flags.

**Done when** a typed line arrives at the server and a reply arrives at the client. Capture a screenshot of both windows for the report.

## Stage 2 — Advanced client (20 points)

**Goal.** The client sends and receives at the same time, and it does not spin the CPU while waiting.

Replace the blocking read loop in the CLI with `selectors.DefaultSelector`. Register the socket and stdin. On socket readiness, read one frame and print it. On stdin readiness, read a line and send it. If neither is ready, the process stays blocked inside `select`.

Do not use a tight `recv` timeout loop. That would burn CPU and would not meet the assignment hint (`select`, `poll`, or `epoll`).

**Done when** a server message can arrive and print while the user is mid-line, and the process is idle when neither the socket nor the keyboard is ready. In the report, state that `select` is used and that `epoll` is not available on Windows.

## Stage 3 — Multi-client server (20 points)

**Goal.** Several students stay connected and the server handles them concurrently.

Keep the Stage 1 socket setup. After `listen`, loop on `accept`. For each accepted socket, start a thread that reads frames and writes replies for that client only. Guard the shared client map with a lock. On socket error or clean close, remove the client and log the leave.

The client side stays the Stage 2 CLI. Each client process is independent.

**Done when** three clients stay connected at once, and the server log shows each join and each leave, including a client whose socket drops. Screenshot the three clients and the server log.

## Stage 4 — Client-to-client chat (30 points)

**Goal.** The server is a relay with a client list, not an echo server.

On `register`, store the username and the socket. Reject a duplicate name with `error` and close or ask again. On `direct`:

1. Read `sender`, `receiver`, and `text`.
2. If `receiver` is in the online map, forward the same JSON to that socket.
3. If `receiver` is missing, send `error` to the sender. Do not store the message yet; offline storage is Bonus C.
4. Log `sender to receiver` without hiding a failed delivery.

The CLI prompt should accept a receiver and a text line so the JSON fields are filled from user input, not hardcoded.

**Done when** Alice’s JSON message appears on Bob’s client and in the server log, and a message to an unknown name returns a visible error to Alice. This CLI milestone satisfies assignment sections 1 through 4. Screenshot a successful relay and the missing-receiver error.

## Stage 5 — GUI on the same core

**Goal.** A windowed client and a windowed server view, without a second protocol.

**Server window.** A scrolling connection log and the list of online names. The server still runs if this window is never opened.

**Client window.** A name prompt, a direct-message transcript, a recipient field, a text entry, and Send. Send builds a `direct` message through `client_core`. Incoming frames arrive on the receiver thread and land in the transcript via the queue. Bonus A adds a separate group transcript on this same path.

Wire the flag so the default entry point remains the CLI from Stages 2 and 4. The GUI imports `client_core` and does not open its own ad hoc socket format.

**Done when** a GUI client and a CLI client exchange a direct message in both directions. Screenshot both front ends and the server window.

## Bonus A — Group chat (10 points)

**Goal.** One message is visible to every member of a group.

Server state is a map from group name to the set of member usernames. Support create, add member, leave, and send.

- Create fails with `error` if the name is already in use.
- Add takes a username. That student does not have to be online yet, so the instructor can add the class before everyone has connected. An empty name fails with `error`.
- A group send is forwarded to every member who is online. Members who are offline, including members who have never connected, are covered by Bonus C if that stage is done. Until then, skip those members and tell the sender who was skipped.
- The sender sees the message too, so their group transcript matches the other members.

CLI form, same convention as the sample report: `#groupname message` sends to that group. Separate commands create the group and add members (for example `/group create networking` and `/group add networking Bob`).

Group traffic has its own transcript on both front ends, separate from direct messages. Each line shows the sender and the text. The CLI prints that transcript when a group message arrives and labels it with the group name. The GUI opens a group chat window for each group the user belongs to, with the member list, the group transcript, a text entry, and Send. Create, add member, and leave are buttons on that window. Those buttons emit the same `group` JSON as the CLI commands.

**Done when** three members of a group each see a message posted by one of them, and a client who is not a member does not see it. Screenshot the group transcript on at least two clients and the server log.

## Bonus B — File transfer (10 points)

**Goal.** One client sends a file to one other client through the server.

Keep length-prefixed frames. A `file` message carries metadata first (`sender`, `receiver`, filename, byte length, chunk index, chunk count), then the chunk bytes as base64 in the JSON text field so the frame stays valid UTF-8. Cap the file size (choose a limit on the order of a few megabytes and document it) so a huge file cannot stall the server thread.

Flow:

1. Sender reads the file from a path.
2. Server checks that the recipient is online. If not, `error` tells the sender to retry later. Offline file storage is not required; offline text is Bonus C.
3. Server forwards each chunk to the recipient and logs the filename, sender, receiver, and size. It does not print the bytes.
4. Recipient writes the chunks to disk and prompts that the file arrived.

CLI: a command that takes the recipient and a filesystem path. GUI: a file dialog that calls the same `client_core` send path.

**Done when** a small file sent by Alice appears on Bob’s disk with the same bytes, the server log names the transfer, and a send to an offline Bob returns an error. Screenshot both clients.

## Bonus C — Offline messages (10 points)

**Goal.** A message sent while the recipient is disconnected is delivered when they connect, including the first time they connect.

Store an in-memory dict from username to a list of pending messages. When a `direct` message (and, if Bonus A is done, a `group` send) targets a username that is not in the online map, append the message. This includes a student who has never registered in this server process, which is the assignment case: the instructor sends the work before that student has connected. Tell the sender the message was stored. A blank receiver stays an `error`.

When that user sends `register`, forward the list in order as `offline` messages, then clear the list. The first `register` for that username is enough. They do not need an earlier session.

The store is process memory only. A server restart drops it. Say that in the report.

**Done when** Alice sends to Bob before Bob has ever connected, the server log says the message was stored, and Bob receives it on his first `register`, in order if more than one message was waiting. Repeat the check for a Bob who has connected before and then disconnected. Screenshot the stored state and the later delivery.

## Bonus D — Encryption (10 points)

**Goal.** Wireshark on the server port does not show chat text after the session is up.

Security model to implement:

1. On startup, the client generates an RSA key pair.
2. `register` carries the username and the RSA public key. This message is plaintext, because no session key exists yet.
3. The server generates a fresh AES-256 key for that connection.
4. The server sends `key_exchange`: the AES key wrapped with the client’s RSA public key.
5. The client unwraps it with the RSA private key. The private key never leaves the client.
6. Every later payload is AES-GCM with a new nonce per message. The frame length still applies to the ciphertext bytes. GCM provides confidentiality and an integrity check, so a flipped bit fails decrypt instead of showing garbage as a valid chat line.
7. Each connection has its own session key. The server decrypts with the sender’s key and re-encrypts with the recipient’s key before forwarding. Clients do not share one global key.

These stay plaintext so a peer can read them before keys exist, and so a failure is visible:

- `register`
- `key_exchange`
- `ack` of the registration
- `error` during registration or key exchange

Chat, group, file, and offline bodies are ciphertext after step 6.

Use the `cryptography` package, imported only from `crypto.py`. Do not copy the sample report’s static `SHARED_KEY` and static IV. A fixed key and a fixed IV let anyone who sees one message decrypt the rest, and they reuse a CBC IV, which the assignment’s hint (public key to carry a session key) is meant to avoid.

**Done when** a direct message between Alice and Bob is unreadable in a packet capture, both clients show the plaintext in their UI, and a tampered frame is rejected. Screenshot the clients and describe the capture in the report. Do not paste live private keys into the report; a short description of the wrap step is enough.

## Report checklist

Write the technical report after the stages you submit are working. Match the sample report’s contents:

- Introduction: ClassChat, Python, TCP, client-server, what was built.
- Feature list with a mark for each required task and each bonus you completed.
- How to run: start the server, then start a client. Include the CLI command and the `--gui` command.
- One subsection per required task (sections 1–4) and per bonus attempted.
- At least one screenshot in each of those subsections.
- Where AI tools were used, why, and what you learned. The assignment requires this if AI was used.

The instruction PDF states that if the README or the technical report with screenshots is missing, the project will not be graded. Keep the README’s how-to-run section updated when the commands exist. Until then, the README only states intent and points here.
