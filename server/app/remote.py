"""
Access from outside for paired phones. It is off until an admin turns it on.

A separate program, the line service (line/service.py), holds the connections with the phones. This server tells it
which phone to expect, and it passes on the bytes of that phone without being able to read them: the HTTPS inside ends
here, in entrance.py. Both programs meet in one folder that only they can open, with two sockets:

    control     one line of JSON for each message, see below
    entrance    the bytes of one stream of a phone. The service first sends the ticket of the line and a line break,
                and waits for the answer "+"

    message     from      parts
    offer       server    "line", "ticket", "sdp" and "stun", an address with a port, or null
    close       server    "line"
    answer      service   "line", "sdp"
    failed      service   "line"
    closed      service   "line"

The service ends when the control connection ends, so it runs only while this server wants it. The ticket is random, and
only this server knows which phone it stands for. So the service cannot invent a phone.

A phone asks for a line through the introducer, with {"name", "body", "signature"} in "to_home", as in alerts.py:

    NAME        from      body
    connect     phone     {"time", "offer"}       the time in milliseconds, and the offer (SDP) of one connection
    connected   server    {"to", "answer"}        or {"to", "refused"}, and "now" when the reason is "time"

"to" is the time of the request, so an old answer is worthless. Both are signed over
"onlyguarder-remote-v1\\nNAME\\nDEVICE ID\\nBODY". The offer and the answer hold the fingerprints of the keys that encrypt the
connection, so the introducer cannot put itself in the middle. The reasons are:

    off         access from outside is turned off
    account     only phones may do this, and only for an account with a second factor
    time        the clock of the phone differs too much, or the request is not newer than the last one
    busy        too many other phones are connected
    not ready   the line service does not run or did not answer

Inside the HTTPS the server shows a certificate with its own key, which the phone knows from the pairing. For a login the
phone gets a challenge at /remote/challenge and signs "onlyguarder-remote-v1\\nlogin\\nDEVICE ID\\nCHALLENGE". POST /login
and POST /login/fingerprint need both in the headers X-OnlyGuarder-Challenge and X-OnlyGuarder-Signature.
"""

import asyncio
import json
import logging
import secrets
import socket
import sqlite3
import threading
import time
from contextlib import AbstractContextManager, suppress
from pathlib import Path
from typing import Callable, NamedTuple, Optional

from starlette.responses import JSONResponse
from starlette.routing import Match, Mount

from app import keys, pairing

log = logging.getLogger("onlyguarder")

CONTEXT = "onlyguarder-remote-v1"
SWITCH_SETTING = "remote_access"
# Present while the current failure has already been reported, so a restart does not report it again
ALERT_SENT_SETTING = "remote_alert_sent"
# The place in the scope of a request that says which line it came through. Nothing that is sent can set it
LINE = "onlyguarder.line"

MOST_LINES = 3
# A request may be this much older or newer than the right time
TIME_WINDOW_MS = 2 * 60 * 1000
# The introducer passes on no more than 8 kB from a device
MOST_SDP = 8000
ANSWER_WAIT_S = 10
CHALLENGE_S = 5 * 60
MOST_CHALLENGES = 10
# Requests from outside carry only small forms. Footage comes from the cameras at home
MOST_BODY_BYTES = 64 * 1024
# A phone that removes itself still gets the answer
CLOSE_AFTER_S = 0.5
# The pauses between tries to start the line service
START_PAUSES_S = (5, 10, 20, 40, 60)
CHECK_EVERY_S = 1
ALERT_AFTER_S = 5 * 60
STUN = ("stun.cloudflare.com", 3478)
STUN_KEPT_S = 3600

