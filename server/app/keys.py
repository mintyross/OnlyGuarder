"""
The two private keys of the server. The server's own key proves to paired devices that they are talking
to this server, and the Web Push key signs the alerts for the push services. Both are created when they
are first needed and then stay the same, because every paired device depends on them.

The package cryptography is loaded inside the functions, so the server starts and records without it.
"""

import base64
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


def public_key_text(key: "EllipticCurvePrivateKey") -> str:
    """The public half as the introducer expects it: the uncompressed point in base64url without padding."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    point = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(point).rstrip(b"=").decode()


def app_proof_text(challenge: str, viewer_sha256: str) -> str:
    """
    What the server signs for the Viewer app. The app chose the challenge, so an old answer is worthless,
    and the hash of the viewer page lets the app refuse a page that was changed on the way.
    """
    return f"onlyguarder-viewer-app-v1\n{challenge}\n{viewer_sha256}"


def short_signature(key: "EllipticCurvePrivateKey", message: bytes) -> bytes:
    """ECDSA with SHA-256 as r and s, 64 bytes, because browsers and Cloudflare cannot read the longer DER form."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    r, s = decode_dss_signature(key.sign(message, ec.ECDSA(hashes.SHA256())))
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")
