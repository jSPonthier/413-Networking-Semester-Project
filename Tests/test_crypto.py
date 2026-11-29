"""Session crypto primitives. No sockets."""

from __future__ import annotations

import unittest

from harness import SRC  # noqa: E402

import sys

sys.path.insert(0, str(SRC))

from classchat.crypto import (  # noqa: E402
    DecryptError,
    decrypt,
    encrypt,
    generate_rsa,
    load_public_key,
    unwrap_aes_key,
    wrap_aes_key,
)


class CryptoTests(unittest.TestCase):
    def test_round_trip_and_a_flipped_byte(self) -> None:
        key = b"k" * 32
        sealed = encrypt(key, b"unique-secret-phrase")
        self.assertEqual(decrypt(key, sealed), b"unique-secret-phrase")
        damaged = bytearray(sealed)
        damaged[-1] ^= 0x01
        with self.assertRaises(DecryptError):
            decrypt(key, bytes(damaged))

    def test_short_body_is_rejected(self) -> None:
        with self.assertRaises(DecryptError):
            decrypt(b"k" * 32, b"too-short")

    def test_each_encryption_uses_a_new_nonce(self) -> None:
        key = b"k" * 32
        first = encrypt(key, b"same")
        second = encrypt(key, b"same")
        self.assertNotEqual(first, second)
        self.assertEqual(decrypt(key, first), decrypt(key, second))

    def test_rsa_wraps_a_32_byte_key(self) -> None:
        private, pem = generate_rsa()
        public = load_public_key(pem)
        aes_key, wrapped = wrap_aes_key(public)
        self.assertEqual(len(aes_key), 32)
        self.assertEqual(unwrap_aes_key(private, wrapped), aes_key)
        other, _other_wrapped = wrap_aes_key(public)
        self.assertNotEqual(aes_key, other)

    def test_garbage_pem_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            load_public_key("not a key")
        with self.assertRaises(ValueError):
            unwrap_aes_key(generate_rsa()[0], "%%%%")


if __name__ == "__main__":
    unittest.main()
