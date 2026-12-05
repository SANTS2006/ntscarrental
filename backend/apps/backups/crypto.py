"""Streaming authenticated encryption for backup files (AES-256-GCM in 1 MiB chunks).

File layout: MAGIC | 16-byte salt | repeated [4-byte length | ciphertext+tag].
Each chunk's nonce is its sequence number and its associated data marks whether it is the last one, so
reordering, truncation, appended data and any bit flip are all detected. The key is derived per file from
BACKUP_ENCRYPTION_KEY with HKDF and the random salt.
"""
import hashlib
import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"RPBK1\n"
CHUNK = 1024 * 1024
MIN_SECRET = 32


class CryptoError(Exception):
    pass


def _key(secret: str, salt: bytes) -> bytes:
    if len(secret or "") < MIN_SECRET:
        raise CryptoError(f"BACKUP_ENCRYPTION_KEY must be at least {MIN_SECRET} characters.")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"rental-platform-backup").derive(secret.encode())


def fingerprint(secret: str) -> str:
    """Short identifier of which key was used (not the key)."""
    return hashlib.sha256(b"fingerprint:" + secret.encode()).hexdigest()[:12]


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def encrypt_file(source, target, secret: str) -> None:
    salt = os.urandom(16)
    aes = AESGCM(_key(secret, salt))
    with open(source, "rb") as src, open(target, "wb") as dst:
        dst.write(MAGIC + salt)
        index, block = 0, src.read(CHUNK)
        while True:
            following = src.read(CHUNK)
            last = not following
            sealed = aes.encrypt(index.to_bytes(12, "big"), block, b"last" if last else b"more")
            dst.write(struct.pack(">I", len(sealed)) + sealed)
            if last:
                return
            index, block = index + 1, following


def decrypt_file(source, target, secret: str) -> None:
    with open(source, "rb") as src, open(target, "wb") as dst:
        if src.read(len(MAGIC)) != MAGIC:
            raise CryptoError("This is not a backup file.")
        aes = AESGCM(_key(secret, src.read(16)))
        index, header = 0, src.read(4)
        while True:
            if len(header) != 4:
                raise CryptoError("The backup file is truncated.")
            length = struct.unpack(">I", header)[0]
            if not 16 <= length <= CHUNK + 16:
                raise CryptoError("The backup file is damaged.")
            sealed = src.read(length)
            header = src.read(4)
            last = not header
            try:
                dst.write(aes.decrypt(index.to_bytes(12, "big"), sealed, b"last" if last else b"more"))
            except InvalidTag:
                raise CryptoError("Integrity check failed: wrong key, or the file was changed or truncated.")
            if last:
                return
            index += 1
