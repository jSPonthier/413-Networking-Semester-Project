# Bonus D — Encryption

**Goal.** After a client has registered, a capture on the server port does not show chat text. Both clients still show the plaintext. A flipped bit in a frame is rejected instead of being displayed.

Each connection has its own AES-256 key. The server decrypts with the sender's key and re-encrypts with the recipient's key. Clients do not share one global key. There is no static key and no static IV.

`cryptography` is imported only from `crypto.py`. `requirements.txt` contains one line: `cryptography`. No other package is added.

## What stays plaintext

These frames stay length-prefixed UTF-8 JSON, using today's `send_message` and `read_message`:

- `register`
- `key_exchange`
- the `ack` of that registration (`text` is still `registered`)
- an `error` from a failed register or a bad public key

Everything after the registration ack is ciphertext: direct chat, group traffic, file chunks, offline replays, and later errors such as `receiver is blank`. The 4-byte big-endian length is the length of the ciphertext bytes, not the JSON.

## Handshake order

The CLI and the GUI both block in one `receive` today and expect the register reply to be an ack or an error. Encryption inserts `key_exchange` before that ack, so both front ends must use one helper that reads the extra frame. Do not leave a plaintext send path in either front end. A mixed client will fail decrypt and be disconnected.

`client_core.Session` owns the socket, the RSA private key, and the AES key.

`open_session(host, port)` connects with `connect` and generates the RSA key pair. It sends nothing.

`Session.register(username)`:

1. Send plaintext `register` with the username and the public key PEM:

```json
{"type": "register", "username": "Alice", "public_key": "<PEM>"}
```

2. Read one plaintext frame.
   - If it is `error`, return that object. `aes_key` stays unset. The caller asks for another name on the same session and the same key pair.
   - If it is not `key_exchange`, raise `ProtocolError`.
3. Unwrap the AES key with the private key. The private key is never sent and never logged.
4. Read one more plaintext frame. It is the registration ack on success. Store the AES key only after the unwrap succeeds, and return the ack.
5. After this method returns an ack, `Session.send` and `Session.receive` use ciphertext.

`cli._register_username` and `ClientApp._connect_worker` call `open_session` once, then `register` in the retry loop. They stop calling `send_register` and the bare `receive` for that handshake. The select loop and the GUI receiver thread then call `Session.receive`. Sends call `Session.send`.

## Server handshake

Validate the username with the existing `_claim_name` rules, but load the public key before claiming the name. A bad key must not take the username.

`public_key` must be a string of PEM that `crypto.load_public_key` accepts. Otherwise send plaintext `error` text `invalid public key` and do not claim.

On a claim failure, send the existing plaintext error (`username taken`, and the others). Do not create an AES key.

On success, in this order:

1. Generate a fresh 32-byte AES key and keep it on that `_Client`.
2. Send plaintext `key_exchange` with the wrapped key. Use `send_message`, not the encrypted send:

```json
{"type": "key_exchange", "key": "<base64 of the RSA-OAEP ciphertext>"}
```

3. Send the plaintext ack `{"type": "ack", "text": "registered"}`.
4. Set `client.secure = True`.
5. If Bonus C is present, deliver the offline list now. Those frames go through the encrypted `_send`, because step 4 has run. They are ciphertext. They still follow the ack, so the client's one handshake reader is already finished.

Until step 4, `_send` writes plaintext JSON. After step 4, `_send` writes ciphertext. `key_exchange` and the registration ack must not go through a `_send` that already thinks the socket is secure.

Log `Alice registered` as today. Do not log the PEM, the wrapped key, the AES key, or any nonce.

## crypto.py

RSA is 2048-bit. The public value exported to JSON is PEM, SubjectPublicKeyInfo. Wrapping is RSA-OAEP with SHA-256 and MGF1 SHA-256. The AES key is 32 random bytes. AES-GCM uses a new 12-byte random nonce on every message. The nonce is not fixed and is not a counter that resets.

Wire bytes for one encrypted payload, before the length prefix:

```text
nonce (12 bytes) || AES-GCM ciphertext || 16-byte GCM tag
```