# Everything else is refused from outside. A new request must be added here or to the list in tests/test_remote_rules.py.
# Nothing here deletes footage or switches a camera, an alert channel or a protection off
ALLOWED = {
    # The login and the own account
    ("GET", "/app/proof"),
    ("GET", "/remote/challenge"),
    ("GET", "/admin/status"),
    ("POST", "/login"),
    ("POST", "/login/code"),
    ("GET", "/login/fingerprint"),
    ("POST", "/login/fingerprint"),
    ("POST", "/logout"),
    ("POST", "/session/extend"),
    ("POST", "/me/check"),
    ("PUT", "/me/password"),
    # Watching
    ("GET", "/layout"),
    ("GET", "/stats"),
    ("GET", "/incidents"),
    ("GET", "/guards/{guard_id}/snapshot"),
    ("POST", "/guards/{guard_id}/live"),
    ("GET", "/guards/{guard_id}/live"),
    ("GET", "/guards/{guard_id}/timeline"),
    ("GET", "/guards/{guard_id}/segments"),
    ("GET", "/guards/{guard_id}/segments/{segment_id}/video"),
    ("GET", "/guards/{guard_id}/segments/{segment_id}/subtitles.vtt"),
    ("GET", "/guards/{guard_id}/events"),
    ("GET", "/guards/{guard_id}/events/{event_id}/picture"),
    ("GET", "/guards/{guard_id}/events/{event_id}/video"),
    ("GET", "/guards/{guard_id}/events/{event_id}/subtitles.vtt"),
    ("GET", "/guards/{guard_id}/range/video"),
    ("POST", "/guards/{guard_id}/range/prepare"),
    # Notifications, and Home and Away. Home needs a recent check from outside
    ("GET", "/notifications"),
    ("POST", "/notifications/seen"),
    ("PUT", "/admin/alerts-mode"),
    # From outside, footage can only be protected and not released
    ("PUT", "/admin/guards/{guard_id}/protect"),
    # A lost phone can be removed from another one
    ("GET", "/me/paired-devices"),
    ("DELETE", "/me/paired-devices/{device_id}"),
    ("GET", "/admin/users/{user_id}/paired-devices"),
    ("DELETE", "/admin/users/{user_id}/paired-devices/{device_id}"),
    # Looking at the settings
    ("GET", "/me/devices"),
    ("GET", "/me/second-factor"),
    ("GET", "/admin/settings"),
    ("GET", "/admin/telegram"),
    ("GET", "/admin/outside"),
    ("GET", "/admin/offline-alarm"),
    ("GET", "/admin/remote"),
    ("GET", "/admin/guide"),
    ("GET", "/admin/cloud-limits"),
    ("GET", "/admin/guards"),
    ("GET", "/admin/rooms"),
    ("GET", "/admin/users"),
    ("GET", "/admin/groups"),
    ("GET", "/admin/update"),
    ("GET", "/admin/system"),
}


class Device(NamedTuple):
    """A paired phone whose account has a second factor."""

    id: int
    device_id: str
    key: str
    name: str
    user_id: int
    username: str


class Line:
    """The connection of one phone. Its ticket is known only to this server and the line service."""

    def __init__(self, number: int, device: Device) -> None:
        self.number = number
        self.device = device
        self.ticket = secrets.token_urlsafe(32)
        self.since = time.time()
        # The open streams, for an end at once
        self.streams: set = set()
        self.lock = threading.Lock()
        self.challenges: dict[str, float] = {}

    def new_challenge(self) -> str:
        challenge, now = secrets.token_urlsafe(32), time.monotonic()
        with self.lock:
            kept = [each for each in self.challenges.items() if each[1] > now][-(MOST_CHALLENGES - 1):]
            self.challenges = {**dict(kept), challenge: now + CHALLENGE_S}
        return challenge

    def is_signed(self, challenge: str, signature: str) -> bool:
        """Whether the phone itself asks for a login. Each challenge works once, also when the signature is wrong."""
        with self.lock:
            ends = self.challenges.pop(challenge, None)
        if ends is None or ends <= time.monotonic():
            return False
        try:
            pairing.check_signature(self.device.key, signature, signed_text("login", self.device.device_id, challenge))
        except ValueError:
            return False
        return True


