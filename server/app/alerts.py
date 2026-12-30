"""
Alerts for the Viewer app. Each one goes to all phones of admins through Google, encrypted for every phone. When
no phone says within 30 seconds that it has shown the alert, it goes out through Telegram.
Every morning each phone gets a test that shows nothing, so a phone that no longer gets alerts is noticed.

An alert is JSON, {"body": TEXT, "signature": SIGNATURE}, encrypted as RFC 8291 describes. The body is JSON too:

    id        a random text, which the phone sends back
    kind      "alert", "try" for a test that a person asked for, "test", which shows nothing, or "silent" for the
              offline alarm, which offline_alarm.py describes
    title, text, sent_at in milliseconds, and confirm, which says whether the phone should answer

The phone and the server also send each other messages through the introducer, {"name", "body", "signature"}:

    NAME      from      body
    ask       phone     {"time", "alarm"}                     what this phone needs to turn alerts on. alarm is true
                                                              when the app understands the offline alarm
    info      server    {"key", "wanted", "on"}               the key for Google, and whether this account gets alerts
    on        phone     {"time", "address", "key", "secret"}  the phone's address at Google and its own new key
    saved     server    {} or {"refused", "newer_than"}
    tested    server    {"result": "accepted", "gone" or "failed"}      what Google said to the first test
    off       phone     {"time"}
    shown     phone     {"time", "ids"}

Everything is signed over "onlyguarder-alerts-v1\\nNAME\\nDEVICE ID\\nBODY", an alert with the name "alert". So the
introducer and Google can neither write alerts nor put another key or address in the place of the phone's.
tests/alert_example.json is checked by the tests of the server and of the Viewer app.
"""

import base64
import datetime
import json
import logging
import queue
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from contextlib import AbstractContextManager
from typing import Callable, NamedTuple, Optional

from app import keys, pairing

log = logging.getLogger("onlyguarder")

CONTEXT = "onlyguarder-alerts-v1"
PUSH_SERVICE = "https://fcm.googleapis.com"
# Nothing else is accepted, so a manipulated phone cannot make this server contact another address
ADDRESS = re.compile(r"https://fcm\.googleapis\.com/(?:fcm/send|wp)/[A-Za-z0-9_:%.-]{20,1000}")
# The push service may ask who sends. The page of the project is public, unlike the address of a person
CONTACT = "https://github.com/mintyross/OnlyGuarder"

CONFIRM_WAIT_S = 30
PUSH_TIMEOUT_S = 10
RETRY_AFTER_S = 3
ALERT_KEPT_S = 3600
SECURITY_ALERT_KEPT_S = 24 * 3600
# The local hours of the daily test and of the warning when it was not confirmed
TEST_HOUR, WARN_HOUR = 9, 18
TEST_KEPT_S = (WARN_HOUR - TEST_HOUR) * 3600
# A test that was sent late gets at least this long
TEST_WAIT_S = 4 * 3600
CHECK_EVERY_S = 60
TRY_PAUSE_S = 10
# Confirmations count only once, and only from the phone that the message was sent to
IDS_KEPT = 5000
TITLE_MAX, TEXT_MAX = 120, 500
# How long the push service accepts a finished request. The standard allows no more than a day
REQUEST_LASTS_S = 12 * 3600
NOT_CONFIRMED = "No phone has confirmed this alert."

# The tests switch this off, and then everything happens at once and in order
THREADED = True

PHONES = """
SELECT p.id, p.device_id, p.name, u.username, p.push_address, p.push_public_key, p.push_secret,
       COALESCE(p.push_tested_at, 0), COALESCE(p.push_confirmed_at, 0), p.push_warned_at
FROM paired_devices p JOIN users u ON u.id = p.user_id
WHERE u.is_admin = 1 AND p.kind = 'phone' AND p.push_address IS NOT NULL
"""


class Phone(NamedTuple):
    id: int
    device_id: str
    name: str
    username: str
    address: str
    key: str
    secret: str
    tested_at: float
    confirmed_at: float
    warned_at: Optional[float]


