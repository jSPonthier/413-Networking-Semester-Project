# What is left

**Course:** CMPS 413
**Project:** ClassChat
**Author:** Justin Ponthier
**ULID:** C00268293

The program is built. Stages 1 through 5 and bonuses A through D are in `SRC`, and `python -m unittest discover -s tests -v` covers the command-line client, the windows, and those bonuses. Do not rebuild that code for the write-up.

The assignment says the project will not be graded if the README or the technical report with screenshots is missing. The README now has the run instructions. What is left is the report, one real screenshot for each section, the packet-capture description, and the AI note. Write those yourself from a live run. `Docs/Final Report.tex` is the report file, and it is empty.

Follow [Docs/Instructions/Networking Semester Project Instruction.pdf](../Instructions/Networking%20Semester%20Project%20Instruction.pdf) for the required sections and [Docs/Instructions/Sample Report.pdf](../Instructions/Sample%20Report.pdf) for the shape. This report is CMPS 413 ClassChat. Keep the facts below. The sample report uses PyQt5, a static shared key, and a different repository, and those do not describe this program.

## 1. Fill in the report

Use `Docs/Final Report.tex`. Include these parts, in this order:

1. Title page: ClassChat, Justin Ponthier, ULID C00268293, CMPS 413, and the date.
2. Introduction: Python, TCP, one server, clients that talk only through that server, and what was built.
3. Feature list. Mark each of these done:
   - Client-server communication using TCP
   - Advanced client using `select`
   - Multi-thread server using a thread and a socket
   - Client-to-client relay
   - Group chat
   - File transfer
   - Offline messages
   - Encryption
4. How to run. Start the server, then a client. Include the command-line commands and the `--gui` commands from the README. Say that `--host` and `--port` are required.
5. One subsection for assignment sections 1 through 4, then one subsection for each bonus. Each subsection needs a short description of how this program does that task and at least one screenshot.
6. AI use, written in your own words: where a tool was used, why, and what you learned. The assignment requires this section when AI was used. Cursor was used while planning, implementing, and testing this project, so this section has to be in the report.

Facts the report has to get right:

- The server is a thread per accepted socket, with a lock around the client map, the groups, and the offline store.
- The command-line client blocks in `select` on the socket and on keyboard input. `epoll` is not available on Windows. Say that in the advanced-client subsection.
- The windows are tkinter. The window does not read stdin. A receiver thread reads the socket, and the main thread updates the widgets.
- A direct message is JSON with `status`, `sender`, `receiver`, and `text`. The frame is a 4-byte length followed by the body.
- A username is one word and is unique among people who are online. It can be used again after that person leaves.
- A message to a username that is not online is stored in server memory and delivered, in order, at that user's next `register`. This includes someone who has never connected. A blank receiver is still an error, and the log line is `Alice to (blank) failed`. A server restart drops the stored messages and the groups.
- Files are capped at 4 MiB. A file for someone who is offline is not stored. The receiver writes `received/` in the directory where that client was started, and a second copy of the same name is saved beside the first.
- After registration, chat, groups, files, and offline replays are encrypted with a new AES-256 key for that connection. The register message, the key exchange, and the registration acknowledgement stay plaintext. The server decrypts with the sender's key and encrypts again for the recipient. Do not paste a private key, a PEM block, or an AES key into the report.

## 2. Take the screenshots

Run the commands in the README on your own machine and capture the real windows. Save the images under `Docs/Screenshots/` and include each one in the matching subsection. A screenshot of the source, or a picture made by hand, does not satisfy the assignment.

Use port 5050 and these names so the pictures match the text: server, Alice, Bob, and Carol. For each shot, the server log and the client that received the message should both be visible when the task is about delivery.

| Subsection | Set up this run | The picture has to show |
| --- | --- | --- |
| 1. TCP client and server | Start the server, then one client. Register as Alice. | The server line `listening on` and `Alice registered`, and the client showing `registered`. |
| 2. Advanced client | Leave Alice's command-line client at `receiver message:`. From Bob, send Alice a line. | Alice's terminal printing Bob's message while the client is still the command-line program. In the text, state that this wait is `select` and that `epoll` is not available on Windows. |
| 3. Multi-client server | Leave Alice, Bob, and Carol connected. | Three clients and the server log showing each person registered. Disconnect one client and include the matching `left` line if it fits in the same figure. |
| 4. Client-to-client relay | Alice sends `Bob Hi, do you know how TCP works?` | Bob's client printing that line and the server log `Alice to Bob`. Take a second picture of a blank receiver: Alice sees `receiver is blank` and the log shows `Alice to (blank) failed`. |
| 5. Windows | One server started with `--gui`, one command-line client, and one client started with `--gui`. Send one message each way. | The server window with the log and the online names, and both clients showing the two directions. |
| Bonus A. Group chat | Alice creates `networking`, adds Bob and Carol, and sends `#networking hello there`. Dave stays connected and is not added. | The group transcript on at least two members, and the server log `Alice to group networking`. Dave's window has no group line. |
| Bonus B. File transfer | Alice sends Bob a small text file with `/file` or the File button. | Bob's `file arrived: received/...` line, the file on disk, and the server log with the filename and size. Take a second picture of a file sent to someone who is offline: `receiver is not online` and `file failed` in the log. |
| Bonus C. Offline messages | With Bob disconnected, Alice sends Bob two direct lines, first and second. Then Bob registers. | The server log `Alice to Bob stored` twice, then Bob's client printing `offline Alice: first` and `offline Alice: second` in that order. Say in the text that a restart clears this memory. |
| Bonus D. Encryption | Follow section 3 below. | Both clients showing a plaintext sentence, plus the capture view in which that sentence is not readable in the bytes after the handshake. |

The group window, the File button, and an offline group line are already implemented. One extra picture of the group window is enough if the command-line group shot already shows the members. Put the offline group delivery in the Bonus C text: a member who is offline gets `[group] offline sender: text` at the next register.

## 3. Capture the encrypted session

Bonus D asks for a capture because the server port is visible on the network. Use Wireshark, or `pktmon` if Wireshark is not installed. Do this on the same machine as the server.

1. Start `python SRC/main.py server --host 127.0.0.1 --port 5050`.
2. Start the capture and restrict it to TCP port 5050.
3. Start Alice and Bob. Wait until both have printed `registered`.
4. Send one sentence you can search for, such as `Bob The capture phrase is maple-harbor.`
5. Stop the capture after Bob's client has printed that sentence.

In the report, describe what you found. You do not need to attach the whole capture. Include a screenshot of one data payload from after both clients have registered, and say that searching the capture for `maple-harbor` does not find it in those payloads. Also say what the handshake is: the client generates an RSA key pair, `register` sends the public key in the clear, the server wraps a fresh 32-byte AES key with RSA-OAEP, and later frames are AES-GCM with a new nonce. A flipped frame is rejected. Alice's client prints `message rejected` and the server log prints `decrypt failed for Alice`. You can describe that result in the text. A screenshot of the rejection is optional.

Do not put a private key, a public-key PEM block, a wrapped key, or an AES key in the report or in a screenshot.

## 4. Check the report before you turn it in

- Every subsection from section 1 through Bonus D has a screenshot from a live run.
- The how-to-run commands in the report are the same commands as the README.
- The offline section says stored messages survive only until the server process stops.
- The encryption section describes the wrap and the capture, and it contains no key material.
- The AI section is your own account of where a tool was used, why, and what you learned.
- From the repository root, `python -m unittest discover -s tests -v` still passes on the tree you submit.
