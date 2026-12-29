"""
The setup of the introducer, as the home server sees it. There is one at a time, and it runs in one of two ways: in the
separate service of this computer, started from the viewer, or as introducer/setup.js on another computer.

Both begin with a code that works once, get a ticket for it, and end with the address of the introducer. The service also
tells every step, which introducer/service.js describes, and the answers carry what an admin has chosen in the viewer.
It runs programs from the internet, so only known steps of the expected form are taken from it.

This also notices when the introducer at Cloudflare was made from other code than this server's copy.
"""

import hmac
import logging
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from contextlib import AbstractContextManager
from typing import Callable, Optional

from app import introducer_build, keys, outside

log = logging.getLogger("onlyguarder")

CODE_S = 10 * 60
TICKET_S = 30 * 60
# The service speaks every two seconds, but it is quiet while it unpacks or while the server restarts
SILENT_S = 2 * 60
# How long the viewer still shows how a setup ended
SHOWN_S = 60 * 60
# After an upload, Cloudflare can run the old code for a moment longer
SETTLES_S = 2 * 60
# The page that started an update goes on by itself. After this time, nobody seems to do that
WAITS_S = 5 * 60
# The build that the admins were told about, so that each one is told once
TOLD_SETTING = "introducer_told_build"

REASONS = ("stopped", "tools", "login", "account", "upload", "server", "interrupted")
LOGIN_CODE = re.compile(r"[A-Za-z0-9-]{6,16}")
MOST_ACCOUNTS = 200
LONGEST_NAME = 100

LOCAL_ADDRESSES = ("127.0.0.1", "::1")


def is_flag(value: object) -> bool:
    return isinstance(value, bool)


def is_near(value: object) -> bool:
    return type(value) is int and abs(value - time.time()) < 3600


def are_names(value: object) -> bool:
    return isinstance(value, list) and 1 < len(value) <= MOST_ACCOUNTS and all(isinstance(name, str) for name in value)


# What must come with each step, and nothing else may
STEPS: dict[str, dict[str, Callable[[object], bool]]] = {
    "preparing": {},
    "code": {"code": lambda value: isinstance(value, str) and bool(LOGIN_CODE.fullmatch(value)), "ends_at": is_near},
    "code_ended": {"refused": is_flag},
    "accounts": {"names": are_names},
    "other_account": {},
    "no_name": {},
    "installing": {},
    "logging_out": {},
    "done": {"logged_out": is_flag},
    "failed": {"logged_out": is_flag, "reason": lambda value: value in REASONS},
}
# What the service waits for in these steps. The number of the account comes from the person
ANSWERS = {"code_ended": {"again": True}, "no_name": {"again": True}, "other_account": {"go_on": True}}


