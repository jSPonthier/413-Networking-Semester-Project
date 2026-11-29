# Bonus B — File transfer

**Goal.** Alice sends one file to Bob through the server. Bob writes the same bytes to disk. The server logs the transfer and does not log the bytes. If Bob is offline, Alice gets an error and nothing is stored.

Frames stay length-prefixed JSON. A chunk is one JSON object. The bytes travel as base64 in `text` so the frame stays UTF-8. This is not a raw binary frame. `protocol.py` already reserves the type string `file`.

Offline file storage is not part of this bonus. Bonus C stores text, not files. A file to an offline user is always an error, even after Bonus C exists.

## Limits

```text
MAX_FILE_BYTES = 4 * 1024 * 1024
CHUNK_BYTES = 48 * 1024
```

Put both constants in `client_core.py` and use the same numbers in the server check. 4 MiB is the cap. A larger file never starts a transfer. 48 KiB is the raw size of every chunk except the last, which may be shorter. An empty file is one chunk: `size` 0, `count` 1, `index` 0, `text` `""`.

The server rejects `size` above 4 MiB even if a client skips the local check. It does not read the base64 into the log.

## JSON

One object per chunk. The server forwards that same object. It does not rebuild it.

```json
{
  "type": "file",
  "sender": "Alice",
  "receiver": "Bob",
  "filename": "notes.txt",
  "size": 1200,
  "index": 0,
  "count": 1,
  "text": "<base64 of this chunk>"
}
```

| Field | Rule |
| --- | --- |
| `filename` | The base name only. No directory, no `..`, no `/`, no `\\`. `pathlib.Path(path).name` on the sender. Reject an empty name |
| `size` | Total file length in bytes. The same number on every chunk |
| `index` | Zero-based integer |
| `count` | Number of chunks, an integer greater than zero |
| `text` | Standard base64 of this chunk's raw bytes, or `""` for an empty file |

`index` runs from 0 through `count - 1` with no gaps. The concatenation of the decoded chunks is exactly `size` bytes.

## Server

`_relay` currently answers a non-direct frame with `expected direct`. Branch `type` `file` to `_file` before that error. Leave `direct` and, if Bonus A exists, `group` on their own branches.

On each chunk:

1. If `receiver` is missing, not a string, or blank after `strip`, send `error` text `receiver is blank`. Do not forward. Log `Alice to (blank) file failed`. Do not store.
2. If `filename` is not a safe base name, or `size`, `index`, or `count` is not a usable integer, or `index` is outside `0 .. count - 1`, send `error` text `bad file chunk`. Do not forward.
3. If `size` is greater than `MAX_FILE_BYTES`, send `error` text `file is larger than 4 MiB`. Do not forward.
4. If the receiver is not in `_by_name`, send `error` text `receiver is not online`. Log `Alice to Bob file failed`. Do not store the chunk.
5. Otherwise `_send` the same object to the receiver's socket. On the first forwarded chunk of a file (`index` 0), log once: `Alice to Bob file notes.txt 1200`. Do not log `text`. Do not log later chunks.

Look up the target under `_clients_lock`, then `_send` outside that lock. `_send` already holds the target `send_lock`.

If the receiver leaves between chunks, the next chunk hits step 4. The sender sees `receiver is not online`. The partial file is the receiver's problem: they discard an unfinished file when the sender or the transfer is abandoned. The server does not track chunks.

## Client core

`send_file(sock, sender, receiver, path) -> None` is the only send path. The CLI and the GUI both call it.

- Open `path` in binary mode and read the whole file, up to the cap. If it is larger than `MAX_FILE_BYTES`, raise `ValueError` with `file is larger than 4 MiB` and send nothing.
- If the path is missing, let `FileNotFoundError` propagate. The caller prints it.
- Split into `CHUNK_BYTES` pieces. `count` is the number of pieces, or 1 when the file is empty.
- For each piece, `send_message` one `file` object. Base64 uses `base64.standard_b64encode` and ASCII text.

`receive` stays a single frame. Reassembly does not belong in the server.

## Receiving

Both front ends share one assembler in `client_core.py`:

```text
IncomingFiles.add(message) -> path | None
```

Key an in-progress file by `(sender, filename, size, count)`. Keep a dict of `index` to decoded bytes. `add` returns `None` until every index from 0 through `count - 1` is present. Then it concatenates in index order, checks the length equals `size`, writes the file, and returns the path. A wrong length or a bad base64 string raises `ValueError` and stores nothing for that chunk.

Write under `received/` in the process's current working directory. Create the directory if needed. The file name is the `filename` field. If `received/notes.txt` already exists, use `received/notes-2.txt`, then `received/notes-3.txt`, and so on. Do not overwrite.

The caller prints one line and only then: `file arrived: received/notes.txt`. Use the path that was actually written. Do not print base64. Do not print one line per chunk.

## Command line

Before the direct split, a finished line that starts with `/file ` is a transfer:

```text
/file Bob C:\homework\notes.txt
```

The first token after `/file` is the receiver. The remainder is the path, spaces included. `/file` without both parts prints `usage: /file RECEIVER PATH` and does not send.

On success the command returns quietly until the other side is the receiver. The sender does not write a local copy of the received file. If `send_file` raises `ValueError` or `FileNotFoundError`, print that exception and leave the socket open.

When a `file` frame arrives, pass it to `IncomingFiles`. When `add` returns a path, print `file arrived: received/notes.txt`. A `file` frame must not fall through to the direct printer, or the base64 lands in the transcript.

## GUI

Add a File button on the main window, next to Send. It calls `tkinter.filedialog.askopenfilename`. If the user cancels, do nothing. The recipient is the existing To field. If that field is blank, set the status to `Choose a recipient first.` and do not open the dialog.

On a chosen path, call `send_file` with the window's username, the recipient, and the path. Do that on a worker thread so a multi-megabyte read does not freeze the window. Post the result to the existing queue. On success, set the status to `sent notes.txt to Bob`. On failure, set the status to the exception text.

Incoming `file` frames travel the receiver thread and the same queue as direct messages. The drain handler gives them to the same `IncomingFiles` instance. When a path comes back, append `file arrived: received/notes.txt` to the direct transcript and set the status to that same line. Do not insert the base64.

## Done when

- Alice sends a small file to an online Bob with `/file` or the File button. The bytes under Bob's `received/` path match the source file. The server log contains `Alice to Bob file notes.txt` and the size, and it does not contain a base64 line.
- A second send of the same name does not overwrite the first file. Bob is told the path that was written.
- Alice sends a file to a username that is not in `_by_name`. Alice sees `receiver is not online`. Bob, after he later registers, does not receive the file. Nothing was queued.
- A file larger than 4 MiB is refused before any chunk is sent, and the sender sees `file is larger than 4 MiB`.
- An empty file arrives as a zero-byte file and still logs the transfer.

Screenshot both clients. The screenshot is not a source file.