class Alert(NamedTuple):
    id: str
    title: str
    message: str
    kept_s: int


class Request(NamedTuple):
    """A finished message for the push service, which can also be sent later by somebody who cannot read it."""

    address: str
    authorization: str
    ttl: int
    urgency: str
    body: bytes


class Refused(Exception):
    """Why a test alert cannot be sent, in words for the person."""


# What the two sides sign and encrypt


def signed_text(name: str, device_id: str, body: str) -> bytes:
    return f"{CONTEXT}\n{name}\n{device_id}\n{body}".encode()


def sign(key, name: str, device_id: str, body: dict) -> dict:
    text = json.dumps(body, ensure_ascii=False)
    return {"body": text, "signature": pairing.to_text(keys.short_signature(key, signed_text(name, device_id, text)))}


def read_signed(public_key: str, device_id: str, data: object) -> tuple[str, dict]:
    """The name and the body of a message from a phone. Raises ValueError when anything in it is wrong."""
    message = json.loads(data) if isinstance(data, str) else None
    if not isinstance(message, dict) or not all(isinstance(message.get(part), str) for part in ("name", "body", "signature")):
        raise ValueError("not a message")
    pairing.check_signature(public_key, message["signature"], signed_text(message["name"], device_id, message["body"]))
    body = json.loads(message["body"])
    if not isinstance(body, dict) or type(body.get("time")) is not int or not 0 < body["time"] < 2**53:
        raise ValueError("not a body")
    return message["name"], body


