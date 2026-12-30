"""
The setup guide: every step from the second factor to video from outside, and whether it is done. It only reads.
What it says about a phone is about the newest one of the admin who asks.

A newly paired phone is also tested here, once and without being asked: with a visible alert as soon as alerts work on
it, and then with the offline alarm.
"""

import sqlite3
import time
from contextlib import AbstractContextManager
from typing import Callable, Optional

from app import alerts, keys, offline_alarm, outside, pairing, remote, telegram

PHONE_COLUMNS = (
    "id", "name", "push_address", "push_failed_at", "push_warned_at", "push_confirmed_at", "guide_alert_at", "try_confirmed_at",
    "alarm_app", "alarm_warned_at", "alarm_confirmed_at",
)


def is_backup_set(db: sqlite3.Connection) -> bool:
    return bool(keys.read_setting(db, telegram.TOKEN) and keys.read_setting(db, telegram.CHAT))


class SetupGuide:
    """open_db opens the database and commits at its end."""

    def __init__(
        self,
        open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"],
        connection: outside.OutsideConnection,
        phone_alerts: alerts.Alerts,
        home_alarm: offline_alarm.OfflineAlarm,
        needs_update: Callable[[], bool],
        remote_access: remote.RemoteAccess,
    ) -> None:
        self.open_db = open_db
        self.connection = connection
        self.phone_alerts = phone_alerts
        self.home_alarm = home_alarm
        self.needs_update = needs_update
        self.remote_access = remote_access
        phone_alerts.test_new_phones = self.test_new_phones

    # The two tests of a new phone

    def test_new_phones(self) -> None:
        """Called every minute and after every confirmation, in the thread that sends the alerts."""
        if self.phone_alerts.can_confirm():
            for phone in self.waiting("push_confirmed_at IS NOT NULL AND try_confirmed_at IS NULL AND guide_alert_at IS NULL"):
                if self.claim(phone, "guide_alert_at"):
                    self.phone_alerts.send_try(phone)
        if self.home_alarm.has_alarm() and self.home_alarm.can_test():
            with self.open_db() as db:
                able = {phone.id for phone in self.home_alarm.phones(db)}
            new = [phone for phone in self.waiting("try_confirmed_at IS NOT NULL AND guide_alarm_at IS NULL") if phone.id in able]
            self.home_alarm.send_tries([phone for phone in new if self.claim(phone, "guide_alarm_at")])

    def waiting(self, condition: str) -> list[alerts.Phone]:
        with self.open_db() as db:
            ids = {row[0] for row in db.execute(f"SELECT id FROM paired_devices WHERE {condition}")}
            return [phone for phone in self.phone_alerts.phones(db) if phone.id in ids] if ids else []

    def claim(self, phone: alerts.Phone, column: str) -> bool:
        """Noted before the test is sent, so that a phone never gets it twice."""
        with self.open_db() as db:
            changed = db.execute(f"UPDATE paired_devices SET {column} = ? WHERE id = ? AND {column} IS NULL", (time.time(), phone.id))
            return changed.rowcount > 0

    # The steps

    def describe(self, user: dict) -> dict:
        """user is the admin who asks. Before the second factor, only the first step says anything."""
        factor = {"id": "factor", "done": user["second_factor"] or user["can_change"], "state": "on" if user["second_factor"] else "off"}
        if not user["can_change"]:
            return self.finish([factor])
        with self.open_db() as db:
            row = db.execute(
                f"SELECT {', '.join(PHONE_COLUMNS)} FROM paired_devices WHERE user_id = ? AND kind = 'phone' ORDER BY paired_at DESC, id DESC",
                (user["id"],),
            ).fetchone()
            has_backup = is_backup_set(db)
            # The mark of a login from outside carries the number of the phone, see trusted_hash in main.py
            was_outside = row is not None and db.execute(
                "SELECT 1 FROM trusted_devices WHERE user_id = ? AND token_hash LIKE ?", (user["id"], f"remote:{row[0]}:%")
            ).fetchone() is not None
        phone = dict(zip(PHONE_COLUMNS, row)) if row else None
        outside_state = self.outside_state()
        alerts_state = self.alerts_state(phone)
        alarm_state = self.alarm_state(phone)
        test_state = "none" if phone is None or alerts_state in ("off", "stopped") else "sent" if phone["guide_alert_at"] else "not sent"
        if phone and phone["try_confirmed_at"]:
            test_state = "arrived"
        remote_state = "none" if phone is None else self.remote_access.describe()["state"]
        if remote_state == "ready" and was_outside:
            remote_state = "used"
        steps = [
            factor,
            {"id": "outside", "done": outside_state == "connected", "state": outside_state},
            {"id": "phone", "done": phone is not None, "state": "paired" if phone else "none"},
            {"id": "alerts", "done": alerts_state == "on", "state": alerts_state},
            {"id": "test", "done": test_state == "arrived", "state": test_state},
            {"id": "alarm", "done": alarm_state == "watching", "state": alarm_state},
            {"id": "backup", "done": has_backup, "state": "on" if has_backup else "off"},
            {"id": "remote", "done": remote_state in ("ready", "used"), "state": remote_state},
        ]
        return self.finish(steps, {"id": phone["id"], "name": phone["name"]} if phone else None)

    @staticmethod
    def finish(steps: list[dict], phone: Optional[dict] = None) -> dict:
        """The next step is the first open one. The last two are only recommended."""
        return {"steps": steps, "next": next((step["id"] for step in steps if not step["done"]), None), "phone": phone}

    def outside_state(self) -> str:
        state = self.connection.describe()["state"]
        # An older introducer still connects
        return "old" if state == "connected" and (self.connection.has_alarm() is False or self.needs_update()) else state

    @staticmethod
    def alerts_state(phone: Optional[dict]) -> str:
        if phone is None:
            return "none"
        state = pairing.describe_alerts(
            "phone", True, phone["push_address"] is not None, phone["push_failed_at"], phone["push_warned_at"], phone["push_confirmed_at"]
        )["state"]
        return "waiting" if state == "on" and phone["push_confirmed_at"] is None else state

    def alarm_state(self, phone: Optional[dict]) -> str:
        if phone is None or phone["push_address"] is None:
            return "none"
        if not phone["alarm_app"]:
            return "old app"
        home = self.home_alarm.describe()["state"]
        if home != "watching":
            return home
        if phone["alarm_warned_at"] is not None:
            return "missed"
        return "watching" if phone["alarm_confirmed_at"] else "not tested"
