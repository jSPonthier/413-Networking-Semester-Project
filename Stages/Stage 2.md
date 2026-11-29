# Stage 2 — implementation plan

**Goal.** The client sends and receives at the same time. While it is waiting, it stays blocked inside `select` and does not spin the CPU.

This plan covers only the Stage 2 steps in [stages.md](stages.md). Stage 1 already connects, waits for the acknowledgement, frames a line, and prints a reply. Stage 2 replaces the half-duplex loop in `SRC/classchat/cli.py`. The server, the entry point, and the frame format stay as they are.

## What is already done

| Piece | Stage 2 uses it for |
| --- | --- |
| `connect`, `receive_ack`, `send_text` | The same handshake and the same outbound line |
| `read_message` | The acknowledgement only, before the select loop |
| `MessageReader` | Bytes that arrive from one `recv` after `select` |
| `SRC/main.py` | Still `client --host --port` and `--gui` |
| `SRC/classchat/server.py` | Still one client, then an echo. It is not modified |

The Stage 1 loop is the thing being replaced. It blocks in `input()`, then blocks in `read_message()` until the echo arrives. A frame that shows up while the user is still typing cannot be printed, because the process is inside `input()`.

## What this machine can multiplex

Measured on this Windows host, with this Python:

| Check | Result |
| --- | --- |
| `selectors.DefaultSelector` | `selectors.SelectSelector` |
| `selectors.EpollSelector` | Not defined. `epoll` is not available |
| `selectors.PollSelector` | Not defined |
| `selector.register(sys.stdin, EVENT_READ)` | The register call succeeds |
| `selector.select()` with that stdin registered | `OSError: [WinError 10038]`. Winsock `select` only waits on sockets |

So the graded wait is `selectors.DefaultSelector.select` with no timeout. The two objects registered with it are both sockets: the server connection, and a local socket that carries bytes read from stdin. A daemon thread blocks in `sys.stdin.buffer.read` and writes those bytes to the other end of a `socket.socketpair()`. The thread does not poll and it does not time out. The main thread does not call `input()`, `recv` in a timer loop, or `epoll`.

That is also why a server frame can be printed mid-line. The main thread is sitting in `select`, not in the console read. The console read blocks in the helper until the user finishes the line.

## Leave for later stages

| Later stage | What it adds | Stage 2 behavior |
| --- | --- | --- |
| Stage 3 | Accept loop and one thread per client | The server is unchanged |
| Stage 4 | Usernames and relay | Outbound lines still use `send_text` (`sender` and `receiver` are empty strings) |
| Stage 5 | tkinter, a receiver thread, and `queue.Queue` | `--gui` is still refused before any socket is opened |
| Bonuses | Groups, files, offline store, encryption | No new message types |

`client_core` still does not print and still does not read stdin. The window in Stage 5 has to call the same send and receive helpers.

## Loop

The acknowledgement stays outside the loop, once per connection, exactly as in Stage 1. After `connected` is printed, `run` calls the select loop and does not call `input()` or `receive()` again.

```mermaid
sequenceDiagram
  participant Keys as stdin helper
  participant Sel as select
  participant CLI
  participant Server
  Keys->>Keys: block in read
  CLI->>Sel: block until a socket is ready
  Server->>Sel: one frame arrives
  Sel->>CLI: server socket ready
  CLI->>CLI: print the frame while the line is unfinished
  Keys->>Sel: finished line, including the newline
  Sel->>CLI: stdin socket ready
  CLI->>Server: send that line
```

`selector.select()` is called with no timeout argument. The default blocks until at least one registered socket is ready. An empty result, if a signal produces one, just waits again. There is no `settimeout`, no `select(timeout=...)`, and no `kbhit` poll.

Each wake handles every ready socket before waiting again:

1. Server socket. Call `recv_ready` once. If it returns `None`, the server closed the connection and the loop returns. Otherwise print each complete message. A short read stays inside `MessageReader` and is not printed.
2. Stdin socket. Append the bytes to a pending buffer. Decode a piece only when it contains a newline, so a character split across two reads is still one line. Strip a trailing `\r`. Send each non-empty line with `send_text`. Do not wait for the echo. The echo arrives later as a server-socket event.

