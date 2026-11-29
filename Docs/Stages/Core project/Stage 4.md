# Stage 4 — implementation plan

**Goal.** The server is a relay with an online client list. A typed username, receiver, and message become the JSON fields. Alice's message shows up on Bob's client and in the server log. A missing or blank receiver produces an `error` for the sender, and the log still shows that attempt.

This replaces the Stage 3 echo. The accept loop, one thread per socket, and the lock stay. `main.py` and `protocol.py` do not change.

## Online list

A connection and a username are different. The thread exists as soon as `accept` returns. The name enters the online map only after a successful `register`.

| Structure | Holds |
| --- | --- |
| `_Client` | socket, accept address, `username` or `None`, and a `send_lock` |
| `_clients` | socket to `_Client`, including clients who have not registered |
| `_by_name` | username to `_Client`, only names currently online |
| `_clients_lock` | both maps, and the join, leave, and `registered` lines |

Usernames are unique among clients in `_by_name`. The map lives in this process only. When that client leaves, the name is removed, so the same student can register again. Two sockets cannot hold the same name at once. A name with a space is rejected, because the client addresses someone by a single first token.

The lock is not held across `read_message` or `send_message`. Every write to one socket takes that client's `send_lock`, so two relays onto Bob cannot interleave bytes. Lookup takes `_clients_lock`, copies the `_Client`, releases it, then takes `send_lock`. `_forget` takes the locks in that same order.

`_register` still runs on the accepting thread: create the `_Client`, store it by socket, print `client joined from {address}`. It does not send an acknowledgement. The acknowledgement means the username was accepted.

`_forget` removes the socket. If `_by_name` still points at this `_Client`, it removes the username too. It prints `client left from {address}` once. If a username was set, it also prints `{username} left`. Then it closes the socket under `send_lock`.

## Register

The first frames on a new socket must be `register`. The object is:

```json
{"type": "register", "username": "Alice"}
```

`_claim_name` is the only place a name is published.

- Missing `username`, a non-string, or a blank string after `strip`: `error` text `username cannot be blank`. The socket stays unregistered.
- Any remaining whitespace: `error` text `username must be one word`.
- The socket already has a name: `error` text `already registered`. The old name stays.
- The name is already in `_by_name`: `error` text `username taken`. The existing owner stays. This socket is not closed. The client may send another `register`.
- Otherwise store the stripped name, print `Alice registered`, and send `{"type": "ack", "text": "registered"}`.

Any other `type` before a successful register gets `error` text `register first`.

An `error` object is always `{"type": "error", "text": "..."}` and is sent only to the client that caused it.

## Direct

After the socket has a username, each frame is a relay attempt.

1. If `type` is not `direct`, send `error` text `expected direct`. Do not forward.
2. Read `sender`, `receiver`, and `text` from the object. A non-string `sender` or `receiver` is treated as `""`. Do not rebuild or rewrite the object.
3. A receiver that is blank after `strip` is not a lookup. Send `error` text `receiver is blank`. Log `{sender} to (blank) failed`.
4. If `receiver` is not a key in `_by_name`, send `error` text `receiver is not online`. Log `{sender} to {receiver} failed`. Do not store the message.
5. If the name is online, `send_message` that same object to that socket. Log `{sender} to {receiver}`. If that send raises `OSError`, log `{sender} to {receiver} failed` and send `receiver is not online` back to the originator.

The originator does not get a copy unless they are the receiver. Nothing is echoed.

`ProtocolError`, `ConnectionError`, and `OSError` on the thread's own read still end the thread and run `_forget`. A killed process is that path. The other clients stay connected.

## Client core

`send_register(sock, username)` sends the register object.

`send_text(sock, sender, receiver, text)` sends `direct_message(sender, receiver, text)`. The three strings are arguments. No empty names are hardcoded inside it.

`receive` and `recv_ready` stay. `receive_ack` stays available. The command line uses `receive` for the register reply so an `error` frame is returned instead of raised.

## Command line

`run` still refuses `--gui` before connecting. After `connect`:

1. Prompt `username: ` with `input`, before `select` starts. Nothing else is reading stdin yet.
2. `strip` the name. If it is empty or contains whitespace, print `username must be one word` and prompt again without sending.
3. `send_register`, then `receive`. On `ack`, print its `text` and keep the username. On anything else, print it and prompt again. End of file exits with status 1.
4. Print `receiver message:` and enter the existing select loop with that username.

The select loop is unchanged: no timeout, stdin still crosses a socket pair, a partial line is not sent, a blank line quits. A non-blank line is split once, on the first whitespace. The first token is the receiver and the rest is the text, spaces included. A line with no message prints `usage: receiver message` and does not send.

Incoming `direct` frames print `{sender}: {text}`. Any other frame with `text` prints that text, so `registered` and `receiver is not online` are visible. A frame with no `text` prints the object.

## README

Replace the echo sentence. Tell the reader to start the server, then one client per terminal, type a one-word username, then a line `Bob Hi, do you know how TCP works?`. Say that Bob's client prints that message, an unknown name prints an error on the sender's client, and the server log shows `sender to receiver` for both the delivery and the failure.

## What this stage does not do

Offline storage, groups, files, encryption, and the GUI stay absent. A receiver who is not online is an error, never a queued message.

## Implementation order

1. Server maps, register, relay, and leave.
2. `send_register` and the new `send_text` arguments.
3. Username prompt, line split, and direct-message display in `cli.py`.
4. README.
5. The checks below, with real processes.

## Done when

From the repository root, one server and the Stage 2-or-later client command:

```text
python SRC/main.py server --host 0.0.0.0 --port 5050
python SRC/main.py client --host 127.0.0.1 --port 5050
```

Check each of these:

- Alice and Bob both reach `registered`. Alice's line `Bob Hi, do you know how TCP works?` is printed on Bob's client as `Alice: Hi, do you know how TCP works?` and is not printed on Alice's client.
- The server log contains `Alice to Bob`.
- Alice's line to a name that is not online prints `receiver is not online` on Alice's client only. The log contains `Alice to Nobody failed`.
- A second process that registers `Alice` prints `username taken`, stays connected, then registers `Carol` and can receive a message Carol alone sees.
- After Bob's process is killed, the log contains `Bob left`, and Alice's next message to Bob prints `receiver is not online`. A new client can register `Bob` again.
- A raw client receives the same JSON object that was sent, including `sender`, `receiver`, `text`, and `status`. A blank `receiver` returns `receiver is blank` and the log contains `to (blank) failed`. A `direct` frame before `register` returns `register first`.
- The server process is still running after those leaves.

The screenshot for the report is Alice's client, Bob's client with the relayed line, and the server log, plus Alice's visible error for the unknown name. That screenshot is not a source file.
