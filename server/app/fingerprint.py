"""
The login with a fingerprint in the Viewer app. The fingerprint itself never leaves the phone: it only unlocks a key in
Android's key store, and the phone signs a challenge of this server with it. The server knows the public half.

The phone gets a challenge, which works once and for a few minutes, and signs, both with ECDSA and SHA-256 as 64 bytes:

    "onlyguarder-fingerprint-v1\\nNAME\\nSERVER KEY\\nCHALLENGE"

    NAME        challenge from                     signature to
    add         POST /me/fingerprint/challenge     PUT /me/fingerprint       only at home, after the password and a code
    login       GET /login/fingerprint             POST /login/fingerprint   also from outside, for a paired phone

The key of the server keeps a signature for one home from working at another. A key belongs to one entry of the devices
that are signed in, and the database removes it together with that entry: when the device is removed, when the password is
changed on another device, and when the account is recovered. A new or removed second factor ends it too.

Such a login replaces the password and the code, but not the check before sensitive changes, which still asks for both.
tests/fingerprint_example.json is checked by the tests of the server and of the Viewer app.
"""

import secrets
import threading
import time

from app import pairing

CONTEXT = "onlyguarder-fingerprint-v1"
CHALLENGE_S = 3 * 60
MOST_CHALLENGES = 1000

SCHEMA = """
CREATE TABLE IF NOT EXISTS fingerprint_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trusted_device_id INTEGER NOT NULL REFERENCES trusted_devices(id) ON DELETE CASCADE,
    public_key TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
);
"""


def signed_text(name: str, server_key: str, challenge: str) -> bytes:
    return f"{CONTEXT}\n{name}\n{server_key}\n{challenge}".encode()


class Challenges:
    """Kept in memory only, so a restart ends them. The oldest ones go first when there are too many."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.open: dict[str, float] = {}

    def new(self) -> str:
        challenge, now = secrets.token_urlsafe(32), time.monotonic()
        with self.lock:
            kept = [each for each in self.open.items() if each[1] > now][-(MOST_CHALLENGES - 1):]
            self.open = {**dict(kept), challenge: now + CHALLENGE_S}
        return challenge

    def take(self, challenge: str) -> bool:
        """Whether this challenge is open. It works once, also when the signature is wrong."""
        with self.lock:
            ends = self.open.pop(challenge, None)
        return ends is not None and ends > time.monotonic()


def is_signed(name: str, server_key: str, key: str, challenge: str, signature: str) -> bool:
    try:
        # The same key can be written in more than one way, and only one of them is kept
        if pairing.to_text(pairing.from_text(key)) != key:
            return False
        pairing.check_signature(key, signature, signed_text(name, server_key, challenge))
    except ValueError:
        return False
    return True
