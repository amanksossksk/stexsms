import pytest

from strex_bot.crypto import CredentialCipher, generate_key


def test_roundtrip() -> None:
    cipher = CredentialCipher(generate_key())
    secret = "Amanmomo@1"
    enc = cipher.encrypt(secret)
    assert enc != secret
    assert cipher.decrypt(enc) == secret


def test_decrypt_with_wrong_key_fails() -> None:
    a = CredentialCipher(generate_key())
    b = CredentialCipher(generate_key())
    enc = a.encrypt("hello")
    with pytest.raises(ValueError):
        b.decrypt(enc)
