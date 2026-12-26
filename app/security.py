"""Password hashing and session tokens, using only the standard library."""

import hashlib
import hmac
import secrets

# One of the scrypt settings recommended by the OWASP password storage cheat sheet.
_SCRYPT = {"n": 2**14, "r": 8, "p": 5}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt, digest = (bytes.fromhex(part) for part in stored.split("$"))
    candidate = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return hmac.compare_digest(candidate, digest)


# Checked when an email is unknown, so login takes the same time either way.
DUMMY_HASH = hash_password(secrets.token_hex())


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    # Tokens are long and random, so a fast hash is enough.
    return hashlib.sha256(token.encode()).hexdigest()
