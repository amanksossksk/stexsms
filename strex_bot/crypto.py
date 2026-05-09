"""Symmetric encryption helpers for storing Strex credentials at rest."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class CredentialCipher:
    """Wraps a Fernet key for encrypt/decrypt of small strings (passwords, tokens)."""

    def __init__(self, fernet_key: str) -> None:
        self._fernet = Fernet(fernet_key.encode() if isinstance(fernet_key, str) else fernet_key)

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Invalid or tampered ciphertext") from exc


def generate_key() -> str:
    """Generate a fresh Fernet key. Use this once and put it in .env as FERNET_KEY."""
    return Fernet.generate_key().decode("ascii")
