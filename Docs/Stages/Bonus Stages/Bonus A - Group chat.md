# Bonus A — Group chat

**Goal.** One group message is visible to every current member of that group, including the sender. A client who is not a member does not see it.

This adds a `group` path beside the Stage 4 direct relay. Direct chat, registration, the accept loop, and `--gui` stay as they are. `protocol.py` already reserves the type string `group`. Do not add a second frame format.

Groups live in this server process only. A restart drops them.

## State

Guard this map with the existing `_clients_lock`. Do not hold that lock across `read_message` or `_send`.

```text
_groups: dict[str, set[str]]
```

The key is the group name. The value is the set of member usernames. A member does not have to be in `_by_name`. That is how the instructor adds a student who has not connected yet.

Create puts the sender in the set. The sender is a member. Leave removes only the sender. Add adds the named user. Nobody can remove a different user.

An empty set stays in the map. The name remains taken for the life of the process, which matches "create fails if the name is already in use."

## JSON

Every group command and every group event uses `type` `group`. The CLI commands and the GUI buttons build these same objects. `client_core` grows four send helpers, and both front ends call them. `gui.py` does not assemble a different shape.

| Action | Object |
| --- | --- |
| Create | `{"type": "group", "action": "create", "group": "networking", "sender": "Alice"}` |
| Add | `{"type": "group", "action": "add", "group": "networking", "member": "Bob", "sender": "Alice"}` |
| Leave | `{"type": "group", "action": "leave", "group": "networking", "sender": "Alice"}` |
| Send | `{"type": "group", "action": "send", "group": "networking", "sender": "Alice", "text": "hello"}` |

Names are one word, the same rule as usernames: non-blank after `strip`, and no whitespace inside. The stored group name does not include `#`.

Server replies, also `type` `group`, so the GUI can open and close windows from the same queue it already drains:

| When | Who receives it | Object |
| --- | --- | --- |
| Membership changed and this user is still a member | Each online member | `{"type": "group", "action": "roster", "group": "networking", "members": ["Alice", "Bob"], "sender": "server"}` |
| This user just left | That user only | `{"type": "group", "action": "left", "group": "networking", "sender": "server"}` |
| A message was delivered | Each online member, including the sender | The same send object that arrived, not a rebuilt one |

`members` is sorted. Send the roster after create, after a successful add, and after a leave to whoever is still in the group and online. Send `left` to the user who left, if they are online.

Errors stay `{"type": "error", "text": "..."}` and go only to the client that sent the command.

| Case | `text` |
| --- | --- |
| Create and the name is already a key | `group already exists` |
| Create or add or leave or send with a bad group name | `group name must be one word` |
| Add and `member` is missing, not a string, or blank | `member name is blank` |
| Add and `member` contains whitespace | `member name must be one word` |
| Add and that user is already in the set | `Bob is already in networking` |
| Leave or send and the group does not exist | `no such group` |
| Leave and the sender is not a member | `not a member of networking` |
| Send and the sender is not a member | `not a member of networking` |
| Send and `text` is missing or blank after `strip` | `message is blank` |

A non-member does not receive the send object and does not receive a roster.

## Send

`_handle_client` currently calls `_relay` for every frame after register, and `_relay` rejects anything that is not `direct`. Branch first:

- `type` `group` goes to `_group`.
- `type` `direct` stays on the current `_relay` path.
- Anything else stays `expected direct` until Bonus B adds `file`.

`_group` reads `action`. An unknown action is `error` text `unknown group action`.

Create, add, and leave update `_groups` under the lock, log, release the lock, then send rosters and errors. Copy the member set and the online sockets out of the lock before `_send`. Two group sends must not interleave bytes on one socket: `_send` already takes that client's `send_lock`.

On send:

1. Reject a bad name, a missing group, a sender who is not a member, or a blank message, as in the table.
2. Copy the member set.
3. Split it into online and offline. Online means the username is in `_by_name`. The sender is online and is a member, so the sender is in the online list.
4. `_send` the original send object to each online member, including the sender. That is why the sender's transcript matches the others. Do not also draw a local copy in the client or the line appears twice.
5. Offline members, including names that have never been in `_by_name`, are skipped. Send the sender one error whose text is `skipped offline: Bob, Carol`. Names are sorted. If nobody was skipped, do not send that error.