def signed_text(name: str, device_id: str, body: str) -> bytes:
    return f"{CONTEXT}\n{name}\n{device_id}\n{body}".encode()


def line_of(request) -> Optional[Line]:
    """The line of a request from outside, or None for one from home."""
    return request.scope.get(LINE)


def is_allowed(routes: list, scope: dict) -> bool:
    """Finds the request in the same way as the server itself, so both always mean the same one."""
    for route in routes:
        if route.matches(scope)[0] == Match.FULL:
            if isinstance(route, Mount):
                # The public files of the viewer
                return scope["method"] in ("GET", "HEAD")
            return (scope["method"], route.path) in ALLOWED
    return False


class RemoteAccess:
    """
    open_db opens the database and commits at its end, and send gives a message to the introducer. start_service starts
    the line service, and problem says why it cannot be started, or returns None. folder is where both programs meet.
    warn stores an alert for all admins. app is set when the server is complete, and line_closed gets every line that ends.
    """

    def __init__(
        self,
        open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"],
        send: Callable[[dict], bool],
        right_time: Callable[[], float],
        start_service: Callable[[], None],
        problem: Callable[[], Optional[str]],
        folder: Path,
        warn: Callable[[str], object],
    ) -> None:
        self.open_db = open_db
        self.send = send
        self.right_time = right_time
        self.start_service = start_service
        self.problem = problem
        self.folder = folder
        self.warn = warn
        self.app = None
        self.line_closed: Callable[[Line], None] = lambda line: None
        # Changes of the switch happen one after the other
        self.switch_lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.stopping: Optional[asyncio.Event] = None
        # Only the thread of the loop changes these
        self.lines: dict[int, Line] = {}
        self.answers: dict[int, asyncio.Future] = {}
        self.service: Optional[asyncio.StreamWriter] = None
        self.down_since = time.monotonic()
        self.last_number = 0
        self.stun: tuple[Optional[list], float] = (None, 0.0)
        # The time of the newest request of each phone. After a restart, the window for the time is enough, because an old
        # offer works only with the key of the phone that made it
        self.newest: dict[int, int] = {}

    # The switch

    def is_on(self) -> bool:
        with self.open_db() as db:
            return keys.read_setting(db, SWITCH_SETTING) is not None

    def switch(self, on: bool) -> bool:
        """Returns whether this changed anything."""
        with self.switch_lock:
            with self.open_db() as db:
                if on:
                    changed = db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, '1')", (SWITCH_SETTING,)).rowcount > 0
                else:
                    changed = db.execute("DELETE FROM settings WHERE key = ?", (SWITCH_SETTING,)).rowcount > 0
                    db.execute("DELETE FROM settings WHERE key = ?", (ALERT_SENT_SETTING,))
                    db.execute("DELETE FROM sessions WHERE channel = 'remote'")
            if on:
                self.begin()
            else:
                self.end()
            return changed

    def start_if_on(self) -> None:
        with self.switch_lock:
            if self.is_on():
                self.begin()

    def stop(self) -> None:
        with self.switch_lock:
            self.end()

    def begin(self) -> None:
        if self.thread is not None:
            return
        self.down_since = time.monotonic()
        self.loop, self.stopping = asyncio.new_event_loop(), asyncio.Event()
        self.thread = threading.Thread(target=self.run, args=(self.loop, self.stopping), name="remote-access", daemon=True)
        self.thread.start()

    def end(self) -> None:
        if self.thread is None:
            return
        self.loop.call_soon_threadsafe(self.stopping.set)
        self.thread.join(timeout=30)
        self.thread = self.loop = self.stopping = None

    def describe(self) -> dict:
        lines = list(self.lines.values())
        is_on, problem = self.is_on(), self.problem()
        if is_on and self.service is not None:
            state = "ready"
        elif problem is not None:
            # Also shown while it is off, because it cannot be turned on before this is solved
            state = problem
        elif not is_on:
            state = "off"
        else:
            state = "starting" if time.monotonic() - self.down_since < 60 else "down"
        return {
            "is_on": is_on,
            "state": state,
            "devices": [{"name": line.device.name, "username": line.device.username, "since": line.since} for line in lines],
        }

    # The thread

    def run(self, loop: asyncio.AbstractEventLoop, stopping: asyncio.Event) -> None:
        try:
            with asyncio.Runner(loop_factory=lambda: loop) as runner:
                runner.run(self.keep_open(stopping))
        except Exception:
            log.exception("The access from outside stopped")

    async def keep_open(self, stopping: asyncio.Event) -> None:
        while not stopping.is_set():
            try:
                await self.serve(stopping)
            except Exception as error:
                log.warning("The access from outside starts again after an error (%s)", type(error).__name__)
                await self.look_after(stopping, pause_s=START_PAUSES_S[-1])

    async def serve(self, stopping: asyncio.Event) -> None:
        from app.entrance import Entrance, certificate

        entrance = Entrance(certificate(self.open_db), self.line_with, self.app_for)
        servers = []
        try:
            for name, accept in (("entrance", entrance.accept), ("control", self.hear_service)):
                path = self.folder / name
                path.unlink(missing_ok=True)
                servers.append(await asyncio.start_unix_server(accept, path, limit=2 * MOST_BODY_BYTES))
                # The folder gives the socket its group, which only the line service has
                path.chmod(0o660)
            tries, try_at = 0, time.monotonic()
            while not stopping.is_set():
                if self.service is not None:
                    tries, try_at = 0, time.monotonic()
                elif time.monotonic() >= try_at and self.problem() is None:
                    try_at = time.monotonic() + START_PAUSES_S[min(tries, len(START_PAUSES_S) - 1)]
                    tries += 1
                    try:
                        await asyncio.to_thread(self.start_service)
                    except Exception as error:
                        log.warning("Could not start the line service (%s)", type(error).__name__)
                await self.look_after(stopping)
        finally:
            for server in servers:
                server.close()
            for line in list(self.lines.values()):
                self.close(line)
            if self.service is not None:
                self.service.close()
                self.service = None
            # The last bytes and ends still need a round of the loop
            await asyncio.sleep(0.05)

    async def look_after(self, stopping: asyncio.Event, pause_s: float = CHECK_EVERY_S) -> None:
        """Waits for a moment, and tells the admins once when the line service has been away for too long."""
        if self.service is None and time.monotonic() - self.down_since >= ALERT_AFTER_S and self.problem() != "loading":
            await asyncio.to_thread(self.report_failure)
        try:
            await asyncio.wait_for(stopping.wait(), pause_s)
        except TimeoutError:
            pass

    def report_failure(self) -> None:
        try:
            with self.open_db() as db:
                # Noted before it is sent, so that a restart in between does not repeat it
                is_new = db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, '1')", (ALERT_SENT_SETTING,)).rowcount > 0
            if is_new:
                self.warn(
                    "The service for video from outside has not been running for five minutes, so no phone can connect from "
                    "outside. Recording and the viewer at home are not affected."
                )
        except sqlite3.OperationalError:
            # A busy database. The next round tries again
            pass

    # The line service. It talks to the internet, so nothing that it says is trusted

    async def hear_service(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.service is not None:
            self.service.close()
            for line in list(self.lines.values()):
                self.close(line)
        self.service = writer
        self.forget_failure()
        log.info("The line service is connected")
        try:
            while text := await reader.readline():
                message = json.loads(text)
                kind, number = message.get("type"), message.get("line")
                if kind in ("answer", "failed") and (waiting := self.answers.get(number)) and not waiting.done():
                    sdp = message.get("sdp") if kind == "answer" else None
                    waiting.set_result(sdp if isinstance(sdp, str) and len(sdp) <= MOST_SDP else None)
                elif kind == "closed" and (line := self.lines.get(number)):
                    self.close(line)
        except (ValueError, AttributeError, TypeError, RecursionError, OSError) as error:
            log.warning("The line service was not understood (%s)", type(error).__name__)
        finally:
            writer.close()
            if self.service is writer:
                self.service, self.down_since = None, time.monotonic()
                for line in list(self.lines.values()):
                    self.close(line)

    def forget_failure(self) -> None:
        try:
            with self.open_db() as db:
                db.execute("DELETE FROM settings WHERE key = ?", (ALERT_SENT_SETTING,))
        except sqlite3.OperationalError:
            pass

    def tell_service(self, **message: object) -> None:
        if self.service is not None:
            self.service.write(json.dumps(message).encode() + b"\n")

    # The request of a phone

    def received(self, message: dict) -> bool:
        """
        Runs in the thread of the outside connection, so nothing here may wait for the line. Returns whether the message
        was meant for this part of the server.
        """
        if message.get("type") != "from_device" or not isinstance(message.get("data"), str):
            return False
        try:
            request = json.loads(message["data"])
        except (ValueError, RecursionError):
            return False
        if not isinstance(request, dict) or request.get("name") != "connect":
            return False
        try:
            self.asked(message.get("id"), request.get("body"), request.get("signature"))
        except (ValueError, TypeError, RecursionError):
            log.warning("A paired device asked for a connection in a wrong way")
        return True

    def asked(self, device_id: object, text: object, signature: object) -> None:
        if not all(isinstance(part, str) for part in (device_id, text, signature)):
            raise ValueError("not a request")
        with self.open_db() as db:
            row = db.execute(
                "SELECT p.id, p.device_id, p.public_key, p.name, p.user_id, u.username, p.kind, u.totp_confirmed_at "
                "FROM paired_devices p JOIN users u ON u.id = p.user_id WHERE p.device_id = ?",
                (device_id,),
            ).fetchone()
        if row is None:
            return
        device, kind, second_factor = Device(*row[:6]), row[6], row[7]
        pairing.check_signature(device.key, signature, signed_text("connect", device_id, text))
        body = json.loads(text)
        if not isinstance(body, dict) or type(body.get("time")) is not int or not 0 < body["time"] < 2**53:
            raise ValueError("no time")
        asked_at, now = body["time"], int(self.right_time() * 1000)
        if abs(now - asked_at) > TIME_WINDOW_MS or asked_at <= self.newest.get(device.id, 0):
            return self.answer(device, asked_at, refused="time", now=now)
        self.newest[device.id] = asked_at
        if not self.is_on():
            return self.answer(device, asked_at, refused="off")
        if kind != "phone" or second_factor is None:
            return self.answer(device, asked_at, refused="account")
        offer, loop = body.get("offer"), self.loop
        if not isinstance(offer, str) or not 0 < len(offer) <= MOST_SDP:
            raise ValueError("no offer")
        if loop is None or self.service is None:
            return self.answer(device, asked_at, refused="not ready")
        asyncio.run_coroutine_threadsafe(self.open_line(device, asked_at, offer), loop)

    def answer(self, device: Device, asked_at: int, **more: object) -> None:
        body = json.dumps({"to": asked_at, **more})
        with self.open_db() as db:
            key = keys.server_key(db)
        signature = pairing.to_text(keys.short_signature(key, signed_text("connected", device.device_id, body)))
        data = json.dumps({"name": "connected", "body": body, "signature": signature})
        self.send({"type": "to_device", "id": device.device_id, "data": data})

    async def open_line(self, device: Device, asked_at: int, offer: str) -> None:
        # A phone that asks again has lost its line
        for line in [line for line in self.lines.values() if line.device.id == device.id]:
            self.close(line)
        if len(self.lines) >= MOST_LINES:
            await asyncio.to_thread(self.answer, device, asked_at, refused="busy")
            return
        self.last_number += 1
        line = self.lines[self.last_number] = Line(self.last_number, device)
        waiting = self.answers[line.number] = asyncio.get_running_loop().create_future()
        try:
            stun = await asyncio.to_thread(self.find_stun)
            self.tell_service(type="offer", line=line.number, ticket=line.ticket, sdp=offer, stun=stun)
            try:
                sdp = await asyncio.wait_for(waiting, ANSWER_WAIT_S)
            except TimeoutError:
                sdp = None
        finally:
            del self.answers[line.number]
        # The phone may have been removed, or access turned off, while the service was working
        if sdp is not None and self.lines.get(line.number) is line and await asyncio.to_thread(self.still_belongs, device):
            await asyncio.to_thread(self.answer, device, asked_at, answer=sdp)
        else:
            self.close(line)
            await asyncio.to_thread(self.answer, device, asked_at, refused="not ready")

    def find_stun(self) -> Optional[list]:
        """The service may not ask a name server, because that is often another device at home."""
        address, until = self.stun
        if address is None or until <= time.monotonic():
            try:
                address = list(socket.getaddrinfo(*STUN, socket.AF_INET, socket.SOCK_DGRAM)[0][4])
            except OSError:
                # An old address is better than none
                return address
            self.stun = address, time.monotonic() + STUN_KEPT_S
        return address

    # The end of a line

    def close(self, line: Line) -> None:
        """Cuts the phone off at once. Its login stays until it ends or the phone is removed."""
        if self.lines.get(line.number) is not line:
            return
        del self.lines[line.number]
        waiting = self.answers.get(line.number)
        if waiting is not None and not waiting.done():
            waiting.set_result(None)
        for stream in list(line.streams):
            stream.abort()
        self.line_closed(line)
        self.tell_service(type="close", line=line.number)

    def still_belongs(self, device: Device) -> bool:
        with self.open_db() as db:
            return db.execute(
                "SELECT 1 FROM paired_devices p JOIN users u ON u.id = p.user_id "
                "WHERE p.id = ? AND p.user_id = ? AND u.totp_confirmed_at IS NOT NULL",
                (device.id, device.user_id),
            ).fetchone() is not None

    def devices_changed(self) -> None:
        """Call this after paired devices were removed and committed. The database has ended their logins already."""
        with self.open_db() as db:
            # What a browser needs to log in without a code, see trusted_hash in main.py
            db.execute(
                "DELETE FROM trusted_devices WHERE token_hash LIKE 'remote:%' "
                "AND CAST(substr(token_hash, 8) AS INTEGER) NOT IN (SELECT id FROM paired_devices)"
            )
        loop = self.loop
        for line in list(self.lines.values()):
            if loop is not None and not self.still_belongs(line.device):
                # The loop may end at the same moment, and then the line has ended too
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(loop.call_later, CLOSE_AFTER_S, self.close, line)

    # The requests that come through a line

    def line_with(self, ticket: str) -> Optional[Line]:
        return next((line for line in self.lines.values() if secrets.compare_digest(line.ticket, ticket)), None)

    def app_for(self, line: Line) -> Callable:
        """The server as this phone may see it. Every request is marked here, and nothing in it can change the mark."""

        async def run(scope, receive, send) -> None:
            if scope["type"] != "http":
                return
            scope = {**scope, LINE: line, "client": None}
            headers = {name.lower(): value for name, value in scope["headers"]}
            length = headers.get(b"content-length", b"0")
            if not is_allowed(self.app.routes, scope):
                refusal = JSONResponse({"detail": "This is possible only at home."}, 403)
            elif b"transfer-encoding" in headers or not length.isdigit() or int(length) > MOST_BODY_BYTES:
                refusal = JSONResponse({"detail": "This is too large."}, 413)
            else:
                return await self.app(scope, receive, send)
            await refusal(scope, receive, send)

        return run
