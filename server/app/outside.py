"""
The outgoing connection from the home server to the introducer. The server opens it, so the router needs
no open port. It stays off until an address is saved, and nothing else in the server waits for it.

The protocol is described in introducer/src/index.js and introducer/src/proof.js. The packages websockets
and cryptography are loaded inside the functions, so the server starts and records without them.
"""

import base64
import json
import logging
import re
import sqlite3
import ssl
import threading
import time
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Callable, NamedTuple, Optional

from app import introducer_build, keys

if TYPE_CHECKING:
    from websockets.http11 import Response
    from websockets.sync.client import ClientConnection

log = logging.getLogger("onlyguarder")

HOST_SETTING = "outside_host"
# Present while the current break has already been reported, so a restart does not report it again
ALERT_SENT_SETTING = "outside_alert_sent"

# Only addresses at Cloudflare are accepted, so the setup cannot point the server anywhere else
HOST_PATTERN = re.compile(r"[a-z0-9-]{1,63}\.[a-z0-9-]{1,63}\.workers\.dev")
LOCAL_HOST_PATTERN = re.compile(r"127\.0\.0\.1:\d{1,5}")

ALIVE_EVERY_S = 60
ANSWER_WAIT_S = 20
OPEN_WAIT_S = 15
# The pauses between failed tries. A connection that lasted long enough starts again with the first one
PAUSES_S = (5, 10, 20, 40, 80, 160, 300)
# In the first minutes of a break the pauses stay below this, because the offline alarm goes out after three minutes
QUICK_RETURN_S = 5 * 60
LONGEST_QUICK_PAUSE_S = 20
# A try that does not reach Cloudflare uses nothing of the daily allowance, so home is back soon after its internet
LONGEST_OFFLINE_PAUSE_S = 30
STABLE_S = 60
ALERT_AFTER_S = 10 * 60
# How quickly a changed address is noticed while the connection waits for a message
CHANGE_CHECK_S = 1

ALIVE = '{"type":"alive"}'
CLOSED_REPLACED = 4000
# The first version of the introducer that lets paired devices connect
DEVICES_VERSION = 2
# The first version that passes on what paired devices and this server say to each other
MESSAGES_VERSION = 3
# The first version with the offline alarm
ALARM_VERSION = 4
MAX_MESSAGE_BYTES = 64 * 1024
# Cloudflare refuses the standard names of some programs
USER_AGENT = "OnlyGuarder"


class Status(NamedTuple):
    host: Optional[str]
    state: str
    since: float
    reason: Optional[str] = None


class NoAnswer(Exception):
    """The connection looks open, but nothing comes back."""


class UnreadableKey(Exception):
    """The server's own key is damaged."""


class AddressChanged(Exception):
    """The saved address was changed or removed, so this connection is no longer wanted."""


def saved_host(db: sqlite3.Connection) -> Optional[str]:
    return keys.read_setting(db, HOST_SETTING)


def save_host(db: sqlite3.Connection, host: str) -> None:
    db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (HOST_SETTING, host))
    db.execute("DELETE FROM settings WHERE key = ?", (ALERT_SENT_SETTING,))


def forget_host(db: sqlite3.Connection) -> None:
    db.execute("DELETE FROM settings WHERE key IN (?, ?)", (HOST_SETTING, ALERT_SENT_SETTING))


def read_refusal(response: "Response") -> dict:
    try:
        refusal = json.loads(response.body)
    except (TypeError, ValueError):
        return {}
    return refusal if isinstance(refusal, dict) else {}


def milliseconds(value: object) -> Optional[int]:
    """A time from the introducer, if it is one."""
    return value if type(value) is int and 10**12 <= value < 10**13 else None


def explain(error: Exception) -> str:
    """Tells an admin in simple words why there is no connection. The address is never part of it."""
    if isinstance(error, ImportError):
        return "A Python package is missing on the server. Update the server to install it."
    if isinstance(error, UnreadableKey):
        return "The server's own key cannot be read."
    if isinstance(error, NoAnswer):
        return "The introducer does not answer."

    from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus

    if isinstance(error, InvalidStatus):
        status, refusal = error.response.status_code, read_refusal(error.response).get("error")
        if refusal in ("signature", "no key"):
            return "The introducer does not accept this server. Run the setup again."
        if refusal in ("time", "used"):
            return "The introducer does not accept the server's clock."
        if status == 404:
            return "There is no introducer at the saved address. After a new setup this can take a few minutes."
        if status == 429:
            return "Cloudflare refuses more connections for now. Today's free allowance may be used up until midnight UTC."
        return f"The introducer answered with error {status}."
    if isinstance(error, ConnectionClosed):
        if was_replaced(error):
            return "Another server with the same key has taken over the connection."
        return "The connection was interrupted."
    if isinstance(error, ssl.SSLError):
        # Some routers answer in the introducer's place while there is no internet
        return (
            "There is no secure connection to the introducer. The internet connection at home may be down. "
            "After a new setup this can also take a few minutes."
        )
    if isinstance(error, (OSError, InvalidHandshake)):
        return "The introducer cannot be reached. The internet connection at home may be down."
    return f"Unexpected error ({type(error).__name__})."