def encrypt(text: bytes, public_key: str, secret: str, salt: Optional[bytes] = None, sender=None) -> bytes:
    """Web Push encryption (RFC 8291) as one record of aes128gcm (RFC 8188). The tests set the salt and the sender."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def derive(start: bytes, material: bytes, info: bytes, length: int) -> bytes:
        return HKDF(hashes.SHA256(), length, salt=start, info=info).derive(material)

    salt = salt or secrets.token_bytes(16)
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    receiver = pairing.from_text(public_key)
    point = pairing.from_text(keys.public_key_text(sender))
    shared = sender.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), receiver))
    material = derive(pairing.from_text(secret), shared, b"WebPush: info\0" + receiver + point, 32)
    key = derive(salt, material, b"Content-Encoding: aes128gcm\0", 16)
    nonce = derive(salt, material, b"Content-Encoding: nonce\0", 12)
    header = salt + (4096).to_bytes(4, "big") + bytes([len(point)]) + point
    return header + AESGCM(key).encrypt(nonce, text + b"\x02", None)


def authorization(key, now: float, lasts_s: int = REQUEST_LASTS_S) -> str:
    """Tells the push service which server sends (RFC 8292)."""

    def part(value: dict) -> str:
        return pairing.to_text(json.dumps(value, separators=(",", ":")).encode())

    claims = {"aud": PUSH_SERVICE, "exp": int(now) + lasts_s, "sub": CONTACT}
    unsigned = f"{part({'typ': 'JWT', 'alg': 'ES256'})}.{part(claims)}"
    return f"vapid t={unsigned}.{pairing.to_text(keys.short_signature(key, unsigned.encode()))}, k={keys.public_key_text(key)}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def post(address: str, headers: dict, body: bytes) -> int:
    """Sends to the push service and returns the status of its answer."""
    request = urllib.request.Request(address, data=body, headers=headers, method="POST")
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=PUSH_TIMEOUT_S) as answer:
            return answer.status
    except urllib.error.HTTPError as error:
        with error:
            return error.code


def at_hour(now: float, hour: int) -> float:
    """This local hour on the day of [now], also on the days when the clock changes."""
    return datetime.datetime.fromtimestamp(now).replace(hour=hour, minute=0, second=0, microsecond=0).timestamp()


def next_step(tested_at: float, is_open: bool, was_warned: bool, outage_at: float, now: float) -> Optional[str]:
    """
    What the daily test of one phone needs now: "warn", "test" or nothing. is_open says that the last test was not
    confirmed. An outage after it means that it could not be confirmed, so the phone is not blamed.
    """
    begins, ends = at_hour(now, TEST_HOUR), at_hour(now, WARN_HOUR)
    was_cut_off = outage_at > tested_at
    due = max(at_hour(tested_at, WARN_HOUR), tested_at + TEST_WAIT_S)
    if is_open and not was_cut_off and not was_warned and now >= max(due, begins):
        return "warn"
    return "test" if begins <= now < ends and (tested_at < begins or (is_open and was_cut_off)) else None


def shorten(text: str, longest: int) -> str:
    return text if len(text) <= longest else text[: longest - 1] + "…"


class Alerts:
    """
    open_db opens the database and commits at its end. tell gives a message to the introducer, and can_confirm says
    whether phones can answer through it at the moment. backup sends in the older way, and warn tells the admins.
    right_time gives the time in seconds, also when the clock of this server is wrong.
    """

    def __init__(
        self,
        open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"],
        tell: Callable[[dict], bool],
        can_confirm: Callable[[], bool],
        backup: Callable[[str, str], object],
        warn: Callable[[str, str], object],
        right_time: Callable[[], float] = lambda: time.time(),
    ) -> None:
        self.open_db = open_db
        self.tell = tell
        self.can_confirm = can_confirm
        self.backup = backup
        self.warn = warn
        self.right_time = right_time
        # Set by offline_alarm.py: called every minute, when phones have changed, and with the phone and the id when
        # a phone has confirmed something
        self.each_minute: Callable[[float], object] = lambda now: None
        self.phones_changed: Callable[[], object] = lambda: None
        self.on_shown: Callable[[int, str], object] = lambda row_id, id: None
        # Set by guide.py: tests every phone that was paired a moment ago
        self.test_new_phones: Callable[[], object] = lambda: None
        self.jobs: "queue.Queue[Callable[[], object]]" = queue.Queue()
        # The alerts that nobody has confirmed yet, each with the time for the backup and whether phones were asked
        self.waiting: dict[str, list] = {}
        self.changed = threading.Condition()
        # With each id, whether it was a visible test from push
        self.sent_ids: "OrderedDict[tuple[int, str], bool]" = OrderedDict()
        self.last_try: dict[int, float] = {}
        # The last time without a way back for confirmations. A restart is one too
        self.outage_at = time.time()

    def start(self) -> None:
        if THREADED:
            for name, run in (("alerts-sender", self.run_jobs), ("alerts-backup", self.run_backup)):
                threading.Thread(target=run, name=name, daemon=True).start()

    # Used by the rest of the server

    def submit(self, title: str, message: str, is_security: bool = False) -> None:
        """Returns at once. The 30 seconds begin here, so alerts that queue up before Google are not late as a backup."""
        alert = Alert(secrets.token_urlsafe(9), title, message, SECURITY_ALERT_KEPT_S if is_security else ALERT_KEPT_S)
        with self.changed:
            self.waiting[alert.id] = [time.monotonic() + CONFIRM_WAIT_S, False, alert]
            self.changed.notify()
        self.do(lambda: self.send(alert))

    def try_out(self, user_id: int, row_id: int) -> bool:
        """A visible test for one phone of this account. Returns False when there is no such phone."""
        with self.open_db() as db:
            row = db.execute(
                "SELECT p.kind, u.is_admin FROM paired_devices p JOIN users u ON u.id = p.user_id WHERE p.id = ? AND p.user_id = ?",
                (row_id, user_id),
            ).fetchone()
            phones = self.phones(db, row_id)
        if row is None or row[0] != "phone":
            return False
        if not row[1]:
            raise Refused("Alerts go only to admins.")
        if not phones:
            raise Refused("Alerts are off on this phone. Turn them on in the app, under App settings.")
        now = time.monotonic()
        if now - self.last_try.get(row_id, -TRY_PAUSE_S) < TRY_PAUSE_S:
            raise Refused("A test alert was sent a moment ago. Wait ten seconds.")
        self.last_try[row_id] = now
        self.do(lambda: self.send_try(phones[0]))
        return True

    def send_try(self, phone: Phone) -> str:
        return self.push(phone, "try", "Test alert", "Alerts from your home reach this phone.", ALERT_KEPT_S)

    # The two threads

    def do(self, job: Callable[[], object]) -> None:
        if THREADED:
            self.jobs.put(job)
        else:
            job()
            self.send_due_backups(time.monotonic())

    def run_jobs(self) -> None:
        check_at = time.monotonic() + CHECK_EVERY_S
        while True:
            try:
                job = self.jobs.get(timeout=max(0.0, check_at - time.monotonic()))
            except queue.Empty:
                job = self.check
                check_at = time.monotonic() + CHECK_EVERY_S
            try:
                job()
            except Exception as error:
                log.warning("Could not do a job for the alerts (%s)", type(error).__name__)

    def check(self) -> None:
        now = time.time()
        try:
            self.check_phones(now)
        finally:
            try:
                self.each_minute(now)
            finally:
                self.test_new_phones()

    def run_backup(self) -> None:
        while True:
            with self.changed:
                ends = min((entry[0] for entry in self.waiting.values()), default=None)
                left = None if ends is None else ends - time.monotonic()
                if left is None or left > 0:
                    self.changed.wait(left)
                    continue
            self.send_due_backups(time.monotonic())

    def send_due_backups(self, now: float) -> None:
        with self.changed:
            due = [self.waiting.pop(id) for id, entry in list(self.waiting.items()) if entry[0] <= now]
        for _, was_asked, alert in due:
            try:
                self.backup(alert.title, f"{alert.message}\n{NOT_CONFIRMED}" if was_asked else alert.message)
            except Exception as error:
                log.warning("Could not send the backup of an alert (%s)", type(error).__name__)

    def use_backup_now(self, alert: Alert) -> None:
        with self.changed:
            if alert.id in self.waiting:
                self.waiting[alert.id][0] = 0.0
                self.changed.notify()

    # Sending

    def phones(self, db: sqlite3.Connection, row_id: Optional[int] = None) -> list[Phone]:
        if row_id is None:
            return [Phone(*row) for row in db.execute(PHONES + "ORDER BY p.id")]
        return [Phone(*row) for row in db.execute(PHONES + "AND p.id = ?", (row_id,))]

    def send(self, alert: Alert) -> None:
        """To all phones. The backup does not wait when nobody can confirm the alert."""
        accepted = can_confirm = False
        try:
            with self.open_db() as db:
                phones = self.phones(db)
            can_confirm = bool(phones) and self.can_confirm()
            if can_confirm:
                with self.changed:
                    if alert.id in self.waiting:
                        self.waiting[alert.id][1] = True
            else:
                self.use_backup_now(alert)
            again = []
            for phone in phones:
                result = self.push(phone, "alert", alert.title, alert.message, alert.kept_s, alert.id, can_confirm)
                accepted = accepted or result == "accepted"
                if result == "later":
                    again.append(phone)
            if again:
                time.sleep(RETRY_AFTER_S)
            for phone in again:
                result = self.push(phone, "alert", alert.title, alert.message, alert.kept_s, alert.id, can_confirm)
                accepted = accepted or result == "accepted"
        finally:
            if not accepted:
                self.use_backup_now(alert)

    def prepare(
        self, phone: Phone, kind: str, title: str, text: str, kept_s: int, id: str, confirm: bool, lasts_s: int = REQUEST_LASTS_S
    ) -> Request:
        with self.changed:
            self.sent_ids[(phone.id, id)] = False
            while len(self.sent_ids) > IDS_KEPT:
                self.sent_ids.popitem(last=False)
        with self.open_db() as db:
            server_key, push_key = keys.server_key(db), keys.web_push_key(db)
        body = {
            "id": id, "kind": kind, "title": shorten(title, TITLE_MAX), "text": shorten(text, TEXT_MAX),
            "sent_at": int(time.time() * 1000), "confirm": confirm,
        }
        message = json.dumps(sign(server_key, "alert", phone.device_id, body), ensure_ascii=False).encode()
        # Google lowers the priority of apps whose urgent messages show nothing
        urgency = "normal" if kind == "test" else "high"
        return Request(
            phone.address, authorization(push_key, self.right_time(), lasts_s), kept_s, urgency, encrypt(message, phone.key, phone.secret)
        )

    def push(
        self, phone: Phone, kind: str, title: str, text: str, kept_s: int, id: Optional[str] = None, confirm: bool = True
    ) -> str:
        """Returns accepted, gone when Google no longer knows the address, later for a passing problem, or failed."""
        id = id or secrets.token_urlsafe(9)
        try:
            request = self.prepare(phone, kind, title, text, kept_s, id, confirm)
            if kind == "try":
                with self.changed:
                    self.sent_ids[(phone.id, id)] = True
            headers = {
                "Authorization": request.authorization,
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": str(request.ttl),
                "Urgency": request.urgency,
            }
            status = post(request.address, headers, request.body)
        except OSError as error:
            log.warning("Google could not be reached for an alert (%s)", type(error).__name__)
            return "later"
        except Exception as error:
            log.warning("Could not prepare an alert (%s)", type(error).__name__)
            return "failed"
        if 200 <= status < 300:
            return "accepted"
        log.warning("Google refused an alert with the answer %s", status)
        if status in (404, 410):
            self.address_is_gone(phone)
            return "gone"
        return "later" if status == 429 or status >= 500 else "failed"

    def address_is_gone(self, phone: Phone) -> None:
        with self.open_db() as db:
            forgotten = db.execute(
                "UPDATE paired_devices SET push_address = NULL, push_public_key = NULL, push_secret = NULL, push_failed_at = ? "
                "WHERE id = ? AND push_address = ?",
                (time.time(), phone.id, phone.address),
            ).rowcount
        # A phone that has never confirmed anything is just being set up, and the app tells the person there
        if forgotten and phone.confirmed_at:
            self.warn(
                "Alerts stopped",
                f"\"{phone.name}\" of {phone.username} gets no alerts at the moment, because Google no longer accepts its address. "
                "Open the Viewer app on this phone to renew it.",
            )

    # The daily test

    def check_phones(self, now: float) -> None:
        """Called every minute."""
        with self.open_db() as db:
            phones = self.phones(db)
        if not phones:
            return
        if not self.can_confirm():
            # This has its own warning, and no phone is blamed for it
            self.outage_at = now
            return
        for phone in phones:
            is_open = phone.confirmed_at < phone.tested_at
            step = next_step(phone.tested_at, is_open, phone.warned_at is not None, self.outage_at, now)
            if step == "warn":
                self.warn_about(phone, now)
            elif step == "test":
                with self.open_db() as db:
                    db.execute("UPDATE paired_devices SET push_tested_at = ? WHERE id = ?", (now, phone.id))
                if self.push(phone, "test", "", "", TEST_KEPT_S) == "later":
                    # It never left, so the next check sends it again. Otherwise the phone would be blamed in the evening
                    with self.open_db() as db:
                        db.execute(
                            "UPDATE paired_devices SET push_tested_at = ? WHERE id = ? AND push_tested_at = ?", (phone.tested_at, phone.id, now)
                        )

    def warn_about(self, phone: Phone, now: float) -> None:
        with self.open_db() as db:
            db.execute("UPDATE paired_devices SET push_warned_at = ? WHERE id = ?", (now, phone.id))
        since = "yet"
        if phone.confirmed_at:
            since = "since " + time.strftime("%Y-%m-%d %H:%M", time.localtime(phone.confirmed_at))
        self.warn(
            "A phone gets no alerts",
            f"\"{phone.name}\" of {phone.username} has not confirmed an alert {since}. It may be switched off, without internet, "
            "or alerts no longer reach it.",
        )

    # What the phones say

    def received(self, message: dict) -> None:
        """Runs in the thread of the outside connection, so nothing here may wait for Google."""
        if message.get("type") != "from_device":
            return
        with self.open_db() as db:
            row = db.execute(
                "SELECT p.id, p.device_id, p.public_key, p.kind, u.is_admin, p.push_address, COALESCE(p.push_reported_at, 0) "
                "FROM paired_devices p JOIN users u ON u.id = p.user_id WHERE p.device_id = ?",
                (message.get("id"),),
            ).fetchone() if isinstance(message.get("id"), str) else None
        if row is None:
            return
        row_id, device_id, public_key, kind, is_admin, address, reported_at = row
        try:
            name, body = read_signed(public_key, device_id, message.get("data"))
        except (ValueError, RecursionError):
            log.warning("A message of a paired device was not understood")
            return
        if name == "ask":
            with self.open_db() as db:
                changed = db.execute(
                    "UPDATE paired_devices SET alarm_app = ?1 WHERE id = ?2 AND alarm_app IS NOT ?1", (int(body.get("alarm") is True), row_id)
                ).rowcount
                key = keys.public_key_text(keys.web_push_key(db))
            self.answer(device_id, "info", {"key": key, "wanted": bool(is_admin) and kind == "phone", "on": address is not None})
            if changed:
                self.phones_changed()
        elif name == "shown":
            self.shown(row_id, body.get("ids"))
        elif name in ("on", "off"):
            # An older message is worthless, so nobody can bring back an address that is no longer used
            if body["time"] <= reported_at:
                self.answer(device_id, "saved", {"refused": "time", "newer_than": int(reported_at)})
            elif name == "off":
                self.save_address(row_id, body["time"], None)
                self.answer(device_id, "saved", {})
            else:
                self.turn_on(row_id, device_id, kind == "phone" and is_admin, body)

    def turn_on(self, row_id: int, device_id: str, is_wanted: bool, body: dict) -> None:
        address, key, secret = (body.get(part) for part in ("address", "key", "secret"))
        try:
            good = bool(ADDRESS.fullmatch(address)) and len(pairing.from_text(key)) == 65 and len(pairing.from_text(secret)) == 16
        except (TypeError, ValueError):
            good = False
        if not good or not is_wanted:
            self.answer(device_id, "saved", {"refused": "address" if is_wanted else "not admin"})
            return
        self.save_address(row_id, body["time"], (address, key, secret))
        self.answer(device_id, "saved", {})
        self.do(lambda: self.first_test(row_id, device_id))

    def first_test(self, row_id: int, device_id: str) -> None:
        """An address can be dead from the start, so the phone learns at once what Google says."""
        with self.open_db() as db:
            phones = self.phones(db, row_id)
        if phones:
            result = self.push(phones[0], "test", "", "", TEST_KEPT_S)
            self.answer(device_id, "tested", {"result": "failed" if result == "later" else result})

    def save_address(self, row_id: int, reported_at: int, address: Optional[tuple]) -> None:
        with self.open_db() as db:
            db.execute(
                "UPDATE paired_devices SET push_address = ?, push_public_key = ?, push_secret = ?, push_reported_at = ?, "
                "push_tested_at = ?, push_failed_at = NULL, push_warned_at = NULL WHERE id = ?",
                (*(address or (None, None, None)), reported_at, time.time() if address else None, row_id),
            )
        self.phones_changed()

    def shown(self, row_id: int, ids: object) -> None:
        with self.changed:
            known = [id for id in ids if isinstance(id, str) and (row_id, id) in self.sent_ids] if isinstance(ids, list) else []
            was_try = [self.sent_ids.pop((row_id, id), False) for id in known]
            for id in known:
                self.waiting.pop(id, None)
        if known:
            now = time.time()
            with self.open_db() as db:
                db.execute("UPDATE paired_devices SET push_confirmed_at = ?, push_warned_at = NULL WHERE id = ?", (now, row_id))
                if any(was_try):
                    db.execute("UPDATE paired_devices SET try_confirmed_at = ? WHERE id = ?", (now, row_id))
            for id in known:
                self.on_shown(row_id, id)
            self.do(self.test_new_phones)

    def answer(self, device_id: str, name: str, body: dict) -> None:
        with self.open_db() as db:
            key = keys.server_key(db)
        self.tell({"type": "to_device", "id": device_id, "data": json.dumps({"name": name, **sign(key, name, device_id, body)})})
