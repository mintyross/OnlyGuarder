"""
Pairing of phones and computers. A device is paired once, at home, and later proves with its own key which
device it is. The introducer passes the messages on, but it can neither read nor change them.

The link has the form https://INTRODUCER/#SECRET FINGERPRINT, without the space. Both parts are 16 bytes in
base64url without padding, so 22 characters each. The fingerprint is the beginning of the SHA-256 of the
server's public key. Both sides calculate from the secret, with HKDF-SHA256, the salt "onlyguarder-pairing-v1"
and the info "NAME\\nINTRODUCER":

    NAME        bytes
    number      16      names the pairing, and is the only part that the introducer may know
    to server   32      encrypts what the device says
    to device   32      encrypts what the server says

A message is JSON, {"body": TEXT, "signature": SIGNATURE}. The body is JSON too, and the sender signs
"onlyguarder-pairing-v1\\nNAME\\nNUMBER\\nDEVICE KEY\\nBODY". The whole is encrypted with AES-256-GCM, with NAME as
additional data, and sent as base64url of the 12 bytes nonce and the encrypted text.

    NAME        from      body
    request     device    {"key", "kind": "phone" or "computer", "name"}
    waiting     server    {"key"}                the device compares this key with the fingerprint
    result      server    {"id", "home", "alerts"}      or {"refused": true}. alerts: whether home sends them to this device

The Viewer app and the page for computers follow the same rules. tests/pairing_example.json is checked by the
tests of all three.
"""

import base64
import hashlib
import ipaddress
import json
import logging
import secrets
import sqlite3
import threading
import time
from contextlib import AbstractContextManager
from typing import Callable, NamedTuple, Optional

from app import keys

log = logging.getLogger("onlyguarder")

CONTEXT = "onlyguarder-pairing-v1"
PART_BYTES = 16
NONCE_BYTES = 12
PAIRING_S = 10 * 60
# The introducer accepts no longer list
MAX_DEVICES = 200
NAME_MAX = 60
KINDS = ("phone", "computer")
# Tailscale gives these addresses to its devices, wherever they are
TAILSCALE = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS paired_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    -- The random number by which the introducer knows the device
    device_id TEXT NOT NULL UNIQUE,
    public_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    paired_at REAL NOT NULL,
    last_seen_at REAL,
    -- For alerts, see alerts.py. push_failed_at is when Google refused the address
    push_address TEXT,
    push_public_key TEXT,
    push_secret TEXT,
    push_failed_at REAL,
    -- What the device called itself, which stays the same when a person renames it
    own_name TEXT,
    push_confirmed_at REAL,
    push_tested_at REAL,
    push_warned_at REAL,
    -- The time in milliseconds that the phone signed when it turned alerts on or off
    push_reported_at INTEGER,
    -- For the offline alarm, see offline_alarm.py: whether the app understands it, and its own daily test
    alarm_app INTEGER,
    alarm_tested_at REAL,
    alarm_confirmed_at REAL,
    alarm_warned_at REAL,
    -- For the setup guide, see guide.py: when home sent the two visible tests by itself, which it does once for each
    -- phone, or 0 for a phone from before that. And when the phone last confirmed a visible test alert
    guide_alert_at REAL,
    guide_alarm_at REAL,
    try_confirmed_at REAL
);
"""


def read_address(text: str) -> "ipaddress.IPv4Address | ipaddress.IPv6Address | None":
    try:
        address = ipaddress.ip_address(text.strip("[]").split("%")[0])
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def is_at_home(client: str) -> bool:
    """Whether a request comes from the home network. An address that cannot be read is not at home."""
    address = read_address(client)
    return address is not None and address.is_private and not any(address in network for network in TAILSCALE)


def works_for_others(host: str) -> bool:
    """Whether other devices at home can open the server under this name or address."""
    address = read_address(host)
    if address is None:
        return bool(host) and host != "localhost" and not host.endswith((".localhost", ".ts.net"))
    return not address.is_loopback and is_at_home(host)


def to_text(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def from_text(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def fingerprint(public_key: str) -> str:
    return to_text(hashlib.sha256(from_text(public_key)).digest()[:PART_BYTES])


def signed_text(name: str, number: str, device_key: str, body: str) -> bytes:
    return f"{CONTEXT}\n{name}\n{number}\n{device_key}\n{body}".encode()


class Secrets(NamedTuple):
    number: str
    to_server: bytes
    to_device: bytes


def derive(secret: str, host: str) -> Secrets:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def part(name: str, length: int) -> bytes:
        info = f"{name}\n{host}".encode()
        return HKDF(hashes.SHA256(), length, salt=CONTEXT.encode(), info=info).derive(from_text(secret))

    return Secrets(to_text(part("number", 16)), part("to server", 32), part("to device", 32))


def seal(key: bytes, name: str, message: dict) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(NONCE_BYTES)
    return to_text(nonce + AESGCM(key).encrypt(nonce, json.dumps(message).encode(), name.encode()))


def unseal(key: bytes, name: str, sealed: str) -> dict:
    """Raises ValueError for everything that is not a message sealed with this key and name."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    data = from_text(sealed)
    try:
        message = json.loads(AESGCM(key).decrypt(data[:NONCE_BYTES], data[NONCE_BYTES:], name.encode()))
    except InvalidTag:
        raise ValueError("not sealed with this key") from None
    if not isinstance(message, dict) or not all(isinstance(message.get(part), str) for part in ("body", "signature")):
        raise ValueError("not a message")
    return message