def never_arrived(error: Exception) -> bool:
    """Whether the try ended before the introducer or Cloudflare answered, as without internet at home."""
    return isinstance(error, OSError)


def was_replaced(error: Exception) -> bool:
    received = getattr(error, "rcvd", None)
    return received is not None and received.code == CLOSED_REPLACED


class OutsideConnection:
    """
    Keeps one connection to the introducer in a thread of its own. open_db opens the database and
    commits at its end, alert reports a long break, and note_usage gets what the introducer says it has
    used, together with the time. on_connected is called after every new connection to an introducer that
    knows paired devices, on_message gets its other messages, and on_lost is called when the connection has
    ended. Tests set allow_local to reach an introducer on this computer, which has no certificate.
    """

    def __init__(
        self,
        open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"],
        alert: Callable[[], object],
        allow_local: bool = False,
        note_usage: Optional[Callable[[object, float], object]] = None,
        on_connected: Optional[Callable[[], object]] = None,
        on_message: Optional[Callable[[dict], object]] = None,
        on_lost: Optional[Callable[[], object]] = None,
    ) -> None:
        self.open_db = open_db
        self.alert = alert
        self.note_usage = note_usage
        self.on_connected = on_connected
        self.on_message = on_message
        self.on_lost = on_lost
        # The open connection, for messages from other threads, and the version of its introducer
        self.connection: Optional["ClientConnection"] = None
        self.version = 0
        # The checksum of its code, or None for one from before the checksum
        self.build: Optional[str] = None
        self.allow_local = allow_local
        self.changed = threading.Event()
        self.stopped = False
        self.thread: Optional[threading.Thread] = None
        self.thread_lock = threading.Lock()
        self.status = Status(None, "connecting", 0.0)
        self.alert_sent = False
        self.connected_at = 0.0
        # The time in seconds that the introducer gave when it refused this server's clock, and time.monotonic() then
        self.learned_time: Optional[tuple[float, float]] = None
        self.last_signed_at = 0

    # Used by the rest of the server

    def accepts(self, host: str) -> bool:
        return bool(HOST_PATTERN.fullmatch(host) or (self.allow_local and LOCAL_HOST_PATTERN.fullmatch(host)))

    def start_if_set_up(self) -> None:
        with self.open_db() as db:
            host = saved_host(db)
        if host is not None:
            self.address_changed()

    def address_changed(self) -> None:
        """Call this after the address was saved or removed and committed."""
        self.changed.set()
        with self.thread_lock:
            if self.thread is None and not self.stopped:
                self.thread = threading.Thread(target=self.run, name="outside-connection", daemon=True)
                self.thread.start()

    def describe(self) -> dict:
        with self.open_db() as db:
            host = saved_host(db)
        status = self.status
        if host is None:
            return {"state": "off", "host": None, "since": None, "reason": None}
        if status.host != host:
            return {"state": "connecting", "host": host, "since": None, "reason": None}
        return {"state": status.state, "host": host, "since": status.since, "reason": status.reason}

    def knows_devices(self) -> Optional[bool]:
        """Whether the connected introducer lets paired devices in, or None without a connection."""
        return None if self.connection is None else self.version >= DEVICES_VERSION

    def passes_messages(self) -> bool:
        """Whether paired devices can answer at the moment."""
        return self.connection is not None and self.version >= MESSAGES_VERSION

    def is_set_up(self) -> bool:
        """After the address was removed, the connection is still open for a moment."""
        with self.open_db() as db:
            return saved_host(db) is not None

    def has_alarm(self) -> Optional[bool]:
        """Whether the connected introducer knows the offline alarm, or None without a connection."""
        return None if self.connection is None else self.version >= ALARM_VERSION

    def send(self, message: dict) -> bool:
        """Can be called from every thread. Returns whether the message was sent, not whether it arrived."""
        connection = self.connection
        if connection is None or self.version < DEVICES_VERSION:
            return False
        try:
            connection.send(json.dumps(message))
            return True
        except Exception as error:
            # The connection's own thread notices the same and connects again
            log.info("A message to the introducer was not sent (%s)", type(error).__name__)
            return False

    def stop(self) -> None:
        with self.thread_lock:
            self.stopped = True
            thread = self.thread
        self.changed.set()
        if thread is not None:
            thread.join(timeout=30)

    # The thread

    def run(self) -> None:
        while not self.stopped:
            # Cleared before the address is read, so a change in between is not missed
            self.changed.clear()
            try:
                with self.open_db() as db:
                    host = saved_host(db)
                    self.alert_sent = keys.read_setting(db, ALERT_SENT_SETTING) is not None
                if host is None:
                    if not self.stopped:
                        self.changed.wait()
                    continue
                self.keep_connected(host)
            except Exception as error:
                log.warning("The outside connection starts again after an error (%s)", type(error).__name__)
                self.changed.wait(PAUSES_S[0])

    def keep_connected(self, host: str) -> None:
        """Connects again and again, and returns only when the address was changed."""
        self.status = Status(host, "connecting", time.time())
        down_since = time.monotonic()
        failures = offline_tries = 0
        while not (self.changed.is_set() or self.stopped):
            try:
                self.connect_once(host)
            except AddressChanged:
                return
            except Exception as error:
                failure = error
            now = time.monotonic()
            reason = explain(failure)
            before = self.status
            if before.state == "connected":
                if now - self.connected_at >= STABLE_S:
                    failures = 0
                down_since = now
            if before.reason != reason:
                log.warning("No outside connection: %s", reason)
            since = before.since if before.state == "broken" else time.time()
            self.status = Status(host, "broken", since, reason)
            if never_arrived(failure):
                pause = min(PAUSES_S[min(offline_tries, len(PAUSES_S) - 1)], LONGEST_OFFLINE_PAUSE_S)
                offline_tries += 1
            else:
                # The other server would be pushed out again at once, and then push back
                pause = PAUSES_S[-1] if was_replaced(failure) else PAUSES_S[min(failures, len(PAUSES_S) - 1)]
                if now - down_since < QUICK_RETURN_S and not was_replaced(failure):
                    pause = min(pause, LONGEST_QUICK_PAUSE_S)
                failures += 1
                offline_tries = 0
            self.wait_after_failure(pause, down_since)

    def wait_after_failure(self, pause_s: float, down_since: float) -> None:
        ends = time.monotonic() + pause_s
        alert_at = down_since + ALERT_AFTER_S
        if not self.alert_sent and alert_at <= ends:
            if self.changed.wait(max(0.0, alert_at - time.monotonic())):
                return
            self.send_alert()
        self.changed.wait(max(0.0, ends - time.monotonic()))

    def send_alert(self) -> None:
        """Noted before it is sent, because sending can take long and a restart must not repeat it."""
        with self.open_db() as db:
            db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, '1')", (ALERT_SENT_SETTING,))
        self.alert_sent = True
        try:
            self.alert()
        except Exception as error:
            log.warning("Could not store the alert about the outside connection (%s)", type(error).__name__)
            self.forget_alert()

    def forget_alert(self) -> None:
        try:
            with self.open_db() as db:
                db.execute("DELETE FROM settings WHERE key = ?", (ALERT_SENT_SETTING,))
            self.alert_sent = False
        except sqlite3.OperationalError:
            # A busy database must not end the connection. The next answer tries again
            pass

    def connect_once(self, host: str) -> None:
        """Returns never. It always ends with an error that says why there is no connection."""
        from websockets.exceptions import InvalidStatus

        try:
            self.talk(host)
        except InvalidStatus as refused:
            # A wrong clock is corrected with the time from the refusal, and only once without a pause
            if not self.learn_time(read_refusal(refused.response)):
                raise
            self.talk(host)

    def talk(self, host: str) -> None:
        from websockets.sync.client import connect

        scheme = "ws" if self.allow_local and LOCAL_HOST_PATTERN.fullmatch(host) else "wss"
        headers, signed_at = self.proof(host)
        with connect(
            f"{scheme}://{host}/server",
            additional_headers=headers,
            user_agent_header=USER_AGENT,
            open_timeout=OPEN_WAIT_S,
            close_timeout=2,
            # The signs of life already show whether the connection works in both directions
            ping_interval=None,
            compression=None,
            max_size=MAX_MESSAGE_BYTES,
        ) as connection:
            self.last_signed_at = signed_at
            self.version, self.build = 0, None
            try:
                while True:
                    connection.send(ALIVE)
                    sent_at = time.monotonic()
                    usage = self.wait_for_answer(connection, sent_at + ANSWER_WAIT_S)
                    self.note_answer(host)
                    self.pass_on_usage(usage)
                    if self.connection is None:
                        self.connection = connection
                        if self.version >= DEVICES_VERSION:
                            self.pass_on(self.on_connected)
                    # An end of the connection is noticed at once too
                    while (message := self.receive(connection, sent_at + ALIVE_EVERY_S)) is not None:
                        self.read(message)
            finally:
                self.connection = None
                self.pass_on(self.on_lost)

    def receive(self, connection: "ClientConnection", until: float) -> Optional[object]:
        """The next message, or None when the time is over."""
        while True:
            if self.changed.is_set() or self.stopped:
                raise AddressChanged
            left = until - time.monotonic()
            if left <= 0:
                return None
            try:
                return connection.recv(timeout=min(left, CHANGE_CHECK_S))
            except TimeoutError:
                continue

    def wait_for_answer(self, connection: "ClientConnection", until: float) -> object:
        """Returns the introducer's report of its use, which nobody has checked yet."""
        while (message := self.receive(connection, until)) is not None:
            answer = self.read(message)
            if answer.get("type") == "alive":
                return answer.get("usage")
        raise NoAnswer

    def read(self, text: object) -> dict:
        """Understands one message, and passes it on when it is not for the connection itself."""
        try:
            message = json.loads(text)
        except (ValueError, RecursionError):
            return {}
        if not isinstance(message, dict):
            return {}
        kind = message.get("type")
        if kind == "hello":
            self.version = message["version"] if type(message.get("version")) is int else 0
            self.build = introducer_build.read(message.get("build"))
        elif kind != "alive":
            # A newer introducer may send messages that this version does not know yet
            self.pass_on(self.on_message, message)
        return message

    def pass_on(self, receiver: Optional[Callable[..., object]], *message: dict) -> None:
        """Paired devices are less important than the connection, so no error there may end the connection."""
        if receiver is None:
            return
        try:
            receiver(*message)
        except Exception as error:
            log.warning("Could not handle a message about paired devices (%s)", type(error).__name__)

    def note_answer(self, host: str) -> None:
        if self.status.state != "connected":
            self.connected_at = time.monotonic()
            self.status = Status(host, "connected", time.time())
            log.info("The outside connection works")
        if self.alert_sent:
            self.forget_alert()

    def pass_on_usage(self, usage: object) -> None:
        """Counting is less important than the connection, so no error in it may end the connection."""
        if self.note_usage is None:
            return
        try:
            self.note_usage(usage, self.right_time())
        except Exception as error:
            log.warning("Could not store the use of the introducer (%s)", type(error).__name__)

    def right_time(self) -> float:
        """
        The time in seconds. After the introducer has refused this server's clock, it is counted from the introducer's
        time and not from the clock, because somebody may set the clock right while the connection stays open.
        """
        if self.learned_time is None:
            return time.time()
        then, counted_from = self.learned_time
        return then + time.monotonic() - counted_from

    # The proof

    def proof(self, host: str) -> tuple[dict, int]:
        """The signed time, in the form that introducer/src/proof.js describes."""
        # Every signature must have a later time than the last one
        signed_at = max(int(self.right_time() * 1000), self.last_signed_at + 1)
        with self.open_db() as db:
            try:
                key = keys.server_key(db)
            except ValueError as error:
                raise UnreadableKey from error
        signature = keys.short_signature(key, f"onlyguarder-introducer-v1\nserver\n{host}\n{signed_at}".encode())
        headers = {
            "X-OnlyGuarder-Time": str(signed_at),
            "X-OnlyGuarder-Signature": base64.urlsafe_b64encode(signature).rstrip(b"=").decode(),
        }
        return headers, signed_at

    def learn_time(self, refusal: dict) -> bool:
        """Takes the right time from a refusal. Returns whether another try makes sense."""
        now = milliseconds(refusal.get("now"))
        newer_than = milliseconds(refusal.get("newer_than"))
        if refusal.get("error") == "time" and now is not None:
            self.learned_time = now / 1000, time.monotonic()
            self.last_signed_at = 0
            return True
        if refusal.get("error") == "used" and newer_than is not None:
            self.last_signed_at = newer_than
            return True
        return False