Log lines, through `_log`:

| Event | Line |
| --- | --- |
| Create | `Alice created group networking` |
| Add | `Alice added Bob to networking` |
| Leave | `Alice left group networking` |
| Send | `Alice to group networking` |
| Skip | `Alice to group networking skipped Bob, Carol` |

Do not log the message body.

## Bonus C seam

Implement the skip above first. When Bonus C is implemented, it replaces only step 5. Offline members are stored instead of skipped, and the sender is told they were stored. Do not store them in this bonus. A group message is not a direct message and must not enter the direct offline path by accident.

## Client core

Add helpers that only call `send_message` with the objects in the table:

- `send_group_create(sock, sender, group)`
- `send_group_add(sock, sender, group, member)`
- `send_group_leave(sock, sender, group)`
- `send_group_send(sock, sender, group, text)`

No socket work in `gui.py` beyond calling these.

## Command line

In the select loop, handle a finished line before `_split_command`:

| Typed line | Result |
| --- | --- |
| `#networking hello there` | `send_group_send` for `networking` and text `hello there` |
| `#networking` with no text | Print `usage: #group message` and do not send |
| `/group create networking` | `send_group_create` |
| `/group add networking Bob` | `send_group_add` |
| `/group leave networking` | `send_group_leave` |
| `/group` followed by anything else | Print `usage: /group create NAME` and also `usage: /group add NAME MEMBER` and `usage: /group leave NAME` |
| Anything else | The existing direct split |

`#` is not part of the group name. The group token is one word. The rest of the line, spaces included, is the text.

When a group object arrives, do not use the direct printer.

| Incoming `action` | Print |
| --- | --- |
| `send` | `[networking] Alice: hello` |
| `roster` | `[networking] members: Alice, Bob` |
| `left` | `[networking] you left` |
| `error` | The error `text`, unchanged |

A direct message is still `Alice: hello` with no brackets.

## GUI

The main window gains a group-name entry and a Create button. Create calls `send_group_create` with that name. This is how the first group window can exist. If the name entry is blank, set the status to `group name must be one word` and do not send.

When a `roster` arrives for a group this window does not have, open a `Toplevel`. When a `roster` arrives for one it has, refresh that window. When `left` arrives, destroy that `Toplevel`. Incoming `send` for that group appends `[sender]: text` to that window's transcript and not to the direct transcript.

Each group window contains:

- The group name as the title.
- A listbox of the roster members.
- A scrolled transcript, disabled the same way as the direct transcript.
- A member-name entry and an Add button. Add calls `send_group_add` for this group.
- A Leave button. Leave calls `send_group_leave` for this group.
- A message entry and a Send button. Send calls `send_group_send`. Return in the message entry sends. A blank message sets the status to `message is blank` and does not send.

Those buttons emit the same JSON as the CLI commands. Do not draw the outgoing group line locally. The server sends the send object back to the sender, and the transcript appends it then.

The direct-message widgets are unchanged.

## Done when

Three registered clients, Alice, Bob, and Carol.

- Alice creates `networking`. Bob is not a member. Alice sends `#networking hello`. Bob's client does not show it. Alice's client shows `[networking] Alice: hello`. The server log contains `Alice created group networking` and `Alice to group networking`.
- Alice adds Bob, then Bob adds Carol, including while Carol is disconnected. Carol's first `register` does not by itself join the group. After Carol is online and has been added, Carol's GUI opens a `networking` window whose member list shows all three. If Carol is a CLI client, Carol prints the roster line.
- One of the three sends a group message. All three show `[networking] Sender: text`. A fourth registered client, Dave, who was never added, does not show it.
- Alice leaves. She sees `[networking] you left` and the window closes on the GUI. Bob and Carol still see later messages. Alice does not.
- `/group create networking` a second time prints `group already exists` on Alice's client.
- `/group add networking` with no member prints `member name is blank` or the usage line and does not change the set.

Screenshot the group transcript on at least two clients and the server log. The screenshot is not a source file.