A blank line (newline with nothing before it) is not sent. It ends the loop, same as Stage 1. End of file does the same, and a partial line with no newline is not sent.

Printing matches Stage 1. If the object has `text`, print that string. Otherwise print the object. Flush each print so a frame is visible while the user is still on the next line.

`KeyboardInterrupt` closes the sockets and returns. Any other `ProtocolError` or `OSError` on the sockets is printed and exits with status 1. A clean server close returns with status 0.

## Client core

Add one function to `SRC/classchat/client_core.py`:

```text
recv_ready(sock, reader) -> list[dict] | None
```

- One `recv` of up to 4096 bytes. Not a loop, and not `read_message`.
- `b""` means the peer closed. Return `None`.
- Any other bytes go through `reader.feed`. The list may be empty when the frame is incomplete, or it may contain every complete object that was in that chunk.
- The socket stays blocking. `select` has already reported it readable, so this `recv` does not wait for a later packet.

`connect`, `receive_ack`, `send_text`, and `receive` stay. The select loop uses `recv_ready` instead of `receive`.

## Command-line client

`run(host, port, gui=False)` keeps the Stage 1 preamble:

1. Refuse `--gui` with the Stage 5 sentence and status 1, before connecting.
2. `connect`. On `OSError`, print it and exit 1.
3. `receive_ack`. Print its `text`. On `ProtocolError` or `OSError`, print it, close the socket, and exit 1.

Then start the helper and the selector:

- `local, remote = socket.socketpair()`.
- A daemon thread named `stdin` runs the forwarder on `remote`. Daemon so a blocked console read does not keep the process alive after the loop returns.
- `selectors.DefaultSelector`.
- Register `sock` with data `"server"` and `local` with data `"stdin"`, both `EVENT_READ`.
- Hold one `MessageReader` and one `bytearray` for the unfinished line.
- Decode with `sys.stdin.encoding`, or UTF-8 if that encoding is missing.
- In `finally`, close the selector, both ends of the pair, and the server socket.

The forwarder uses one `os.read` of up to 1024 bytes on the stdin file descriptor. A buffered `read` would wait until 1024 bytes or end of file, and a short line would never reach `select`. On `b""` or `OSError` the forwarder stops. In `finally` it shuts down the write side so the selector sees end of file.

## README

The commands do not change. Add one sentence to the how-to-run section: the client waits in `select`, a server message can be printed while a line is unfinished, and `epoll` is not available on Windows. Do not write the technical report.

The report sentence, when that report is written, is: this client waits in `select`. `epoll` is not available on Windows, and Winsock `select` cannot watch the console, so the keyboard is carried on a socket that `select` does watch.

## Implementation order

1. `recv_ready` in `client_core.py`.
2. Replace the `input` / `receive` loop in `cli.py` with the selector, the stdin pair, and the line buffer.
3. Run the checks below.
4. Add the README sentence.

`protocol.py`, `server.py`, `main.py`, `gui.py`, and `crypto.py` are not part of this stage.

## Done when

From the repository root, Stage 1 still works against the unchanged server:

```text
python SRC/main.py server --host 0.0.0.0 --port 5050
python SRC/main.py client --host 127.0.0.1 --port 5050
```

Check each of these:

- After `connected`, a typed line is printed by the server and the same text is printed by the client, without the client blocking in `input()` between the send and the print.
- A second line still makes a second round trip. A blank line still closes the client, and the server prints `client left`.
- A peer can send a frame after the client has received only a partial line, with no newline yet. The client prints that frame before the rest of the line arrives. The partial line is not sent. When the newline arrives, the finished line is sent.
- While the client is connected and neither the socket nor the keyboard has data, the process is blocked in `select`. Over about one second of wall time its CPU time stays well under that second. There is no timeout loop to sample.
- `--gui` still exits 1 without connecting.
- `cli.py` contains `selectors.DefaultSelector` and `selector.select()` with no timeout. It does not reference `epoll`, `settimeout`, or `input()`.

The screenshot for the report is two windows: a line still being typed in the client, and a server frame that has already been printed above it. That screenshot is not a source file.
