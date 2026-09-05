"""Backup code generation and verification.

A backup code is a recovery secret for the favourites link. It lets someone
attach a browser session to their saved carparks when they cannot open
Telegram. Nothing else is unlocked by it.

Format on screen:  ABCDE-FGHJK-MNPQRS
Normalised:        16 characters, no separators

The first five characters are the selector. It is stored in clear text so a
single indexed lookup finds the row. The remaining eleven characters are the
secret, stored only as a PBKDF2 hash. The website re-implements the same
scheme in main-site/api/_codes.js, so keep the two in step.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

# No I, L, O, 0 or 1, so the codes survive being read off a screen.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
SELECTOR_LENGTH = 5
SECRET_LENGTH = 11
CODE_LENGTH = SELECTOR_LENGTH + SECRET_LENGTH
ITERATIONS = 120_000
CODES_PER_BATCH = 10


def _random_chars(count: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(count))


def normalise(code: str) -> str | None:
    """Strip formatting and return the 16 character code, or None if invalid."""
    cleaned = "".join(ch for ch in (code or "").upper() if ch in ALPHABET)
    return cleaned if len(cleaned) == CODE_LENGTH else None


def pretty(code: str) -> str:
    """Render a normalised code as ABCDE-FGHJK-MNPQRS."""
    return f"{code[:5]}-{code[5:10]}-{code[10:]}"


def split(code: str) -> tuple[str, str]:
    return code[:SELECTOR_LENGTH], code[SELECTOR_LENGTH:]


def hash_secret(secret: str, salt: bytes | None = None,
                iterations: int = ITERATIONS) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, iterations)
    return "$".join([
        "pbkdf2_sha256",
        str(iterations),
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    ])


def verify_secret(secret: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_b64, digest_b64 = stored.split("$")
    except (AttributeError, ValueError):
        return False
    if scheme != "pbkdf2_sha256":
        return False
    try:
        candidate = hashlib.pbkdf2_hmac(
            "sha256", secret.encode(), base64.b64decode(salt_b64), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, base64.b64decode(digest_b64))


def generate_batch(count: int = CODES_PER_BATCH) -> list[dict[str, str]]:
    """Return a batch of codes as plaintext plus the row to store."""
    batch: list[dict[str, str]] = []
    selectors: set[str] = set()
    while len(batch) < count:
        selector = _random_chars(SELECTOR_LENGTH)
        if selector in selectors:
            continue
        selectors.add(selector)
        secret = _random_chars(SECRET_LENGTH)
        batch.append({
            "plaintext": pretty(selector + secret),
            "selector": selector,
            "verifier_hash": hash_secret(secret),
        })
    return batch