`cryptography.hazmat` AESGCM already appends the tag. Prepend the nonce. Decrypt splits the first 12 bytes back off and raises `DecryptError` if the tag check fails or the body is shorter than 12 + 16 bytes. A failed decrypt does not return leftover plaintext.

Suggested functions, all in `crypto.py`:

| Function | Behavior |
| --- | --- |
| `generate_rsa()` | Returns `(private_key, pem_text)` |
| `load_public_key(pem_text)` | Raises `ValueError` on garbage |
| `wrap_aes_key(public_key)` | Returns `(aes_key, wrapped_base64)` |
| `unwrap_aes_key(private_key, wrapped_base64)` | Returns the 32-byte key |
| `encrypt(aes_key, plaintext)` | New nonce, returns the wire bytes above |
| `decrypt(aes_key, wire)` | Returns plaintext or raises `DecryptError` |

`protocol.py` gains `read_body(sock) -> bytes` and `write_body(sock, body)` so a frame can carry ciphertext. `read_message` and `send_message` keep their JSON behavior and call those helpers. No `cryptography` import in `protocol.py`.

`Session.send` JSON-encodes the object to UTF-8, encrypts, and `write_body`. `Session.receive` reads one body. If `aes_key` is set it decrypts, then `json.loads`. Otherwise it `json.loads` the body as today.

## Relay

The server thread, once `client.secure` is true, reads with `read_body` and `decrypt` using that connection's AES key. Decrypt failure logs `decrypt failed for Alice` and `_forget`s that socket. The body is not decoded as chat and is not forwarded.

On success, `json.loads` the plaintext and run the existing `direct`, `group`, or `file` branch. Those branches call `_send` on the target. `_send` encrypts with the target's AES key, not the sender's. The forwarded JSON is the same object. The ciphertext is not the same, because the key and the nonce are new.

An error returned to the sender is encrypted with the sender's key.

A client that has not finished the handshake is still on `read_message`. A secure client that sends plaintext JSON fails decrypt and is dropped.

## Command-line select loop

Register still happens with blocking reads, before `select`. After `Session.register` returns an ack, the select loop is the encrypted one.

Do not feed ciphertext to `MessageReader`. That class JSON-decodes the body. Add a frame buffer that yields raw bodies from whatever `recv` returned, the same rule as today: a short read is not a frame. On socket readiness, one `recv`, then decrypt each complete body and print the resulting object. A partial frame stays buffered and the loop returns to `select`. Do not block in `read_body` inside the select loop, or a partial ciphertext stalls the keyboard.

The GUI receiver thread may block in `Session.receive`. It has no stdin to multiplex.

A `DecryptError` in the client prints `message rejected` and closes the socket. It does not insert a chat line.

## Capture and tests

Automated checks, without Wireshark:

- `encrypt` then `decrypt` returns the same plaintext. Flip one ciphertext byte and `decrypt` raises `DecryptError`.
- Two sessions on a live server exchange `direct` text `unique-secret-phrase`. A tap between them, or the bytes passed to `write_body`, does not contain that phrase. Both UIs show it.
- Alice's session key and Bob's session key are different objects. Re-encrypting for Bob does not use Alice's key.
- A raw socket that flips one byte of a frame after the handshake is not rendered as text. The client prints `message rejected` or the server logs `decrypt failed` and drops that client.

The report describes a Wireshark or `pktmon` capture of the server port: the register and `key_exchange` are readable JSON, and the following direct message is not. Do not paste a private key, a PEM, or a live AES key into the report. Describe the wrap: the client sent an RSA public key, the server wrapped a fresh AES-256 key with RSA-OAEP, and each later frame uses AES-GCM with a new nonce.

## Done when

- Alice and Bob register through the CLI or the GUI. A direct message is visible as plaintext in both UIs and is not present as ASCII in the captured ciphertext.
- A tampered frame is rejected.
- `rg cryptography SRC` finds imports only under `crypto.py`.
- The server log still shows `Alice to Bob` and does not show keys.

Screenshot the two clients. The capture description belongs in the report, not in the source tree.
