"""
What the introducer has used of Cloudflare's free allowance. The introducer reports its count for the
present day with every answered sign of life. Requests from strangers that it refuses early are not in it.
"""

import datetime
import sqlite3
from contextlib import AbstractContextManager
from typing import Callable, NamedTuple, Optional

from app import keys

# What the introducer counts, with the names from introducer/src/index.js
KINDS = ("connections", "messages", "checks", "rows_written")
# Cloudflare counts connections, messages and timed checks together as requests
REQUEST_KINDS = ("connections", "messages", "checks")
FREE_PER_DAY = 100_000
WARN_AT_PERCENT = 70
# From here on, everything that can wait does, so that signs of life go on until midnight
STOP_AT_PERCENT = 90
LARGEST_AMOUNT = 10**12
DAYS_SHOWN = 30

REPORTED_AT_SETTING = "cloud_reported_at"
# The day whose warning was already sent, so a restart does not repeat it
WARNED_DAY_SETTING = "cloud_warned_day"


class Report(NamedTuple):
    day: str
    amounts: dict


def utc_day(now: float) -> datetime.date:
    """Cloudflare's allowance starts again at midnight UTC."""
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date()


def read_report(usage: object, now: float) -> Optional[Report]:
    """The report, or None when any part of it is damaged."""
    if not isinstance(usage, dict):
        return None
    amounts = {kind: usage.get(kind) for kind in KINDS}
    if not all(type(amount) is int and 0 <= amount <= LARGEST_AMOUNT for amount in amounts.values()):
        return None
    # The two clocks can be on different sides of midnight. Any other day would only fill the table
    near = {(utc_day(now) + datetime.timedelta(days=days)).isoformat() for days in (-1, 0, 1)}
    day = usage.get("day")
    return Report(day, amounts) if isinstance(day, str) and day in near else None


def used(db: sqlite3.Connection, day: str) -> Optional[dict]:
    """The use of each free allowance on that day, or None without a report."""
    amounts = dict(db.execute("SELECT kind, amount FROM cloud_usage WHERE day = ?", (day,)))
    if not amounts:
        return None
    return {
        "rows_written": amounts.get("rows_written", 0),
        "requests": sum(amounts.get(kind, 0) for kind in REQUEST_KINDS),
    }


class CloudLimits:
    """open_db opens the database and commits at its end, and warn sends the text to the admins."""

    def __init__(
        self, open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"], warn: Callable[[str], object]
    ) -> None:
        self.open_db = open_db
        self.warn = warn

    def note_report(self, usage: object, now: float) -> None:
        """Stores the report, and warns once on a day when most of an allowance is used."""
        report = read_report(usage, now)
        if report is None:
            return
        with self.open_db() as db:
            # A new introducer starts at zero on the same day, but what was used stays used
            db.executemany(
                "INSERT INTO cloud_usage (day, kind, amount) VALUES (?, ?, ?) "
                "ON CONFLICT (day, kind) DO UPDATE SET amount = MAX(amount, excluded.amount)",
                [(report.day, kind, amount) for kind, amount in report.amounts.items()],
            )
            db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (REPORTED_AT_SETTING, str(now)))
            percent = max(used(db, report.day).values()) * 100 // FREE_PER_DAY
            warned_day = keys.read_setting(db, WARNED_DAY_SETTING)
            # Days sort like text. A late report for yesterday must not repeat a warning
            due = percent >= WARN_AT_PERCENT and (warned_day is None or warned_day < report.day)
            if due:
                # Noted before it is sent, because a restart while sending must not repeat it
                db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (WARNED_DAY_SETTING, report.day))
        if not due:
            return
        try:
            self.warn(
                f"{percent}% of today's free allowance at Cloudflare is used. When all of it is used, "
                "the outside connection can stop until midnight UTC."
            )
        except Exception:
            # The next report tries again
            with self.open_db() as db:
                db.execute("DELETE FROM settings WHERE key = ?", (WARNED_DAY_SETTING,))
            raise

    def must_save(self, now: float) -> bool:
        with self.open_db() as db:
            amounts = used(db, utc_day(now).isoformat())
        return amounts is not None and max(amounts.values()) * 100 >= STOP_AT_PERCENT * FREE_PER_DAY

    def describe(self, now: float) -> dict:
        today = utc_day(now)
        tomorrow = datetime.datetime.combine(
            today + datetime.timedelta(days=1), datetime.time(), datetime.timezone.utc
        )
        days = [(today - datetime.timedelta(days=ago)).isoformat() for ago in reversed(range(DAYS_SHOWN))]
        with self.open_db() as db:
            reported_at = keys.read_setting(db, REPORTED_AT_SETTING)
            return {
                "limit": FREE_PER_DAY,
                "warn_at_percent": WARN_AT_PERCENT,
                "today": used(db, today.isoformat()),
                # The oldest day first and today last. A day without a report has no numbers, which is not zero
                "days": [{"day": day, "used": used(db, day)} for day in days],
                "reported_at": float(reported_at) if reported_at else None,
                "starts_again_at": tomorrow.timestamp(),
            }
