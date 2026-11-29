# ClassChat

CMPS 413 semester project.

**Author:** Justin Ponthier
**ULID:** C00268293

ClassChat is a Python TCP chat system for a class. Students and the instructor connect to one server, and the server forwards the conversation. Clients do not connect to each other directly.

The work is staged in [stages.md](stages.md). The required path is a command-line client and a threaded server: connect, send and receive at the same time with `select`, support many clients, and relay a JSON message from one named user to another. The command line is the default and is where I/O multiplexing is demonstrated.

A tkinter GUI is planned on the same protocol, so a command-line user and a GUI user can chat with each other. Bonus work on that same path adds group chat, file transfer, delivery of messages that arrived while someone was offline, and encrypted sessions.

A how-to-run section, screenshots, and a technical report are required before this project can be graded. Those will be added as the stages in [stages.md](stages.md) are implemented.