def check_signature(public_key: str, signature: str, text: bytes) -> None:
    """Raises ValueError when the key is not a P-256 key or did not sign this text."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    point, short = from_text(public_key), from_text(signature)
    if len(point) != 65 or len(short) != 64:
        raise ValueError("wrong length")
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    long = encode_dss_signature(int.from_bytes(short[:32], "big"), int.from_bytes(short[32:], "big"))
    try:
        key.verify(long, text, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise ValueError("wrong signature") from None


def clean_name(name: object) -> str:
    """A name for the list. It comes from the device, so it may hold anything."""
    text = " ".join("".join(c if c.isprintable() else " " for c in name).split()) if isinstance(name, str) else ""
    return text[:NAME_MAX].strip()


class Device(NamedTuple):
    key: str
    kind: str
    name: str


def read_request(shared: Secrets, sealed: str) -> Device:
    """What the new device says about itself. Raises ValueError when anything in it is wrong."""
    message = unseal(shared.to_server, "request", sealed)
    body = json.loads(message["body"])
    if not isinstance(body, dict) or not isinstance(body.get("key"), str) or body.get("kind") not in KINDS:
        raise ValueError("not a request")
    # The same key can be written in more than one way, and only one of them is kept
    if to_text(from_text(body["key"])) != body["key"]:
        raise ValueError("unusual key")
    check_signature(body["key"], message["signature"], signed_text("request", shared.number, body["key"], message["body"]))
    name = clean_name(body.get("name")) or ("Phone" if body["kind"] == "phone" else "Computer")
    return Device(body["key"], body["kind"], name)


def describe_alerts(kind: str, is_admin: bool, has_address: bool, failed_at, warned_at, confirmed_at) -> Optional[dict]:
    """The state of the alerts of one paired device for the viewer. Computers get no alerts."""
    if kind != "phone":
        return None
    if not is_admin:
        state = "not admin"
    elif not has_address:
        state = "off" if failed_at is None else "stopped"
    else:
        state = "on" if warned_at is None else "silent"
    return {"state": state, "confirmed_at": confirmed_at}


class Refused(Exception):
    """Why a pairing cannot go on, in words for the person."""


class Pairing:
    """One code. It is kept in memory only, so a restart ends it."""

    def __init__(self, owner: tuple, user_id: int, host: str, home: str) -> None:
        self.id = secrets.token_urlsafe(16)
        # The account and the session that made the code. Nobody else can see it or add the device
        self.owner = owner
        # The account that gets the device
        self.user_id = user_id
        self.home = home
        self.host = host
        self.secret = to_text(secrets.token_bytes(PART_BYTES))
        self.shared = derive(self.secret, host)
        self.ends = time.time() + PAIRING_S
        # waiting, joined, asked, added, refused, left, failed, lost or ended
        self.state = "waiting"
        self.device: Optional[Device] = None

    def is_open(self) -> bool:
        return self.state in ("waiting", "joined", "asked")

    def message(self, key, name: str, body: dict) -> dict:
        text = json.dumps(body)
        signature = keys.short_signature(key, signed_text(name, self.shared.number, self.device.key, text))
        sealed = seal(self.shared.to_device, name, {"body": text, "signature": to_text(signature)})
        return {"type": "pairing", "data": sealed}


class PairedDevices:
    """
    The list of paired devices and the one pairing that can be open. open_db opens the database and commits
    at its end. send gives a message to the introducer and returns whether there was a connection. on_change is called
    after every change of the list.
    """

    def __init__(
        self,
        open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"],
        send: Callable[[dict], bool],
        on_change: Callable[[], object] = lambda: None,
    ) -> None:
        self.open_db = open_db
        self.send = send
        self.on_change = on_change
        self.lock = threading.RLock()
        # Keeps two changes at once from sending their lists in the wrong order
        self.list_lock = threading.Lock()
        self.pairing: Optional[Pairing] = None

    # What the connection to the introducer reports

    def connected(self) -> None:
        with self.lock:
            # The introducer ends an open pairing together with the old connection
            if self.pairing is not None and self.pairing.is_open():
                self.pairing.state = "ended"
        self.send_list()

    def lost(self) -> None:
        """The introducer ends an open pairing when the connection ends, so the code no longer works."""
        with self.lock:
            if self.pairing is not None and self.pairing.is_open():
                self.pairing.state = "lost"

    def received(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "device_seen":
            self.note_seen({message.get("id"): message.get("at")})
        elif kind == "devices":
            if "error" in message:
                log.warning("The introducer did not accept the list of paired devices")
            elif isinstance(message.get("seen"), dict):
                self.note_seen(message["seen"])
        elif kind in ("pairing_joined", "pairing_left", "pairing"):
            with self.lock:
                self.pairing_message(kind, message.get("data"))

    def pairing_message(self, kind: str, data: object) -> None:
        pairing = self.current()
        if pairing is None:
            return
        if kind == "pairing_left":
            pairing.state = "left"
        elif kind == "pairing_joined" and pairing.state == "waiting":
            pairing.state = "joined"
        elif kind == "pairing" and pairing.state == "joined":
            try:
                pairing.device = read_request(pairing.shared, data if isinstance(data, str) else "")
                with self.open_db() as db:
                    key = keys.server_key(db)
                answer = pairing.message(key, "waiting", {"key": keys.public_key_text(key)})
            except (ValueError, RecursionError):
                self.end("failed")
                return
            pairing.state = "asked"
            self.send(answer)
        else:
            # The introducer lets only one device in, and that device asks only once
            self.end("failed")

    def note_seen(self, times: dict) -> None:
        good = [(at / 1000, id) for id, at in times.items() if isinstance(id, str) and type(at) is int and 0 < at < 10**14]
        with self.open_db() as db:
            db.executemany(
                "UPDATE paired_devices SET last_seen_at = MAX(COALESCE(last_seen_at, 0), ?) WHERE device_id = ?", good
            )

    # The pairing

    def current(self) -> Optional[Pairing]:
        """The open pairing. One whose time is over ends here."""
        pairing = self.pairing
        if pairing is None or not pairing.is_open():
            return None
        if time.time() >= pairing.ends:
            self.end("ended")
            return None
        return pairing

    def end(self, state: str) -> None:
        self.pairing.state = state
        self.send({"type": "close_pairing"})

    def begin(self, owner: tuple, user_id: int, host: str, home: str) -> dict:
        with self.open_db() as db:
            if db.execute("SELECT COUNT(*) FROM paired_devices").fetchone()[0] >= MAX_DEVICES:
                raise Refused("There are too many paired devices. Remove one first.")
            key = keys.public_key_text(keys.server_key(db))
        with self.lock:
            if self.current() is not None:
                self.pairing.state = "ended"
            pairing = Pairing(owner, user_id, host, home)
            # Opening a new one also ends the old one at the introducer
            if not self.send({"type": "open_pairing", "number": pairing.shared.number, "seconds": PAIRING_S}):
                raise Refused("There is no outside connection at the moment. Try again in a minute.")
            self.pairing = pairing
        return {
            "id": pairing.id,
            "link": f"https://{host}/#{pairing.secret}{fingerprint(key)}",
            "ends_at": pairing.ends,
        }

    def find(self, owner: tuple, pairing_id: str) -> Optional[Pairing]:
        self.current()
        pairing = self.pairing
        return pairing if pairing is not None and pairing.id == pairing_id and pairing.owner == owner else None

    def describe(self, owner: tuple, pairing_id: str) -> Optional[dict]:
        with self.lock:
            pairing = self.find(owner, pairing_id)
            if pairing is None:
                return None
            device = {"kind": pairing.device.kind, "name": pairing.device.name} if pairing.device else None
            return {"state": pairing.state, "ends_at": pairing.ends, "device": device}

    def add(self, owner: tuple, pairing_id: str) -> dict:
        with self.lock:
            pairing = self.find(owner, pairing_id)
            if pairing is None or pairing.state != "asked":
                raise Refused("This device is not waiting any more. Make a new code.")
            device, device_id = pairing.device, to_text(secrets.token_bytes(PART_BYTES))
            with self.open_db() as db:
                key = keys.server_key(db)
                # The account can change in the ten minutes of a code
                account = db.execute("SELECT username, totp_confirmed_at, is_admin FROM users WHERE id = ?", (pairing.user_id,)).fetchone()
                if account is None or account[1] is None:
                    self.end("failed")
                    raise Refused("This account was deleted or has no second factor any more, so the device was not added.")
                older = db.execute(
                    "SELECT id, name, paired_at FROM paired_devices "
                    "WHERE user_id = ? AND kind = ? AND COALESCE(own_name, name) = ? ORDER BY paired_at DESC",
                    (pairing.user_id, device.kind, device.name),
                ).fetchall()
                try:
                    row_id = db.execute(
                        "INSERT INTO paired_devices (user_id, device_id, public_key, kind, name, own_name, paired_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (pairing.user_id, device_id, device.key, device.kind, device.name, device.name, time.time()),
                    ).lastrowid
                except sqlite3.IntegrityError:
                    self.end("failed")
                    raise Refused("This device is already paired.") from None
            # The introducer must know the device before the device learns its number and connects with it
            result = {
                "id": device_id, "home": [pairing.home] if pairing.home else [], "alerts": bool(account[2]) and device.kind == "phone",
            }
            told = self.send_list() and self.send(pairing.message(key, "result", result))
            if not told:
                with self.open_db() as db:
                    db.execute("DELETE FROM paired_devices WHERE id = ?", (row_id,))
                pairing.state = "ended"
                raise Refused("The outside connection was lost, so the device was not added. Make a new code.")
            self.end("added")
            return {
                "id": row_id, "name": device.name, "kind": device.kind, "username": account[0],
                # Probably the same device from an earlier pairing. Only a person can know
                "older": [dict(zip(("id", "name", "paired_at"), row)) for row in older],
            }

    def stop(self, owner: tuple, pairing_id: str) -> None:
        """Refuses the device that asks, or ends a code that nobody has used."""
        with self.lock:
            pairing = self.find(owner, pairing_id)
            if pairing is None or not pairing.is_open():
                return
            if pairing.device is not None:
                with self.open_db() as db:
                    key = keys.server_key(db)
                self.send(pairing.message(key, "result", {"refused": True}))
            self.end("refused" if pairing.device else "ended")

    # The list

    def send_list(self) -> bool:
        """The whole list each time, so a removal that the introducer missed needs no memory of its own."""
        self.on_change()
        with self.list_lock:
            with self.open_db() as db:
                rows = db.execute("SELECT device_id, public_key FROM paired_devices ORDER BY id").fetchall()
            return self.send({"type": "devices", "devices": [{"id": row[0], "key": row[1]} for row in rows]})

    def of_user(self, user_id: int) -> list[dict]:
        with self.open_db() as db:
            rows = db.execute(
                "SELECT p.id, p.kind, p.name, p.paired_at, p.last_seen_at, u.is_admin, p.push_address IS NOT NULL, "
                "p.push_failed_at, p.push_warned_at, p.push_confirmed_at "
                "FROM paired_devices p JOIN users u ON u.id = p.user_id WHERE p.user_id = ? ORDER BY p.paired_at DESC",
                (user_id,),
            ).fetchall()
        return [
            {**dict(zip(("id", "kind", "name", "paired_at", "last_seen_at"), row)), "alerts": describe_alerts(row[1], *row[5:])}
            for row in rows
        ]

    def rename(self, user_id: int, row_id: int, name: str) -> bool:
        with self.open_db() as db:
            changed = db.execute("UPDATE paired_devices SET name = ? WHERE id = ? AND user_id = ?", (name, row_id, user_id))
            return changed.rowcount > 0

    def remove(self, user_id: int, row_id: int) -> bool:
        with self.open_db() as db:
            removed = db.execute("DELETE FROM paired_devices WHERE id = ? AND user_id = ?", (row_id, user_id)).rowcount > 0
        if removed:
            self.send_list()
        return removed
