"""
The offline alarm: when home goes silent, the introducer sends an alarm that this server has sealed in advance for
every phone of an admin. introducer/src/alarms.js describes the messages between the two.

The sealed alarms are renewed every few hours, because the push service accepts them for less than a day. When home
is back, the introducer tells how long it was silent, and the admins hear about it with the likely cause.

A test goes the same way through the introducer. One that shows nothing follows every morning, so an alarm that
would not arrive is noticed.
"""

import datetime
import logging
import secrets
import sqlite3
import time
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Callable, NamedTuple, Optional

from app import alerts, keys, pairing
from app.outside import milliseconds

log = logging.getLogger("onlyguarder")

SCHEMA = """
CREATE TABLE IF NOT EXISTS home_outages (
    -- When the introducer last heard from home and when it heard from it again, in milliseconds
    since INTEGER PRIMARY KEY,
    until INTEGER NOT NULL,
    cause TEXT NOT NULL,
    -- How often the alarm went out, and whether a phone has shown it
    rounds INTEGER NOT NULL,
    confirmed INTEGER NOT NULL
);
"""

TITLE, TEXT = "Your home has gone silent", "The power, the internet or the server is off."
SEALED_FOR_S = 23 * 3600
RENEW_EVERY_S = 6 * 3600
# A phone that was off gets the alarm later too, and the app then asks whether home is back
KEPT_S = 24 * 3600
# The introducer watches no more phones
MAX_PHONES = 40
WAIT_MINUTES = (3, 5, 10, 30)
PAUSE_HOURS = (1, 4, 12, 24)
TRY_PAUSE_S = 10
OUTAGES_SHOWN = 10
# The mains power is looked at every minute, so it may have failed a little before home went silent
POWER_MARGIN_S = 180

WAIT_SETTING = "offline_alarm_wait_minutes"
PAUSED_UNTIL_SETTING = "offline_alarm_paused_until"
PAUSED_BY_SETTING = "offline_alarm_paused_by"

CAUSES = {
    "internet": "The server kept running, so the internet was probably down.",
    "power": "The server kept running on its battery, because it had no mains power.",
    "program": "OnlyGuarder was started again during this time.",
    "computer": "The server was started again during this time. The power may have failed.",
}


class Watched(NamedTuple):
    """The own daily test of the alarm on one phone."""

    tested_at: float
    confirmed_at: float
    warned_at: Optional[float]


def uptime() -> float:
    """Seconds since this computer was started, or since some fixed moment where that is not known."""
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return time.monotonic()


def has_mains_power(folder: Path = Path("/sys/class/power_supply")) -> Optional[bool]:
    """None on a computer that does not say it, such as one without a battery."""
    states = []
    try:
        for supply in folder.iterdir():
            if (supply / "type").read_text().strip() == "Mains":
                states.append((supply / "online").read_text().strip() == "1")
    except OSError:
        return None
    return any(states) if states else None


def likely_cause(since: float, program_started_at: float, computer_started_at: float, no_power_at: Optional[float]) -> str:
    if computer_started_at > since:
        return "computer"
    if no_power_at is not None and no_power_at > since - POWER_MARGIN_S:
        return "power"
    return "program" if program_started_at > since else "internet"


def describe_time(since: float, until: float) -> str:
    begin, end = datetime.datetime.fromtimestamp(since), datetime.datetime.fromtimestamp(until)
    if begin.date() == end.date():
        return f"from {begin:%H:%M} to {end:%H:%M}"
    return f"from {begin:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M}"


