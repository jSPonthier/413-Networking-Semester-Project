# Stage 1 — implementation plan

**Goal.** One server and one client exchange bytes over TCP. A line typed in the client arrives at the server, and a reply arrives at the client.

This plan covers only the Stage 1 steps in [stages.md](stages.md). The length-prefixed JSON frame already exists. Stage 1 calls it. It does not change the frame.

## What is already done

`SRC/classchat/protocol.py` frames every message as a 4-byte big-endian length plus one UTF-8 JSON object.

| Function | Use it in Stage 1 for |
| --- | --- |
| `send_message(sock, obj)` | Every write. It finishes a partial send. |
| `read_message(sock)` | Every read. It blocks until the declared number of bytes has arrived, then parses one object. |
| `direct_message(sender, receiver, text)` | The typed line and the server reply. `status` stays the string `"1"`. |
| `ACK` | The connection acknowledgement. |

`read_message` does not treat a short `recv` as a message. Stage 1 code must not call `recv` or `send` on chat bytes itself.

`SRC/classchat/__init__.py` already marks the package. Leave it as it is.

These files are empty and are the Stage 1 work: `SRC/main.py`, `SRC/classchat/server.py`, `SRC/classchat/client_core.py`, `SRC/classchat/cli.py`.

## Leave for later stages

Stage 1 accepts one client and handles that socket on the main thread with blocking calls.

| Later stage | What it adds | Stage 1 behavior |
| --- | --- | --- |
| Stage 2 | `selectors.DefaultSelector` on the socket and stdin | The CLI blocks on stdin, then blocks on the socket |
| Stage 3 | `accept` loop, one thread per client, shared maps and a lock | One `accept`, then that connection runs on the main thread |
| Stage 4 | `register`, unique usernames, relay to another client, `error` when the receiver is offline | No second client, no username prompt, no forwarding |
| Stage 5 | tkinter window | `--gui` is parsed and refused |
| Bonuses | Groups, files, offline store, session keys | No message types except `ack` and `direct` |

`socketserver` stays unused. So does a `select` server. `gui.py`, `crypto.py`, and `requirements.txt` stay empty.

## Exchange

The acknowledgement is once per connection. The typed line and the reply then repeat until the client closes. That repeated blocking exchange is the loop Stage 2 replaces.

```mermaid
sequenceDiagram
  participant CLI
  participant Core as client_core
  participant Server
  CLI->>Core: connect(host, port)
  Core->>Server: TCP handshake
  Server->>Core: ack frame
  Core->>CLI: print acknowledgement
  loop until the client closes
    CLI->>Core: one stdin line
    Core->>Server: length-prefixed JSON
    Server->>CLI: server window prints the text
    Server->>Core: reply frame
    Core->>CLI: print the reply
  end
```

Acknowledgement, sent by the server immediately after `accept`:

```json
{"type": "ack", "text": "connected"}
```

The client waits until `read_message` returns an object whose `type` is `ack`. Any other first object is a failure: print it and exit.

A typed line `Hi, do you know how TCP works?` is sent with `direct_message`. Sender and receiver are empty strings. Stage 4 fills those in from user input. Stage 1 only has one line of text.

```json
{
  "type": "direct",
  "status": "1",
  "sender": "",
  "receiver": "",
  "text": "Hi, do you know how TCP works?"
}
```

The server prints that `text`, then sends the same words back. The reply uses `direct_message` with sender `"server"` and the same receiver and text. The client prints the reply `text`. The console already shows what was typed; the printed reply is what came back from the socket.

Bodies stay plaintext JSON. Nothing in Stage 1 encrypts a frame.

## Entry point

`SRC/main.py` is the only program. It chooses server or client and passes the command-line host and port through. Host and port are required flags. They are not defaults and they do not appear as address literals in `server.py`, `client_core.py`, or `cli.py`.

```text
python SRC/main.py server --host 0.0.0.0 --port 5050
python SRC/main.py client --host 127.0.0.1 --port 5050
```

Running `SRC/main.py` puts `SRC` on the import path, so `import classchat` works from the repository root.

Argument rules:

- Subcommands are `server` and `client`. One of them is required.
- Both subcommands require `--host` and `--port`.
- `--port` is an integer from 1 through 65535. Anything else fails in argument parsing.
- The client subcommand accepts `--gui` as a store-true flag. Stage 5 is what opens a window. In Stage 1, `cli.run` sees `gui=True`, prints that the window is not available yet, and exits with a non-zero status. The default, with the flag omitted, is the command-line client.
- `main(argv=None)` parses `argv` or the real command line, then calls `server.serve(host, port)` or `cli.run(host, port, gui=gui)`.
- The `if __name__ == "__main__"` block calls `main()`.

## Server

