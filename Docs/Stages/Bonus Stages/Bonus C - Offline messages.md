# Bonus C — Offline messages

**Goal.** A direct message sent while the recipient is disconnected is delivered when they register, including the first time they have ever connected. More than one waiting message arrives in the order it was sent. A blank receiver is still an error and is not stored.

The store is a dict in the server process. A restart drops it. Say that in the README and in the report. Do not write the store to disk.

Bonus B files stay unstored. A file to an offline user is still `receiver is not online`.

## State

```text
_offline: dict[str, list[dict]]
```

Guard it with `_clients_lock`. The key is the recipient username. The value is the pending objects, oldest first. The key may exist for a student who has never been in `_by_name`. That is the assignment case: the instructor sends the work before that student connects.

Do not hold the lock across `_send`.

## What changes in the direct relay

`_relay` today does this when the receiver is not online:

- Send `error` text `receiver is not online`.
- Log `Alice to Bob failed`.

Replace that branch only.

- If `receiver` is blank after `strip`, keep the current behavior: `error` text `receiver is blank`, log `Alice to (blank) failed`, and do not append.
- Otherwise append a copy of the direct object to `_offline[receiver]`.
- Tell the sender `{"type": "ack", "text": "stored for Bob"}`.
- Log `Alice to Bob stored`.

An online receiver is unchanged: forward the same JSON and log `Alice to Bob`. Do not also store that message.

The stored copy keeps `sender`, `receiver`, `text`, and `status`. Delivery changes `type` to `offline`. It does not stay `direct`, or the client cannot tell a live message from a replay.

```json
{"type": "offline", "status": "1", "sender": "Alice", "receiver": "Bob", "text": "hello"}
```

## Delivery

The client learns that register worked from the first reply, `{"type": "ack", "text": "registered"}`. `cli._register_username` and `ClientApp._connect_worker` both block in one `receive` for that reply, and only then start the select loop or the receiver thread. Offline frames must be sent after that ack. If they are sent before it, the client treats the first offline frame as the register result and the register looks like a failure.

On a successful `_claim_name`, in this order:

1. Send the usual plaintext ack, `{"type": "ack", "text": "registered"}`.
2. Under the lock, remove `_offline[username]` and keep the list. If the key is absent, the list is empty.
3. Outside the lock, `_send` each object in that list, with `type` set to `offline`, to this socket.
4. Do not put those objects back. A disconnect in the middle of step 3 drops whatever was not sent yet. The happy path sends the whole list.

Do this even when the list is empty. The ack is still sent.

A second register of the same name, while the first socket is still online, still fails with `username taken` and does not drain the store. The store is drained by the register that claims the name.

## Command line and GUI

No new outgoing command. Alice still types `Bob hello`. She sees `stored for Bob` instead of `receiver is not online` when Bob is absent.

When an `offline` object arrives:

- CLI prints `offline Alice: hello`.
- GUI appends that same line to the direct transcript.

Do not print it with the live direct format `Alice: hello`. The `offline` prefix is how the later screenshot shows the replay.

`_print_message` and `_format_incoming` both need this branch before the generic `text` branch, because an offline object also has `text`.

## If Bonus A is already implemented

A group send currently skips offline members and tells the sender `skipped offline: Bob`. Replace that skip.

For each offline member, append a copy of the group send object to `_offline[member]`. On delivery, set `type` to `offline` and keep `action`, `group`, `sender`, and `text`.

```json
{
  "type": "offline",
  "action": "send",
  "group": "networking",
  "sender": "Alice",
  "text": "hello"
}
```

Tell the sender one ack, not one per member: `{"type": "ack", "text": "stored for Bob, Carol"}`. Names are sorted. Log `Alice to group networking stored Bob, Carol`.

Online members of that group still get the live `group` send object, including the sender. They do not get a second copy from the store.

CLI print for a stored group line: `[networking] offline Alice: hello`. GUI appends that line to the `networking` window if it is open, and opens the window if a roster has already been seen. If the user has never seen that group, still append the line to the direct transcript so a first login does not drop it. A roster is not invented by this bonus.

If Bonus A is not in the tree, ignore this section. Do not create `_groups`.

## README

Add one sentence: messages sent to a username that is not online are kept in server memory and delivered at that user's next `register`, and a server restart clears them. A blank receiver is still an error.

## Done when

- Bob has never connected during this server process. Alice sends `Bob first` and then `Bob second`. Alice sees `stored for Bob` twice. The log contains `Alice to Bob stored` twice. Bob then registers. After `registered`, Bob sees `offline Alice: first` and then `offline Alice: second`. He does not see them before the ack.
- Bob disconnects. Alice sends `Bob third`. The log says it was stored. Bob registers again and sees `offline Alice: third` and does not see `first` or `second` again.
- Alice sends `Bob` with no text. The CLI prints the direct usage line and the server stores nothing. A raw direct object with `receiver` `""` still returns `receiver is blank` and does not create an `_offline` entry.
- While Bob is online, Alice's message is a live relay. Bob sees `Alice: live`, not `offline Alice: live`. The store does not gain a copy.
- Restart the server process. A message stored before the restart is not delivered.

Screenshot the sender being told the message was stored, and Bob's later delivery. The screenshot is not a source file.
