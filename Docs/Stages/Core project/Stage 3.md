# Stage 3 — implementation plan

**Goal.** Several clients stay connected at once. The main thread accepts. Each accepted socket gets its own thread that reads and replies only for that client. A lock guards the shared client map. A socket error or a clean close removes that client and logs the leave.

Only `SRC/classchat/server.py` changes. The Stage 2 command-line client stays as it is. Each student is a separate client process. `protocol.py`, `client_core.py`, `cli.py`, and `main.py` are not part of this stage.

## What stays from Stage 1

The listening socket is created the same way:

1. `socket.socket(socket.AF_INET, socket.SOCK_STREAM)`.
2. On Windows, `SO_EXCLUSIVEADDRUSE`. On any other system, `SO_REUSEADDR`. A second server on the same host and port must still fail, and a restart after this process exits must still be able to bind.
3. `bind((host, port))` with the command-line values. No address literal in `server.py`.
4. No socket timeout.

`listen(1)` cannot queue three handshakes. Change only the backlog, to `LISTEN_BACKLOG = 8`.

The per-client bytes stay the same. The thread sends `{"type": "ack", "text": "connected"}` once, then for each frame prints `received: {text}` and sends `direct_message("server", receiver, text)` on that same socket. A non-string `receiver` becomes `""`. A non-string `text` is printed with `str`. Bodies stay plaintext JSON.

Bind or `listen` failing before any client is accepted prints the `OSError` and raises `SystemExit(1)`.

## Accept loop and threads

After `listening on {host}:{port}`, the main thread loops on `accept`. It does not return when a client leaves.

For each accepted pair `(conn, address)`:

1. `_register(conn, address)` inserts the socket into the client map and prints `client joined from {address}`.
2. Start a non-daemon `threading.Thread` named `client-{port}` whose target is `_handle_client(conn, address)`.
3. If `start` raises, `_forget(conn, address)` removes the client so the map does not keep a socket with no thread.

`socketserver` is not used. The server does not call `select`.

`_handle_client` blocks in `read_message` on its own socket and writes the acknowledgement and the echo on that socket only. It does not read any other client's socket and it does not broadcast.

`ProtocolError`, `ConnectionError`, and `OSError` end that thread's read loop. A clean close makes `read_message` raise `ProtocolError`. A killed client typically raises `ConnectionResetError`, which is a `ConnectionError`. Both are the leave path.

## Client map

```text
_clients: dict[socket.socket, tuple]
_clients_lock: threading.Lock
```

The socket is the key. The value is the `accept` address, so the leave line can name the client after the peer is gone. There is no username yet. Stage 4 replaces this association with a name. The group map and the offline store are not created in this stage. This lock is the one those maps will use later.

The lock is held only while inserting, deleting, or copying the map, and while printing the join or leave line that goes with that change. It is not held across `accept`, `read_message`, or `send_message`. Holding it there would make the clients take turns.

`_forget` pops the socket under the lock. It prints `client left from {address}` only when the pop finds an entry, then closes the socket outside the lock. A second `_forget` for the same socket does not print a second leave.

Join and leave lines include the address so three clients are distinguishable in one log. Stage 1 printed `client left` with no address because there was only one client.

## Stopping

`KeyboardInterrupt` during `accept` breaks the loop. The `finally` closes the listening socket and calls `shutdown(SHUT_RDWR)` on every socket still in the map so each client thread leaves the blocked read, logs one leave, and exits. Threads are not daemons, so the process waits until those threads finish. Tests stop a live server by killing the process. That is not the client-drop case.

## What this stage does not do

| Later work | Stage 3 behavior |
| --- | --- |
| Stage 4 relay and usernames | An echo goes back to the sender's socket. Other clients do not see that text |
| Stage 5 GUI | Untouched |
| Bonuses | No group map, offline store, files, or encryption |

## README

The commands stay the same. Add one sentence: start one server, then a client in each terminal that should join. A reply is delivered only to the client that sent the line.

## Implementation order

1. Replace `serve` in `server.py` with the listening setup, the accept loop, `_register`, `_handle_client`, and `_forget`.
2. Add the README sentence.
3. Run the checks below.

## Done when

One server, from the repository root. Clients are separate processes of the Stage 2 CLI.

Check each of these:

- Three clients are connected at the same time. The server log has a `client joined from` line for each, and none of those three has a leave line yet. Each has printed `connected`.
- A line from one client is printed by the server and echoed only to that client. The other two clients' output does not contain that line.
- Killing one client process, without a blank line, logs `client left from` with that client's address. The other two stay connected, and each can still send a line and see its own echo.
- A blank line from each remaining client logs that client's leave. The server process is still running after every leave, including a leave that happened before the three-client group connected.
- A second server bound to the same host and port fails with a visible error.
- `server.py` uses `threading.Thread` and a `threading.Lock` around the client map. It does not import `socketserver` or `selectors`.

The screenshot for the report is the three client windows and the server log with three joins and the leaves, including the dropped socket. That screenshot is not a source file.