All of this lives in `serve(host, port)` in `SRC/classchat/server.py`. The steps stay in this order.

1. Create an `AF_INET`, `SOCK_STREAM` socket.
2. Set `SO_REUSEADDR` so a demo can bind the same port again after a restart. Then bind `(host, port)` from the arguments.
3. `listen(1)`. Print `listening on {host}:{port}`.
4. `accept` one client. Print `client joined from {address}`.
5. `send_message` the `ack` object above.
6. `read_message` one object. Print `received: {text}`.
7. `send_message` the echo object above.

Steps 6 and 7 repeat. A blank `text` is still a message: print it and echo it. Stage 1 does not interpret commands.

When the client closes, `read_message` raises `ProtocolError` because the next header never arrives. Catch that, print `client left`, and exit the loop. That is the Stage 1 leave log. A `ConnectionError` or `OSError` on the accepted socket uses the same path.

Close the accepted socket and the listening socket in a `finally`. After that one client leaves, `serve` returns. A second connection is Stage 3; this function does not accept it.

Do not set a socket timeout. Do not start a thread. Do not build a client map.

## Client core

`SRC/classchat/client_core.py` owns the socket. It does not read stdin and it does not print. The GUI in Stage 5 has to be able to call these same functions.

- `connect(host, port)` creates an `AF_INET`, `SOCK_STREAM` socket, connects to `(host, port)`, and returns it. A refused connection propagates to the CLI.
- `receive_ack(sock)` calls `read_message`. It returns the object when `type` is `ack`. Otherwise it raises `ProtocolError`.
- `send_text(sock, text)` calls `send_message(sock, direct_message("", "", text))`.
- `receive(sock)` calls `read_message` and returns the object.

No `select`, no receiver thread, and no queue in this stage.

## Command-line client

`run(host, port, gui=False)` in `SRC/classchat/cli.py` is the blocking front end.

1. If `gui` is true, print one line that the window is Stage 5 and raise `SystemExit(1)`.
2. `connect`. On `OSError`, print the failure and raise `SystemExit(1)`.
3. `receive_ack`. Print its `text` (`connected`). On `ProtocolError` or `OSError`, print the failure, close the socket, and raise `SystemExit(1)`.
4. Read stdin one line at a time. Strip the trailing newline only. A blank line, or end of file, ends the loop. A blank line is not sent.
5. For each remaining line, `send_text`, then `receive`. Print the reply `text`. If that field is missing, print the whole object so the reply is still visible.
6. Close the socket in a `finally`, including on `KeyboardInterrupt`.

This loop is half-duplex on purpose. The process is blocked inside `input` or inside `read_message`. It is not a timeout poll. Stage 2 is what watches the socket and stdin at the same time.

Use `input()` rather than iterating `sys.stdin`, so one line at a time is explicit and `KeyboardInterrupt` stays easy to close. `input()` blocks. That satisfies the Stage 1 command-line requirement.

## README

When the two commands run, add a how-to-run section to `README.md`. The build plan says the README only states intent until the commands exist, and that it should be updated once they do. Point the existing stages link at `Stages/stages.md`.

The new section should tell the reader to start the server in one terminal, then the client in another, using the two commands above. One sentence is enough to say that a typed line is printed by the server and the reply is printed by the client. Mention that `--gui` is reserved for Stage 5.

Do not write the technical report and do not invent screenshots. The report is written after the stages that will be submitted are working.

## Implementation order

1. `client_core.py` — connect, acknowledgement, send, receive. No printing.
2. `server.py` — the seven steps, then the receive/reply loop until the client closes.
3. `cli.py` — stdin, printing, and cleanup. It calls `client_core` only.
4. `main.py` — subcommands and the three flags.
5. Run the two processes and confirm the checks below.
6. Update the README how-to-run section.

`protocol.py` needs no change for this stage.

## Done when

Two terminals, from the repository root:

```text
python SRC/main.py server --host 0.0.0.0 --port 5050
python SRC/main.py client --host 127.0.0.1 --port 5050
```

Check each of these:

- The client prints `connected` only after the server has accepted it.
- A typed line appears in the server window as `received: ...`.
- The same line is printed again by the client as the reply.
- A second line makes a second round trip while both processes are still running.
- A blank line in the client closes it. The server prints `client left` and returns.
- Starting the client while no server is listening fails with a visible error and a non-zero exit.
- Binding a second server to the same host and port fails with a visible error.
- `python SRC/main.py client --host 127.0.0.1 --port 5050 --gui` exits without opening a window and without connecting.
- Omitting `--host` or `--port` fails in argument parsing.
- `server.py`, `client_core.py`, and `cli.py` contain no host or port literals.

Capture one screenshot that shows both windows: the typed line in the server window and the reply in the client window. That screenshot belongs in the later report, under the Stage 1 section. It is not a source file.