class OfflineAlarm:
    """
    open_db opens the database and commits at its end. phone_alerts seals the messages and has the thread for the
    work. send gives a message to the introducer, and has_alarm says whether the connected one knows the alarm.
    can_test is false while the free allowance must be saved. warn tells the admins.
    """

    def __init__(
        self,
        open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"],
        phone_alerts: alerts.Alerts,
        send: Callable[[dict], bool],
        has_alarm: Callable[[], Optional[bool]],
        can_test: Callable[[], bool],
        warn: Callable[[str, str], object],
    ) -> None:
        self.open_db = open_db
        self.phone_alerts = phone_alerts
        self.send = send
        self.has_alarm = has_alarm
        self.can_test = can_test
        self.warn = warn
        # What the introducer has now: its answer, when it was sent, and what it was made from
        self.watched: Optional[int] = None
        self.synced_at: Optional[float] = None
        self.synced: Optional[tuple] = None
        # The tests that wait for a confirmation, and the last one that a person asked for
        self.test_ids: dict[tuple[int, str], None] = {}
        self.tries: dict[int, dict] = {}
        # For each phone, the daily test whose result is still open, and the one before it
        self.daily: dict[int, tuple[float, float]] = {}
        self.last_try = -float(TRY_PAUSE_S)
        self.outage_at = time.time()
        self.program_started_at_uptime = uptime()
        self.no_power_at: Optional[float] = None
        phone_alerts.each_minute = self.check
        phone_alerts.phones_changed = self.refresh
        phone_alerts.on_shown = self.shown

    # What the introducer keeps

    def connected(self) -> None:
        self.watched = self.synced_at = self.synced = None
        self.refresh()

    def lost(self) -> None:
        self.watched = self.synced_at = self.synced = None

    def refresh(self) -> None:
        """Can be called from every thread, and returns at once."""
        if self.has_alarm():
            self.phone_alerts.do(self.sync)

    def phones(self, db: sqlite3.Connection) -> list[alerts.Phone]:
        able = {row[0] for row in db.execute("SELECT id FROM paired_devices WHERE alarm_app = 1")}
        return [phone for phone in self.phone_alerts.phones(db) if phone.id in able][:MAX_PHONES]

    def read(self, db: sqlite3.Connection) -> tuple[int, float]:
        """The waiting time in minutes and the end of the pause."""
        wait = keys.read_setting(db, WAIT_SETTING)
        return int(wait) if wait else WAIT_MINUTES[0], float(keys.read_setting(db, PAUSED_UNTIL_SETTING) or 0)

    def wanted(self) -> tuple:
        with self.open_db() as db:
            phones, (wait, paused_until) = self.phones(db), self.read(db)
        return tuple((phone.device_id, phone.address, phone.key) for phone in phones), wait, paused_until

    def seal(self, phone: alerts.Phone, kind: str, title: str, text: str, kept_s: int, id: str, confirm: bool, lasts_s: int) -> dict:
        request = self.phone_alerts.prepare(phone, kind, title, text, kept_s, id, confirm, lasts_s)
        return {**request._asdict(), "body": pairing.to_text(request.body)}

    def sync(self) -> None:
        """Gives the introducer new alarms for all phones, and then the settings, which also end the alarms of all others."""
        if not self.has_alarm():
            return
        wanted = self.wanted()
        with self.open_db() as db:
            phones, (wait, paused_until) = self.phones(db), self.read(db)
        for phone in phones:
            message = self.seal(phone, "silent", TITLE, TEXT, KEPT_S, secrets.token_urlsafe(9), False, SEALED_FOR_S)
            if not self.send({"type": "alarm", "id": phone.device_id, "message": message, "kept_s": SEALED_FOR_S}):
                return
        settings = {
            "ids": [phone.device_id for phone in phones], "wait_s": wait * 60, "pause_s": max(0.0, round(paused_until - time.time(), 1)),
        }
        if self.send({"type": "alarm_settings", **settings}):
            self.synced_at, self.synced = time.monotonic(), wanted

    def turn_off(self) -> bool:
        """Before the connection is given up for good. Returns whether the introducer was told, if it had to be."""
        with self.open_db() as db:
            is_used = bool(self.phones(db))
        has_alarm = self.has_alarm()
        return self.send({"type": "alarm_off"}) if has_alarm else has_alarm is False or not is_used

    # What the introducer says

    def received(self, message: dict) -> None:
        """Runs in the thread of the outside connection, so nothing here may wait for Google."""
        kind = message.get("type")
        if kind == "alarms" and type(message.get("count")) is int:
            self.watched = message["count"]
        elif kind == "alarm_test":
            self.tested(message.get("id"), message.get("result"))
        elif kind == "silence":
            self.note_silence(message)

    def tested(self, device_id: object, result: object) -> None:
        with self.open_db() as db:
            phone = next((phone for phone in self.phones(db) if phone.device_id == device_id), None)
        if phone is None:
            return
        if phone.id in self.tries:
            self.tries[phone.id]["result"] = result
        self.note_daily(phone.id, was_sent=result != "later")
        if result == "gone":
            self.phone_alerts.address_is_gone(phone)
            self.refresh()

    def note_daily(self, row_id: int, was_sent: bool) -> None:
        """A daily test that never left is sent again by the next check, so the phone is not blamed for it."""
        times = self.daily.pop(row_id, None)
        if times is None or was_sent:
            return
        tested_at, before = times
        with self.open_db() as db:
            db.execute("UPDATE paired_devices SET alarm_tested_at = ? WHERE id = ? AND alarm_tested_at = ?", (before, row_id, tested_at))

    def note_silence(self, message: dict) -> None:
        since, until, rounds = milliseconds(message.get("since")), milliseconds(message.get("until")), message.get("rounds")
        if since is None or until is None or until < since or type(rounds) is not int:
            return
        with self.open_db() as db:
            is_known = db.execute("SELECT 1 FROM home_outages WHERE since = ?", (since,)).fetchone() is not None
        if not is_known:
            # The times of the introducer are compared with this clock, which may differ
            now, up = time.time(), uptime()
            ahead = now - self.phone_alerts.right_time()
            cause = likely_cause(since / 1000 + ahead, now - (up - self.program_started_at_uptime), now - up, self.no_power_at)
            # Told before it is noted, so a crash in between can repeat it but never lose it
            self.warn("Your home is back", f"It was silent {describe_time(since / 1000 + ahead, until / 1000 + ahead)}. {CAUSES[cause]}")
            with self.open_db() as db:
                db.execute(
                    "INSERT OR IGNORE INTO home_outages (since, until, cause, rounds, confirmed) VALUES (?, ?, ?, ?, ?)",
                    (since, until, cause, rounds, int(message.get("confirmed") is True)),
                )
        self.send({"type": "silence_noted", "since": since})

    # Every minute

    def check(self, now: float) -> None:
        if has_mains_power() is False:
            self.no_power_at = now
        if not self.has_alarm():
            self.outage_at = now
            return
        is_old = self.synced_at is None or time.monotonic() - self.synced_at >= RENEW_EVERY_S
        # Also notices what was changed in the database without telling this class
        if is_old or self.synced != self.wanted():
            self.sync()
        if self.can_test():
            self.check_phones(now)
        else:
            self.outage_at = now

    def check_phones(self, now: float) -> None:
        with self.open_db() as db:
            phones = self.phones(db)
            columns = "COALESCE(alarm_tested_at, 0), COALESCE(alarm_confirmed_at, 0), alarm_warned_at"
            states = {row[0]: Watched(*row[1:]) for row in db.execute(f"SELECT id, {columns} FROM paired_devices")}
        for phone in phones:
            state = states[phone.id]
            is_open = state.confirmed_at < state.tested_at
            step = alerts.next_step(state.tested_at, is_open, state.warned_at is not None, self.outage_at, now)
            if step == "warn":
                with self.open_db() as db:
                    db.execute("UPDATE paired_devices SET alarm_warned_at = ? WHERE id = ?", (now, phone.id))
                # A phone that gets no alerts at all has its own warning
                if phone.confirmed_at >= phone.tested_at:
                    self.warn(
                        "The offline alarm does not reach a phone",
                        f"\"{phone.name}\" of {phone.username} gets alerts, but it has not confirmed today's test of the offline alarm. "
                        "Open the Viewer app on this phone, and send a test in the settings, under Outside connection.",
                    )
            elif step == "test":
                with self.open_db() as db:
                    db.execute("UPDATE paired_devices SET alarm_tested_at = ? WHERE id = ?", (now, phone.id))
                self.daily[phone.id] = now, state.tested_at
                if not self.test(phone, "test", "", "", alerts.TEST_KEPT_S):
                    self.note_daily(phone.id, was_sent=False)

    def test(self, phone: alerts.Phone, kind: str, title: str, text: str, kept_s: int) -> bool:
        id = secrets.token_urlsafe(9)
        self.test_ids[(phone.id, id)] = None
        while len(self.test_ids) > alerts.IDS_KEPT:
            self.test_ids.pop(next(iter(self.test_ids)))
        message = self.seal(phone, kind, title, text, kept_s, id, True, alerts.REQUEST_LASTS_S)
        return self.send({"type": "alarm_test", "id": phone.device_id, "message": message})

    def shown(self, row_id: int, id: str) -> None:
        if (row_id, id) not in self.test_ids:
            return
        self.test_ids.pop((row_id, id), None)
        now = time.time()
        with self.open_db() as db:
            db.execute("UPDATE paired_devices SET alarm_confirmed_at = ?, alarm_warned_at = NULL WHERE id = ?", (now, row_id))
        if row_id in self.tries:
            self.tries[row_id]["confirmed_at"] = now

    # What an admin can do

    def need_introducer(self) -> None:
        has_alarm = self.has_alarm()
        if has_alarm is None:
            raise alerts.Refused("There is no outside connection at the moment. Try again in a minute.")
        if not has_alarm:
            raise alerts.Refused("Your introducer is too old for the offline alarm. Run the setup of the outside connection again.")

    def try_out(self) -> None:
        self.need_introducer()
        with self.open_db() as db:
            phones = self.phones(db)
        if not phones:
            raise alerts.Refused("No phone can get the offline alarm yet. Open the newest Viewer app on a phone where alerts are on.")
        now = time.monotonic()
        if now - self.last_try < TRY_PAUSE_S:
            raise alerts.Refused("A test was sent a moment ago. Wait ten seconds.")
        self.last_try = now
        self.tries = {}
        self.note_tries(phones)
        self.phone_alerts.do(lambda: self.send_tries(phones))

    def note_tries(self, phones: list[alerts.Phone]) -> None:
        for phone in phones:
            self.tries[phone.id] = {"at": time.time(), "result": None, "confirmed_at": None}

    def send_tries(self, phones: list[alerts.Phone]) -> None:
        """A visible test on each of these phones."""
        self.note_tries(phones)
        for phone in phones:
            text = "The offline alarm of your home reaches this phone."
            if not self.test(phone, "try", "Test of the offline alarm", text, alerts.ALERT_KEPT_S):
                self.tries[phone.id]["result"] = "later"

    def save_wait(self, minutes: int) -> None:
        with self.open_db() as db:
            db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (WAIT_SETTING, str(minutes)))
        self.refresh()

    def pause(self, hours: int, username: str) -> float:
        """0 hours end a pause."""
        until = time.time() + hours * 3600 if hours else 0.0
        with self.open_db() as db:
            values = [(PAUSED_UNTIL_SETTING, str(until)), (PAUSED_BY_SETTING, username)]
            db.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", values)
        self.refresh()
        return until

    def describe(self) -> dict:
        with self.open_db() as db:
            phones, (wait, paused_until) = self.phones(db), self.read(db)
            paused_by = keys.read_setting(db, PAUSED_BY_SETTING)
            confirmed = dict(db.execute("SELECT id, alarm_confirmed_at FROM paired_devices"))
            warned = {row[0] for row in db.execute("SELECT id FROM paired_devices WHERE alarm_warned_at IS NOT NULL")}
            others = [
                {"name": phone.name, "username": phone.username}
                for phone in self.phone_alerts.phones(db) if phone.id not in {phone.id for phone in phones}
            ]
            rows = db.execute("SELECT since, until, cause, rounds, confirmed FROM home_outages ORDER BY since DESC LIMIT ?", (OUTAGES_SHOWN,))
            silences = [
                {"since": row[0] / 1000, "until": row[1] / 1000, "cause": CAUSES.get(row[2], ""), "sent": row[3] > 0, "confirmed": bool(row[4])}
                for row in rows
            ]
        is_paused = paused_until > time.time()
        has_alarm = self.has_alarm()
        if has_alarm is None:
            state = "not connected"
        elif not has_alarm:
            state = "old introducer"
        elif not phones:
            state = "no phones"
        elif is_paused:
            state = "paused"
        else:
            state = "starting" if self.watched is None else "watching" if self.watched else "failed"
        return {
            "state": state,
            "watched": self.watched,
            "wait_minutes": wait,
            "paused_until": paused_until if is_paused else None,
            "paused_by": paused_by if is_paused else None,
            "phones": [
                {
                    "name": phone.name, "username": phone.username, "confirmed_at": confirmed.get(phone.id), "missed": phone.id in warned,
                    "test": self.tries.get(phone.id),
                }
                for phone in phones
            ],
            # Phones that get alerts, but whose app does not know the offline alarm yet
            "other_phones": others,
            "silences": silences,
        }

    def is_used(self) -> bool:
        with self.open_db() as db:
            return bool(self.phones(db))