class Refused(Exception):
    """The text is meant for the person, or for the setup tool."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


def plain_name(name: str) -> str:
    """The name of an account as harmless text. Control characters could turn the text around it."""
    clean = "".join(" " if unicodedata.category(char)[0] == "C" or unicodedata.category(char) in ("Zl", "Zp") else char for char in name)
    return clean.strip()[:LONGEST_NAME] or "Account without a name"


def read_step(message: dict) -> Optional[tuple[str, dict]]:
    step, more = message.get("step"), {key: value for key, value in message.items() if key not in ("ticket", "step")}
    checks = STEPS.get(step) if isinstance(step, str) else None
    if checks is None or set(more) != set(checks) or not all(check(more[key]) for key, check in checks.items()):
        return None
    if step == "accounts":
        more["names"] = [plain_name(name) for name in more["names"]]
    return step, more


def is_same(given: object, kept: Optional[str]) -> bool:
    return isinstance(given, str) and kept is not None and hmac.compare_digest(given.encode("utf-8", "replace"), kept.encode())


def typed(code: str) -> str:
    """A code can be typed by hand, so spaces, dashes and small letters make no difference."""
    return re.sub(r"[\s-]", "", code).upper()


class Run:
    """One setup, from its code to its end."""

    def __init__(self, code: str, by: str, is_here: bool) -> None:
        now = time.time()
        self.code: Optional[str] = typed(code)
        self.by = by
        # Whether it runs in the separate service of this computer
        self.is_here = is_here
        self.ends = now + CODE_S
        self.ticket: Optional[str] = None
        # The address it has brought, when, and what that was: "new", "updated" or "moved"
        self.host: Optional[str] = None
        self.saved_at = 0.0
        self.result: Optional[str] = None
        self.step = "starting"
        self.more: dict = {}
        self.answer: dict = {}
        self.must_stop = False
        self.heard_at = now
        self.ended_at: Optional[float] = None

    def end(self, step: str, more: dict) -> None:
        # Once the address is saved the setup has worked, whatever happened to its program after that
        if self.host is not None:
            step, more = "done", {"logged_out": more["logged_out"]}
        elif step == "done":
            step, more = "failed", {"logged_out": more["logged_out"], "reason": "interrupted"}
        self.step, self.more, self.answer = step, more, {}
        self.code = self.ticket = None
        self.ended_at = time.time()


class IntroducerSetup:
    """
    open_db opens the database and commits at its end. new_code makes a code, starter starts the service with it, and
    can_start says whether this computer has the service. note_change tells all admins that an admin has set up, updated
    or changed the introducer, and warn tells them that an update is waiting. build is the checksum of this server's copy.
    """

    def __init__(
        self,
        open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"],
        connection: outside.OutsideConnection,
        new_code: Callable[[], str],
        starter: Callable[[str], None],
        can_start: Callable[[], bool],
        note_change: Callable[[str, str, str], object],
        warn: Callable[[str, str], object],
        build: Optional[str],
    ) -> None:
        self.open_db = open_db
        self.connection = connection
        self.new_code = new_code
        self.starter = starter
        self.can_start = can_start
        self.note_change = note_change
        self.warn = warn
        self.build = build
        self.lock = threading.RLock()
        self.run: Optional[Run] = None
        self.behind_since: Optional[float] = None

    # For the viewer

    def current(self) -> Optional[Run]:
        """The setup, after a look at whether the service has gone silent. Call it with the lock."""
        run = self.run
        if run is not None and run.is_here and run.ended_at is None and time.time() - run.heard_at > SILENT_S:
            # Nobody knows whether the login was ended
            run.end("failed", {"logged_out": run.ticket is None, "reason": "silent"})
        return run

    def is_running(self) -> bool:
        """Whether the service is at work. A setup on another computer needs nothing from this one."""
        with self.lock:
            run = self.current()
            return run is not None and run.is_here and run.ended_at is None

    def describe(self) -> Optional[dict]:
        with self.lock:
            run = self.current()
            if run is None or not run.is_here or (run.ended_at is not None and time.time() - run.ended_at > SHOWN_S):
                return None
            shown = {
                "step": run.step, "by": run.by, "is_running": run.ended_at is None, "is_stopping": run.must_stop,
                # The page keeps showing a question until the service has taken the answer
                "is_answered": bool(run.answer), "result": run.result, **run.more,
            }
        if "ends_at" in shown:
            # The clock of the phone or computer that shows it can be wrong
            shown["seconds_left"] = max(0, round(shown.pop("ends_at") - time.time()))
        return shown

    def refuse_while_running(self) -> None:
        if self.is_running():
            raise Refused(409, "A setup of the introducer is running. Wait until it has ended, or stop it.")

    def make_code(self, by: str) -> str:
        """For the way from another computer. Only the newest code works, and a setup with an older one ends."""
        with self.lock:
            self.refuse_while_running()
            code = self.new_code()
            self.run = Run(code, by, is_here=False)
            return code

    def start(self, by: str) -> None:
        if not self.can_start():
            raise Refused(409, "This server cannot run the setup itself. Use the way from a computer.")
        with self.lock:
            self.refuse_while_running()
            code = self.new_code()
            run = self.run = Run(code, by, is_here=True)
        try:
            self.starter(code)
        except Exception:
            with self.lock:
                if self.run is run:
                    self.run = None
            raise

    def stop(self) -> None:
        with self.lock:
            run = self.current()
            if run is None or not run.is_here or run.ended_at is not None:
                raise Refused(409, "No setup is running.")
            if run.ticket is None:
                # The service has not begun, and without the code it ends by itself
                run.end("failed", {"logged_out": True, "reason": "stopped"})
            else:
                run.must_stop = True

    def choose(self, step: str, account: Optional[int]) -> None:
        """The answer of the person to a question. It counts only for the question that was shown."""
        with self.lock:
            run = self.current()
            if run is None or run.ended_at is not None or run.step != step:
                raise Refused(409, "The setup has gone on in the meantime.")
            if step == "accounts" and account is not None and 0 <= account < len(run.more["names"]):
                run.answer = {"account": account}
            elif step in ANSWERS:
                run.answer = ANSWERS[step]
            else:
                raise Refused(400, "This is not an answer to the question.")

    def forget(self) -> None:
        """When the address is removed, a setup on another computer must not bring it back."""
        with self.lock:
            self.refuse_while_running()
            self.run = None

    # For the setup itself

    def begin(self, code: str, address: str) -> str:
        """Takes the code and returns the ticket."""
        with self.lock:
            run = self.current()
            if (
                run is None or run.ends <= time.time() or not is_same(typed(code), run.code)
                or (run.is_here and address not in LOCAL_ADDRESSES)
            ):
                raise Refused(401, "This code is wrong, used or too old. Make a new one.")
            run.code, run.ticket = None, secrets.token_urlsafe(32)
            run.ends, run.heard_at = time.time() + TICKET_S, time.time()
            return run.ticket

    def with_ticket(self, ticket: object, address: str) -> Run:
        run = self.current()
        if (
            run is None or run.ends <= time.time() or not is_same(ticket, run.ticket)
            or (run.is_here and address not in LOCAL_ADDRESSES)
        ):
            raise Refused(401, "This setup has ended. Start again with a new code.")
        return run

    def finish(self, ticket: str, host: str, address: str) -> None:
        """The answer to it can get lost, so the same address may come again."""
        if not self.connection.accepts(host):
            raise Refused(400, "This is not the address of an introducer.")
        with self.lock:
            run = self.with_ticket(ticket, address)
            run.heard_at = time.time()
            if run.host is not None:
                if run.host != host:
                    raise Refused(401, "This setup has ended. Start again with a new code.")
                return
            with self.open_db() as db:
                before = outside.saved_host(db)
                outside.save_host(db, host)
            run.host, run.saved_at = host, time.time()
            run.result = "new" if before is None else "updated" if before == host else "moved"
        title, text = {
            "new": ("Outside connection set up", "Your home now has an introducer at Cloudflare."),
            "updated": ("Introducer updated", "The introducer at Cloudflare was updated, and its address is the same."),
            "moved": ("Introducer changed", "Your home now uses an introducer with another address. Phones and computers must be paired again."),
        }[run.result]
        try:
            self.note_change(run.by, title, text)
        except Exception as error:
            # The introducer is in place and saved, so the setup must not report a failure
            log.warning("Could not store the alert about the introducer (%s)", type(error).__name__)
        self.connection.address_changed()

    def progress(self, message: dict, address: str) -> dict:
        """Notes the step, and returns what an admin has chosen."""
        with self.lock:
            run = self.with_ticket(message.get("ticket"), address)
            if not run.is_here:
                raise Refused(401, "This setup has ended. Start again with a new code.")
            found = read_step(message)
            if found is None:
                raise Refused(400, "This step is not known.")
            step, more = found
            run.heard_at = time.time()
            if step in ("done", "failed"):
                run.end(step, more)
                return {}
            if step != run.step:
                run.answer = {}
            run.step, run.more = step, more
            # The upload cannot be taken back, so after it only the logout is left
            return {"stop": True} if run.must_stop and run.host is None else run.answer

    # An introducer from other code than this server's copy

    def needs_update(self) -> bool:
        if self.build is None or self.connection.connection is None or self.connection.build == self.build:
            return False
        with self.lock:
            return self.run is None or time.time() - self.run.saved_at > SETTLES_S

    def look(self) -> None:
        """Called every half minute. Tells the admins once for each build that an update waits for one of them."""
        if self.is_running() or not self.needs_update():
            self.behind_since = None
            return
        now = time.time()
        if self.behind_since is None:
            self.behind_since = now
        if now - self.behind_since < WAITS_S:
            return
        with self.open_db() as db:
            if keys.read_setting(db, TOLD_SETTING) == self.build:
                return
            db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (TOLD_SETTING, self.build))
        way = (
            "Open Settings, Outside connection, and press Update introducer. It asks for one approval at Cloudflare."
            if self.can_start() else "Run its setup again from a computer."
        )
        self.warn("The introducer needs an update", f"It does not match this server any more. {way} Until then, the old one keeps working.")
