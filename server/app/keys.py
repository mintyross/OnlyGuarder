"""
The two private keys of the server. The server's own key proves to paired devices that they are talking
to this server, and the Web Push key signs the alerts for the push services. Both are created when they
are first needed and then stay the same, because every paired device depends on them.

The package cryptography is loaded inside the functions, so the server starts and records without it.
"""

import sqlite3
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey

SERVER_KEY_SETTING = "server_private_key"
WEB_PUSH_KEY_SETTING = "web_push_private_key"


def server_key(db: sqlite3.Connection) -> "EllipticCurvePrivateKey":
    return load_or_create(db, SERVER_KEY_SETTING)


def web_push_key(db: sqlite3.Connection) -> "EllipticCurvePrivateKey":
    return load_or_create(db, WEB_PUSH_KEY_SETTING)


def load_or_create(db: sqlite3.Connection, setting: str) -> "EllipticCurvePrivateKey":
    """The caller commits. A stored key that cannot be read is an error and is never replaced."""
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    stored = read_setting(db, setting)
    if stored is None:
        # When two requests create the key at once, the first one stored wins and both use it
        db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (setting, new_private_key()))
        stored = read_setting(db, setting)
    return load_pem_private_key(stored.encode(), password=None)


def read_setting(db: sqlite3.Connection, setting: str) -> Optional[str]:
    row = db.execute("SELECT value FROM settings WHERE key = ?", (setting,)).fetchone()
    return row[0] if row else None


def new_private_key() -> str:
    """P-256, because Web Push requires it and browsers can check its signatures."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
