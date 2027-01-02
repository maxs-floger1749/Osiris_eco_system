"""Authenticated encryption for sync payloads, using only the standard library.

Shape: a SHAKE-256 keystream is XORed with the plaintext and the result is
authenticated with HMAC-SHA256 over ``version | nonce | aad | ciphertext``
(encrypt-then-MAC). This is deliberately a small, auditable construction, not a
claim of AES-GCM: it keeps sync documents from sitting in cleartext in SQLite
and on the wire, while TLS still protects transport. The version byte exists so
a future, stronger construction can be introduced without guessing at old rows.

Keys are derived per project with scrypt from one master secret, and the
project id plus document id are bound in as associated data, so a ciphertext
moved to another project or document fails to authenticate instead of being
silently decrypted in the wrong place.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import secrets
from functools import lru_cache

PREFIX = "enc1:"
VERSION = 1
NONCE_BYTES = 16
TAG_BYTES = 32
KEY_BYTES = 32
SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
_SALT_PREFIX = b"osiris-sync|"


class InvalidTag(ValueError):
    """The ciphertext was modified, truncated, or bound to other associated data."""


def is_encrypted(value: object) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    chunks: list[bytes] = []
    produced = 0
    counter = 0
    while produced < length:
        block = hashlib.shake_256(
            key + nonce + counter.to_bytes(8, "big")).digest(64)
        chunks.append(block)
        produced += len(block)
        counter += 1
    return b"".join(chunks)[:length]


def _tag(key: bytes, version: int, nonce: bytes, aad: bytes,
         ciphertext: bytes) -> bytes:
    material = bytes([version]) + nonce + len(aad).to_bytes(4, "big") + aad + ciphertext
    return hmac.new(key, material, hashlib.sha256).digest()


def encrypt(key: bytes, plaintext: bytes, *, aad: bytes = b"",
            nonce: bytes | None = None) -> str:
    """Encrypt and authenticate; returns a ``enc1:`` prefixed base64 string."""
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_BYTES:
        raise ValueError(f"key must be {KEY_BYTES} bytes")
    if not isinstance(plaintext, (bytes, bytearray)):
        raise TypeError("plaintext must be bytes")
    nonce = secrets.token_bytes(NONCE_BYTES) if nonce is None else bytes(nonce)
    if len(nonce) != NONCE_BYTES:
        raise ValueError(f"nonce must be {NONCE_BYTES} bytes")
    body = bytes(plaintext)
    ciphertext = bytes(a ^ b for a, b in zip(body, _keystream(key, nonce, len(body))))
    container = (bytes([VERSION]) + nonce + ciphertext
                 + _tag(key, VERSION, nonce, aad, ciphertext))
    return PREFIX + base64.b64encode(container).decode("ascii")


def decrypt(key: bytes, blob: str, *, aad: bytes = b"") -> bytes:
    """Verify and decrypt a container; raises ``InvalidTag`` on any mismatch."""
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_BYTES:
        raise ValueError(f"key must be {KEY_BYTES} bytes")
    if not is_encrypted(blob):
        raise InvalidTag("value is not an encrypted container")
    try:
        container = base64.b64decode(blob[len(PREFIX):], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidTag(f"container is not valid base64: {exc}") from exc
    if len(container) < 1 + NONCE_BYTES + TAG_BYTES:
        raise InvalidTag("container is truncated")
    version = container[0]
    if version != VERSION:
        raise InvalidTag(f"unsupported container version {version}")
    nonce = container[1:1 + NONCE_BYTES]
    ciphertext = container[1 + NONCE_BYTES:-TAG_BYTES]
    tag = container[-TAG_BYTES:]
    expected = _tag(key, version, nonce, aad, ciphertext)
    if not hmac.compare_digest(tag, expected):
        raise InvalidTag("container failed authentication")
    plain = bytes(a ^ b for a, b in zip(ciphertext,
                                        _keystream(key, nonce, len(ciphertext))))
    return plain


def document_aad(project_id: str, doc_id: str) -> bytes:
    return f"{_SALT_PREFIX.decode()}{project_id}|{doc_id}".encode("utf-8")


@lru_cache(maxsize=64)
def project_key(master_key: bytes, project_id: str) -> bytes:
    """Per-project key; scrypt is cached because a publish touches many documents."""
    return hashlib.scrypt(master_key, salt=_SALT_PREFIX + project_id.encode("utf-8"),
                          n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=KEY_BYTES)


def master_key_from_secret(secret: str | bytes) -> bytes:
    """Accept hex, base64, or a passphrase and return a 32-byte master key."""
    if isinstance(secret, str):
        text = secret.strip()
        if not text:
            raise ValueError("sync secret is empty")
        try:
            if len(text) == KEY_BYTES * 2 and all(c in "0123456789abcdefABCDEF" for c in text):
                return bytes.fromhex(text)
            padded = text + "=" * (-len(text) % 4)
            decoded = base64.b64decode(padded, validate=True)
            if len(decoded) == KEY_BYTES:
                return decoded
        except (binascii.Error, ValueError):
            pass
        raw = text.encode("utf-8")
    else:
        raw = bytes(secret)
    if len(raw) == KEY_BYTES:
        return raw
    return hashlib.scrypt(raw, salt=_SALT_PREFIX + b"master", n=SCRYPT_N,
                          r=SCRYPT_R, p=SCRYPT_P, dklen=KEY_BYTES)


def key_from_env(name: str = "OSIRIS_SYNC_KEY") -> bytes | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    return master_key_from_secret(value)


__all__ = [
    "InvalidTag",
    "PREFIX",
    "decrypt",
    "document_aad",
    "encrypt",
    "is_encrypted",
    "key_from_env",
    "master_key_from_secret",
    "project_key",
]
