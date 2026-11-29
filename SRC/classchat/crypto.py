"""Per-connection session crypto. This is the only module that imports cryptography."""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE_LENGTH = 12
_TAG_LENGTH = 16


class DecryptError(Exception):
    """The frame was too short or the GCM tag did not match."""


def generate_rsa() -> tuple[rsa.RSAPrivateKey, str]:
    """Return a new 2048-bit key and the public key as SubjectPublicKeyInfo PEM."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_key, pem.decode("ascii")


def load_public_key(pem_text: str) -> rsa.RSAPublicKey:
    """Load a PEM public key. Garbage raises ``ValueError``."""
    if not isinstance(pem_text, str):
        raise ValueError("invalid public key")
    try:
        key = serialization.load_pem_public_key(pem_text.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid public key") from exc
    if not isinstance(key, rsa.RSAPublicKey):
        raise ValueError("invalid public key")
    return key


def wrap_aes_key(public_key: rsa.RSAPublicKey) -> tuple[bytes, str]:
    """Return a fresh 32-byte AES key and its RSA-OAEP wrapping, base64 encoded."""
    aes_key = os.urandom(32)
    wrapped = public_key.encrypt(aes_key, _oaep())
    return aes_key, base64.standard_b64encode(wrapped).decode("ascii")


def _oaep() -> padding.OAEP:
    return padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()),
        algorithm=hashes.SHA256(),
        label=None,
    )


def unwrap_aes_key(private_key: rsa.RSAPrivateKey, wrapped_base64: str) -> bytes:
    """Recover the 32-byte AES key. A bad wrapping raises ``ValueError``."""
    try:
        try:
            wrapped = base64.standard_b64decode(wrapped_base64, validate=True)
        except TypeError:
            wrapped = base64.standard_b64decode(wrapped_base64)
        aes_key = private_key.decrypt(wrapped, _oaep())
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid key exchange") from exc
    if len(aes_key) != 32:
        raise ValueError("invalid key exchange")
    return aes_key


def encrypt(aes_key: bytes, plaintext: bytes) -> bytes:
    """Nonce, ciphertext, and the GCM tag. The nonce is new for every call."""
    nonce = os.urandom(_NONCE_LENGTH)
    sealed = AESGCM(aes_key).encrypt(nonce, plaintext, None)
    return nonce + sealed


def decrypt(aes_key: bytes, wire: bytes) -> bytes:
    """Return the plaintext. A bad tag or a short body raises ``DecryptError``."""
    if len(wire) < _NONCE_LENGTH + _TAG_LENGTH:
        raise DecryptError("message rejected")
    nonce = wire[:_NONCE_LENGTH]
    sealed = wire[_NONCE_LENGTH:]
    try:
        return AESGCM(aes_key).decrypt(nonce, sealed, None)
    except Exception as exc:
        raise DecryptError("message rejected") from exc
