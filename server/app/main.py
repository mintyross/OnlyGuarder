"""Ingestion, timeline, viewer and admin API for the OnlyGuarder server."""

import base64
import bisect
import collections
import hashlib
import html
import hmac
import io
import itertools
import json
import logging
import math
import os
import queue
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Callable, Iterator, Literal, NamedTuple, Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response as RawResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageFont
from pydantic import AfterValidator, BaseModel, Field

from app import alerts, cloud_limits, fingerprint, guide, introducer_build, introducer_setup, keys, live, offline_alarm, outside, pairing, remote, telegram
from app.telegram import send_telegram

log = logging.getLogger("onlyguarder")
GUARD_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
USERNAME_PATTERN = r"^[A-Za-z0-9_.-]+$"
PAIRING_TTL_S = 600
# The first wrong passwords cost nothing. Each further one starts the next wait, and the last wait repeats
FREE_LOGIN_ATTEMPTS = 5
LOGIN_WAITS_S = (30, 60, 120, 240, 480, 900)
# A day without mistakes clears the count
LOGIN_ATTEMPTS_KEPT_S = 24 * 3600
# Names without an account are counted too, so an answer does not reveal which names exist
MAX_UNKNOWN_NAMES = 1000
# Password checks for unknown devices that may run at once. Trusted devices have a slot of their own
UNKNOWN_DEVICE_CHECKS = 2
# Wrong tries for one pairing code, from one network address and from all of them
MAX_PAIRING_ATTEMPTS_PER_ADDRESS = 5
MAX_PAIRING_ATTEMPTS_PER_CODE = 20
SESSION_COOKIE = "onlyguarder_session"
TRUSTED_COOKIE = "onlyguarder_device"
# Browsers keep a cookie for at most 400 days
TRUSTED_DEVICE_TTL_S = 400 * 24 * 3600
# Admin and viewer sessions last 4 hours, and a button in the panels extends them
SESSION_TTL_S = 4 * 3600
# However often it is extended, a session ends this long after the login
SESSION_MAX_S = 24 * 3600
# Sensitive account changes ask for the password, and a code, when the last check is older than this
RECENT_CHECK_S = 10 * 60
# The last use of a device is saved at most this often, so that watching does not write all the time
DEVICE_USE_SAVED_EVERY_S = 5 * 60
MIN_PASSWORD_LENGTH = 8
# A code from the recovery command on the server lets an admin choose a new password
RECOVERY_CODE_TTL_S = 15 * 60
# Codes from an authenticator app, as in RFC 6238
TOTP_STEP_S = 30
TOTP_DIGITS = 6
TOTP_SECRET_BYTES = 20
# The codes before and after the current one also work, because clocks differ a little
TOTP_DRIFT_STEPS = 1
# How long a device needs only the password after a code was entered on it
CODE_REMEMBERED_S = 30 * 24 * 3600
WRONG_ACCOUNT_OUTSIDE = "From outside, this phone works only with the account it is paired with."
# How long a right password waits for its code
LOGIN_SECOND_STEP_S = 5 * 60
SECOND_FACTOR_SETUP_S = 15 * 60
# After a login with a recovery code, a new authenticator needs only the password for this long
RECOVERY_LOGIN_SETUP_S = 15 * 60
RECOVERY_CODE_COUNT = 10
# Letters and digits that look alike are left out, because recovery codes are typed by hand
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
CODE_GROUPS = 4
CODE_GROUP_LENGTH = 4
# Wrong codes after a right password that make the server warn the admins, and how often it may do so
WRONG_CODES_BEFORE_ALERT = 5
WRONG_CODE_ALERT_COOLDOWN_S = 3600
PBKDF2_ITERATIONS = 200_000
DEFAULT_ALERT_SCORE = 0.5
# Detections are joined only when their clips would touch, because each clip adds a second on both sides
DEFAULT_INCIDENT_GAP_S = 2
OLD_DEFAULT_INCIDENT_GAP_S = 60
CLIP_PAD_S = 1.0
# The phones record one-minute files. No stored file is longer than this
MAX_SEGMENT_S = 3600
# A copied clip starts on a keyframe. Footage with rarer keyframes than this is encoded to keep clips short
MAX_EARLY_START_S = 2.0
# Cleaning up is suggested from this share of the storage limit, or below this share of free disk space
CLEANUP_USED_RATIO = 0.85
CLEANUP_DISK_FREE_RATIO = 0.1
# Events of newer footage may still be on their way, so it is not offered for cleanup
CLEANUP_MIN_AGE_S = 10 * 60
CLEANUP_MAX_SEGMENTS = 5000
# Without these, a home with months of footage reads all of it for a single day
INDEXES = """
CREATE INDEX IF NOT EXISTS segments_by_end ON segments (guard_id, ended_at);
CREATE INDEX IF NOT EXISTS segments_by_age ON segments (protected, started_at, size_bytes);
CREATE INDEX IF NOT EXISTS segments_by_upload ON segments (uploaded_at, size_bytes);
CREATE INDEX IF NOT EXISTS events_by_end ON events (guard_id, ended_at);
"""
# Below this much free space nothing more is stored, so that the database and the rest of the computer keep working
DISK_RESERVE_BYTES = 500 * 10**6
# The limit deletes footage at once, so a slip of the finger must not get through
MIN_QUOTA_BYTES = 10**9
# The phone sends pictures at the chosen rate only while someone watches the live view
IDLE_PREVIEW_FPS = 0.5
MAX_PREVIEW_FPS = 15.0
LIVE_WATCH_S = 5.0
DEFAULT_ALERTS_MODE = "away"
# Offline detection checks heartbeats against ONLINE_WINDOW_S on this interval
OFFLINE_CHECK_S = 30
# The updater may still go back to the older version before, which would use the saved ntfy address
NTFY_ENDS_AFTER_S = 5 * 60
# Motion sensitivity positions the phones understand, set in the admin panel
MotionSensitivityLevel = Literal["low", "medium", "high", "maximum"]


def page_rules(page: str) -> str:
    """
    What the viewer page may do. It runs only its own scripts, known by their checksums, so a text that somehow became
    a script does nothing. It talks to this server only, and no other page can show it inside of itself.
    """
    scripts = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'" for script in re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
    )
    none = "'none'"
    return (
        f"default-src 'none'; script-src {scripts or none}; style-src 'unsafe-inline'; img-src 'self' data:; "
        "media-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    )


class SafeHeaders:
    """Adds the rules above to every answer. It only touches the headers, so videos still flow through piece by piece."""

    def __init__(self, app, rules: str):
        self.app = app
        self.headers = [
            (b"content-security-policy", rules.encode()), (b"x-frame-options", b"DENY"), (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"),
        ]

    async def __call__(self, scope, receive, send):
        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *self.headers]}
            await send(message)

        await self.app(scope, receive, send_with_headers if scope["type"] == "http" else send)


def unfinished_name(target: Path) -> Path:
    """A phone that waited too long sends the same again while the first one is still written. Each gets a file of its own."""
    return target.with_name(f"{target.name}.{secrets.token_hex(4)}.part")


def sync_folder(folder: Path) -> None:
    """Makes a new name in a folder survive a power cut. Windows, where only the tests run, has no way for it."""
    if os.name == "nt":
        return
    handle = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def check_moment(value: float) -> float:
    """Seconds since 1970, until the year 3000. A phone or a stranger may send anything, also something that is not a number."""
    if not 0 <= value <= 32_503_680_000:
        raise ValueError("not a time")
    return value


# FastAPI leaves this check out when Query or Form stand behind it as a default, so there they stand inside of Annotated
Moment = Annotated[float, AfterValidator(check_moment)]
DEFAULT_MOTION_SENSITIVITY = "medium"
MOVEMENT_ALERT_COOLDOWN_S = 60
# A phone sends a heartbeat every 30 s, so four missed beats make a camera offline
ONLINE_WINDOW_S = 120
# The live preview is a series of snapshots, one JPEG per camera, stamped by the server
SNAPSHOT_MAX_BYTES = 512 * 1024
SNAPSHOT_MAX_SIDE = 1920
SNAPSHOT_QUALITY = 80
WATERMARK_FONT_SIZE = 22
ROOM_NAME_MAX = 40
CAMERA_LABEL_MAX = 40
GROUP_NAME_MAX = 40
# Prepared clips are copies, so they are dropped after a day or when they take too much space
CLIP_CACHE_MAX_AGE_S = 24 * 60 * 60
CLIP_CACHE_MAX_BYTES = 2 * 1024**3
# Unfinished clips live in folders with this prefix, and pruning leaves them alone
CLIP_WORK_PREFIX = "work_"
FOOTAGE_FONT_CANDIDATES = (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),)
# The server keeps an hour of its own load in memory for the graphs
HEALTH_SAMPLE_S = 15
HEALTH_HISTORY_S = 3600
UPDATE_UNIT = "onlyguarder-update.service"
UPDATE_STALE_S = 30 * 60
INTRODUCER_UNIT = "onlyguarder-introducer.service"
INTRODUCER_UNIT_FILE = Path("/etc/systemd/system") / INTRODUCER_UNIT
LINE_UNIT = "onlyguarder-line.service"
LINE_UNIT_FILE = Path("/etc/systemd/system") / LINE_UNIT
# The updater copies it beside the server
INTRODUCER_FOLDER = Path(__file__).resolve().parents[2] / "introducer"
# line/prepare.sh loads the packages of the line service into this folder and notes how far it is
LINE_PACKAGES_STATUS = Path(__file__).resolve().parents[2] / "line-packages" / "status.json"
DEFAULT_DATA_DIR = Path("./data")
ROOT_DIR = Path(__file__).resolve().parents[2]
VIEWER_DIR = ROOT_DIR / "viewer"

SCHEMA = """
CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guard_id TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL NOT NULL,
    size_bytes INTEGER NOT NULL,
    path TEXT NOT NULL,
    uploaded_at REAL NOT NULL,
    watermarked INTEGER NOT NULL DEFAULT 0,
    protected INTEGER NOT NULL DEFAULT 0,
    UNIQUE (guard_id, started_at)
);
-- How far the footage of a camera once reached. Without it, an event whose newest footage was deleted would wait for it
CREATE TABLE IF NOT EXISTS footage_reached (
    guard_id TEXT PRIMARY KEY,
    ended_at REAL NOT NULL
);
CREATE TRIGGER IF NOT EXISTS keep_how_far_footage_reached AFTER DELETE ON segments BEGIN
    INSERT OR IGNORE INTO footage_reached (guard_id, ended_at) VALUES (OLD.guard_id, OLD.ended_at);
    UPDATE footage_reached SET ended_at = OLD.ended_at WHERE guard_id = OLD.guard_id AND ended_at < OLD.ended_at;
END;
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guard_id TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL NOT NULL,
    score REAL NOT NULL,
    UNIQUE (guard_id, started_at)
);
CREATE TABLE IF NOT EXISTS devices (
    guard_id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL,
    created_at REAL NOT NULL,
    motion_sensitivity TEXT NOT NULL DEFAULT 'medium',
    desired_preview_fps REAL NOT NULL DEFAULT 0.5
);
CREATE TABLE IF NOT EXISTS movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guard_id TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL NOT NULL,
    UNIQUE (guard_id, started_at)
);
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS pairing_codes (
    code TEXT PRIMARY KEY,
    guard_id TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pairing_attempts (
    guard_id TEXT NOT NULL,
    address TEXT NOT NULL,
    failures INTEGER NOT NULL,
    PRIMARY KEY (guard_id, address)
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    expires_at REAL NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS heartbeats (
    guard_id TEXT PRIMARY KEY,
    last_seen REAL NOT NULL,
    battery INTEGER NOT NULL,
    queue_size INTEGER NOT NULL,
    recording INTEGER NOT NULL DEFAULT 1,
    moving INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS trusted_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_used_at REAL NOT NULL,
    UNIQUE (token_hash, user_id)
);
CREATE TABLE IF NOT EXISTS login_attempts (
    name_hash TEXT NOT NULL,
    device_id INTEGER NOT NULL,
    has_account INTEGER NOT NULL,
    failures INTEGER NOT NULL,
    last_failure_at REAL NOT NULL,
    PRIMARY KEY (name_hash, device_id)
);
CREATE TABLE IF NOT EXISTS admin_recovery (
    code_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS recovery_codes (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    used_at REAL,
    PRIMARY KEY (user_id, code_hash)
);
CREATE TABLE IF NOT EXISTS viewer_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS viewer_group_members (
    group_id INTEGER NOT NULL REFERENCES viewer_groups(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, user_id)
);
CREATE TABLE IF NOT EXISTS viewer_group_rooms (
    group_id INTEGER NOT NULL REFERENCES viewer_groups(id) ON DELETE CASCADE,
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, room_id)
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL NOT NULL,
    kind TEXT NOT NULL,
    guard_id TEXT NOT NULL,
    ref_id INTEGER,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    muted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS camera_online_state (
    guard_id TEXT PRIMARY KEY,
    online INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cloud_usage (
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    amount INTEGER NOT NULL,
    PRIMARY KEY (day, kind)
);
"""


class Heartbeat(BaseModel):
    battery: int = Field(ge=0, le=100)
    queue_size: int = Field(ge=0)
    # Older phones do not send these, and they were always recording and still
    recording: bool = True
    moving: bool = False


class PairingRequest(BaseModel):
    guard_id: str
    # Another phone takes the place of a camera that exists only when the admin was asked
    replace: bool = False


class PairingCompletion(BaseModel):
    guard_id: str
    code: str = Field(min_length=6, max_length=6)


class AdminSettings(BaseModel):
    # None means no storage limit
    quota_bytes: Optional[int] = Field(default=None, ge=0)
    alert_min_score: float = Field(default=DEFAULT_ALERT_SCORE, ge=0, le=1)
    incident_gap_seconds: Optional[int] = Field(default=None, ge=0, le=3600)


class TelegramToken(BaseModel):
    token: str = Field(max_length=150, pattern=telegram.TOKEN_PATTERN)


class UpdateSource(BaseModel):
    source: Literal["releases", "main"]


class SensitivityRequest(BaseModel):
    motion_sensitivity: MotionSensitivityLevel


class ControlRequest(BaseModel):
    recording: bool
    # None keeps the phone's current recording size
    resolution: Optional[Literal["SD", "HD", "FULL_HD"]] = None
    preview_fps: Optional[float] = Field(default=None, ge=0.5, le=MAX_PREVIEW_FPS)


class MovementEvent(BaseModel):
    started_at: Moment
    ended_at: Moment


class RemoteAccessSwitch(BaseModel):
    is_on: bool
    # Asked for every time, however recent the last check is
    password: str = Field(min_length=1, max_length=200)
    code: Optional[str] = Field(default=None, max_length=64)


class AlertsModeRequest(BaseModel):
    mode: Literal["home", "away"]


class OfflineAlarmSettings(BaseModel):
    wait_minutes: Literal[3, 5, 10, 30]


class OfflineAlarmPause(BaseModel):
    # 0 ends the pause
    hours: Literal[0, 1, 4, 12, 24]


class NotificationSeenRequest(BaseModel):
    up_to_id: int = Field(ge=0)


class ProtectRequest(BaseModel):
    from_ts: Moment = Field(..., alias="from")
    to_ts: Moment = Field(..., alias="to")
    protected: bool


class LoginRequest(BaseModel):
    # The owner's account is called admin, so the older login without a name still works
    username: str = Field(default="admin", min_length=1, max_length=40, pattern=USERNAME_PATTERN)
    password: str = Field(min_length=1, max_length=200)


class LoginCodeRequest(BaseModel):
    login_token: str = Field(min_length=1, max_length=100)
    # Six digits from the authenticator app, or a recovery code
    code: str = Field(min_length=1, max_length=64)


class FingerprintProof(BaseModel):
    """See fingerprint.py. The lengths are those of a P-256 key, a challenge and a signature in base64url."""

    key: str = Field(min_length=87, max_length=87)
    challenge: str = Field(min_length=43, max_length=43)
    signature: str = Field(min_length=86, max_length=86)


class IdentityProof(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: Optional[str] = Field(default=None, max_length=64)


class NewPassword(BaseModel):
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class SecondFactorCode(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class SetupRequest(BaseModel):
    setup_code: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)
    username: str = Field(default="admin", min_length=1, max_length=40, pattern=USERNAME_PATTERN)


class RecoveryRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40, pattern=USERNAME_PATTERN)
    code: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=40, pattern=USERNAME_PATTERN)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)
    is_admin: bool = False


class UserUpdate(BaseModel):
    username: Optional[str] = Field(default=None, min_length=1, max_length=40, pattern=USERNAME_PATTERN)
    # A new password signs the user out everywhere, except in the session that sets it
    password: Optional[str] = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=200)
    is_admin: Optional[bool] = None


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=GROUP_NAME_MAX)


class GroupUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=GROUP_NAME_MAX)
    # The rooms the group can see, and the accounts in it. Both are replaced as a whole.
    room_ids: list[int] = Field(default_factory=list)
    user_ids: list[int] = Field(default_factory=list)


class RoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=ROOM_NAME_MAX)


class CameraSetup(BaseModel):
    label: str = Field(default="", max_length=CAMERA_LABEL_MAX)
    # None means the camera is not placed in any room
    room_id: Optional[int] = None
    general_view: bool = False


class CleanupRequest(BaseModel):
    segment_ids: list[int] = Field(min_length=1, max_length=CLEANUP_MAX_SEGMENTS)


class MotionEvent(BaseModel):
    started_at: Moment
    ended_at: Moment
    score: float = Field(ge=0, le=1)


class DeviceSetup(BaseModel):
    # The phone's setup screen sends the name only when the owner typed one, so the saved name is kept otherwise
    label: Optional[str] = Field(default=None, max_length=CAMERA_LABEL_MAX)
    # Null means the camera is not placed in any room. A room left out of the request keeps the saved room.
    room_id: Optional[int] = None


class NewPairing(BaseModel):
    # The account that gets the device. None means the admin's own
    user_id: Optional[int] = None


class DeviceName(BaseModel):
    name: str = Field(min_length=1, max_length=pairing.NAME_MAX)


class OutsideSetupStart(BaseModel):
    code: str = Field(max_length=40)


class OutsideSetupEnd(BaseModel):
    ticket: str = Field(max_length=100)
    host: str = Field(max_length=200)


class OutsideSetupAnswer(BaseModel):
    # The question that the person has seen, and for the accounts the number of the chosen one
    step: str = Field(max_length=40)
    account: Optional[int] = None


def hash_token(token: str) -> str:
    """Devices and sessions are stored by token hash, so a leaked database does not reveal working tokens."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_recovery_code(code: str) -> str:
    """The code is typed by hand, so spaces, dashes and small letters make no difference."""
    return hash_token(re.sub(r"[\s-]", "", code).upper())


def new_recovery_code() -> str:
    return "-".join(
        "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_GROUP_LENGTH)) for _ in range(CODE_GROUPS)
    )


def totp_code(secret: str, step: int) -> str:
    """The code an authenticator app shows for a base32 key in this 30-second step."""
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF
    return str(number % 10**TOTP_DIGITS).zfill(TOTP_DIGITS)


def matching_totp_step(secret: str, code: str, now: float) -> Optional[int]:
    """The step a typed code belongs to, or None when it fits none of the accepted ones."""
    typed = re.sub(r"\s", "", code).encode("utf-8")
    current = int(now // TOTP_STEP_S)
    for step in range(current - TOTP_DRIFT_STEPS, current + TOTP_DRIFT_STEPS + 1):
        if hmac.compare_digest(totp_code(secret, step).encode("ascii"), typed):
            return step
    return None


def wrong_code_text(now: float) -> str:
    """Names the server's time, because every code fails when that clock is wrong."""
    return (
        "Wrong code, or it was used already. Wait for the next one and try again. "
        f"Codes need the right time. The server's clock says {time.strftime('%Y-%m-%d %H:%M', time.localtime(now))}."
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
    )
    return hmac.compare_digest(digest.hex(), digest_hex)


# Checked when a name has no account, so the answer takes as long as for a real one
UNUSED_PASSWORD_HASH = hash_password(secrets.token_urlsafe(16))


def login_wait_s(failures: int) -> int:
    """How long a login has to wait after this many wrong passwords in a row."""
    if failures <= FREE_LOGIN_ATTEMPTS:
        return 0
    return LOGIN_WAITS_S[min(failures - FREE_LOGIN_ATTEMPTS, len(LOGIN_WAITS_S)) - 1]


def describe_wait(seconds: float) -> str:
    """Rounds up, so a login at the stated time is never too early."""
    if seconds <= 60:
        amount, unit = math.ceil(seconds), "second"
    else:
        amount, unit = math.ceil(seconds / 60), "minute"
    return f"{amount} {unit}" if amount == 1 else f"{amount} {unit}s"


def send_quietly(sender: Callable[[str, str], None], title: str, message: str) -> None:
    try:
        sender(title, message)
    except Exception:
        # A failed alert must not reject the movement or event, which is already stored
        log.exception("Could not send the alert")


def draw_watermark(image: Image.Image, top_line: str, time_line: str) -> Image.Image:
    """Stamps the camera label and location at the top and the date and time at the bottom."""
    base = image.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = ImageFont.load_default(size=WATERMARK_FONT_SIZE)
    pad = max(4, base.width // 160)
    for text, at_top in ((top_line, True), (time_line, False)):
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        box_height = (bottom - top) + 2 * pad
        box_top = pad if at_top else base.height - pad - box_height
        draw.rectangle(
            (pad, box_top, pad + (right - left) + 2 * pad, box_top + box_height),
            fill=(0, 0, 0, 150),
        )
        draw.text((2 * pad - left, box_top + pad - top), text, font=font, fill=(255, 255, 255, 255))
    return Image.alpha_composite(base, overlay).convert("RGB")


def extract_event_picture(source: Path, offset_s: float, output: Path) -> bool:
    """Extracts one JPEG frame from a segment at [offset_s] seconds and caches it atomically."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return False
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.name + ".part.jpg")
    command = [
        ffmpeg,
        "-y",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, offset_s):.3f}",
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(partial),
    ]
    result = subprocess.run(command, capture_output=True, timeout=60)
    if result.returncode != 0 or not partial.exists():
        partial.unlink(missing_ok=True)
        return False
    partial.replace(output)
    return True


class ClipPiece(NamedTuple):
    """A part of one stored segment that belongs to a clip."""

    path: Path
    offset_s: float
    duration_s: float
    # Epoch time of the first frame of the piece
    starts_at: float
    # Footage stamped by an older version has the label and time in its picture, so it gets no subtitles
    stamped: bool = False


def clip_windows(events: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Returns the parts of time a clip shows: each movement with a second before and after, joined where they touch."""
    windows: list[tuple[float, float]] = []
    for started_at, ended_at in sorted(events):
        start, end = started_at - CLIP_PAD_S, ended_at + CLIP_PAD_S
        if windows and start <= windows[-1][1]:
            windows[-1] = (windows[-1][0], max(windows[-1][1], end))
        else:
            windows.append((start, end))
    return windows


def join_pieces(ffmpeg: str, pieces: list[Path], output: Path, work_dir: Path) -> bool:
    """Joins MP4 pieces of the same format without encoding them again."""
    concat_file = work_dir / "list.txt"
    concat_file.write_text("".join(f"file '{piece.name}'\n" for piece in pieces), encoding="utf-8")
    joined = work_dir / "joined.mp4"
    command = [
        ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-c", "copy", "-movflags", "+faststart", str(joined),
    ]
    result = subprocess.run(command, capture_output=True, timeout=300)
    if result.returncode != 0 or not joined.exists():
        log.warning("ffmpeg could not join a clip: %s", result.stderr[-300:].decode("utf-8", "replace"))
        return False
    joined.replace(output)
    return True


def describe_video(ffmpeg: str, path: Path) -> tuple[float, tuple]:
    """Returns the duration in seconds and the picture size and rotation of a video."""
    result = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, timeout=30)
    text = result.stderr.decode("utf-8", "replace")
    length = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    size = re.search(r"Video:.*?\b(\d{2,5}x\d{2,5})\b", text)
    rotation = re.search(r"rotation of (-?[\d.]+)", text)
    seconds = int(length[1]) * 3600 + int(length[2]) * 60 + float(length[3]) if length else 0.0
    return seconds, (size[1] if size else None, rotation[1] if rotation else None)


def low_priority() -> list[str]:
    """Encoding gives way to uploads and the viewer."""
    return ["nice", "-n", "10"] if os.name == "posix" and shutil.which("nice") else []


def shown_size(shape: tuple) -> Optional[str]:
    """The picture size after the rotation of the video is applied."""
    size, rotation = shape
    if size is not None and rotation is not None and round(abs(float(rotation))) % 180 == 90:
        return "x".join(reversed(size.split("x")))
    return size


def overlay_filter(label_file: str, starts_at: float, font: Optional[Path]) -> str:
    """
    Draws the camera label at the top and the running time at the bottom. The label comes from a file,
    so no user text reaches the filter. The time counts from the first frame, which is at starts_at.
    """

    def text_filter(text_option: str, y: str) -> str:
        options = [
            text_option, "x=12", f"y={y}", "fontsize=24", "fontcolor=white", "box=1", "boxcolor=black@0.6", "boxborderw=6",
        ]
        if font is not None:
            options.insert(0, f"fontfile={font.as_posix()}")
        return "drawtext=" + ":".join(options)

    clock = f"%{{pts\\:localtime\\:{starts_at:.3f}\\:%Y-%m-%d %H\\\\\\:%M\\\\\\:%S}}"
    return ",".join(
        ("setpts=PTS-STARTPTS", text_filter(f"textfile={label_file}:expansion=none", "12"), text_filter(f"text='{clock}'", "h-th-12"))
    )


def encode_pieces(
    ffmpeg: str,
    parts: list[ClipPiece],
    size: Optional[str],
    work_dir: Path,
    label: Optional[str] = None,
    progress: Optional[Callable[[float], None]] = None,
) -> Optional[list[Path]]:
    """
    Encodes the parts to their exact length. With a size, all pictures are fitted to it. With a label,
    the label and the running time are drawn into the picture, unless the footage already shows them.
    """
    fit = []
    if size is not None:
        width, height = size.split("x")
        fit = [
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        ]
    if label is not None:
        (work_dir / "label.txt").write_text(label, encoding="utf-8")
    font = next((path for path in FOOTAGE_FONT_CANDIDATES if path.exists()), None)
    total_s = sum(part.duration_s for part in parts)
    done_s = 0.0
    pieces = []
    for index, part in enumerate(parts):
        piece = work_dir / f"encoded_{index}.mp4"
        overlay = [overlay_filter("label.txt", part.starts_at, font)] if label is not None and not part.stamped else []
        command = [
            *low_priority(), ffmpeg, "-y", "-loglevel", "error", "-ss", f"{max(0.0, part.offset_s):.3f}",
            "-i", str(part.path.resolve()), "-t", f"{max(0.1, part.duration_s):.3f}", "-vf", ",".join(fit + overlay) or "null",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", piece.name,
        ]
        result = subprocess.run(command, capture_output=True, timeout=600, cwd=work_dir)
        if result.returncode != 0 or not piece.exists():
            log.warning("ffmpeg could not encode a clip: %s", result.stderr[-300:].decode("utf-8", "replace"))
            return None
        pieces.append(piece)
        done_s += part.duration_s
        if progress is not None:
            progress(done_s / total_s)
    return pieces


def export_clip(
    parts: list[ClipPiece], output: Path, label: str, progress: Optional[Callable[[float], None]] = None
) -> bool:
    """
    Makes the file for a download, with the label and the running time drawn into the picture, because
    many players hide a subtitle track. Each part is encoded once and takes its time from its own start.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None or not parts:
        return False
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=CLIP_WORK_PREFIX) as work:
        work_dir = Path(work)
        sizes = [shown_size(describe_video(ffmpeg, part.path)[1]) for part in parts]
        pieces = encode_pieces(ffmpeg, parts, sizes[0] if len(set(sizes)) > 1 else None, work_dir, label, progress)
        if pieces is None:
            return False
        if len(pieces) == 1:
            pieces[0].replace(output)
            return True
        return join_pieces(ffmpeg, pieces, output, work_dir)


def copy_clip(parts: list[ClipPiece], output: Path) -> Optional[list[float]]:
    """
    Cuts a clip by copying the footage, so nothing is encoded. A copy can only start on a keyframe,
    so each part may begin slightly early. Returns how many seconds early each part begins, or None
    when the clip could not be made. Parts with different picture shapes or rare keyframes are encoded.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None or not parts:
        return None
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=CLIP_WORK_PREFIX) as work:
        work_dir = Path(work)
        pieces = []
        early = []
        shapes = []
        for index, part in enumerate(parts):
            piece = work_dir / f"piece_{index}.mp4"
            command = [
                ffmpeg, "-y", "-loglevel", "error", "-ss", f"{max(0.0, part.offset_s):.3f}", "-i", str(part.path),
                "-t", f"{max(0.1, part.duration_s):.3f}", "-c", "copy", "-avoid_negative_ts", "make_zero",
                "-movflags", "+faststart", str(piece),
            ]
            result = subprocess.run(command, capture_output=True, timeout=60)
            if result.returncode != 0 or not piece.exists():
                log.warning("ffmpeg could not cut a clip: %s", result.stderr[-300:].decode("utf-8", "replace"))
                return None
            seconds, shape = describe_video(ffmpeg, piece)
            shapes.append(shape)
            early.append(min(max(0.0, seconds - part.duration_s), max(0.0, part.offset_s)))
            pieces.append(piece)
        if len(set(shapes)) > 1 or max(early) > MAX_EARLY_START_S:
            size = shown_size(shapes[0])
            if size is None:
                return None
            pieces = encode_pieces(ffmpeg, parts, size, work_dir)
            if pieces is None:
                return None
            early = [0.0] * len(parts)
        if len(pieces) == 1:
            pieces[0].replace(output)
        elif not join_pieces(ffmpeg, pieces, output, work_dir):
            return None
        return early


def prune_clips(folder: Path, keep: Path) -> None:
    """Deletes prepared clips that are old or do not fit the cache. The clip in keep always stays."""
    files = []
    oldest_allowed = time.time() - CLIP_CACHE_MAX_AGE_S
    for path in folder.rglob("*"):
        try:
            if path.is_file() and path != keep and path.suffix in (".mp4", ".json"):
                stat = path.stat()
                if path.parent.name.startswith(CLIP_WORK_PREFIX) and stat.st_mtime >= oldest_allowed:
                    continue
                files.append((stat.st_mtime, stat.st_size, path))
        except OSError:
            continue
    total = keep.stat().st_size if keep.exists() else 0
    for modified, size, path in sorted(files, key=lambda item: item[0], reverse=True):
        total += size
        if modified < oldest_allowed or total > CLIP_CACHE_MAX_BYTES:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                # A clip in use is removed the next time
                pass


def subtitle_cues(spans: list[tuple[float, float, float]], label: str) -> str:
    """
    Builds WebVTT text that shows the camera label and the running time, one cue per second.
    A span is (position in the video, epoch time at that position, duration), all in seconds.
    """

    def stamp(seconds: float) -> str:
        millis = max(0, round(seconds * 1000))
        hours, millis = divmod(millis, 3_600_000)
        minutes, millis = divmod(millis, 60_000)
        secs, millis = divmod(millis, 1000)
        return f"{hours:02}:{minutes:02}:{secs:02}.{millis:03}"

    label = html.escape(label)
    cues = ["WEBVTT", ""]
    number = 0
    for position, epoch, duration in spans:
        # Cues change on whole clock seconds, so the shown time is never behind
        for second in range(math.floor(epoch), math.ceil(epoch + duration)):
            begin = max(0.0, second - epoch)
            until = min(duration, second + 1 - epoch)
            if until - begin < 0.001:
                continue
            number += 1
            shown = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(second))
            cues.extend((str(number), f"{stamp(position + begin)} --> {stamp(position + until)}", f"{label} · {shown}", ""))
    return "\n".join(cues)


def parse_cpu_times(text: str) -> tuple[int, int]:
    """Returns the busy and total processor time from the first line of /proc/stat."""
    values = [int(value) for value in text.splitlines()[0].split()[1:9]]
    idle = values[3] + values[4]
    return sum(values) - idle, sum(values)


def parse_memory(text: str) -> tuple[int, int]:
    """Returns the used and total memory in bytes from /proc/meminfo. Memory the system can free counts as unused."""
    fields = dict(re.findall(r"^(\w+):\s+(\d+) kB", text, re.MULTILINE))
    total = int(fields["MemTotal"]) * 1024
    return total - int(fields["MemAvailable"]) * 1024, total


def read_cpu_temperature(sys_dir: Path = Path("/sys")) -> Optional[float]:
    """Returns the processor temperature in degrees Celsius, or None when the machine has no known sensor."""
    sensors = [
        zone / "temp"
        for zone in sorted(sys_dir.glob("class/thermal/thermal_zone*"))
        if (zone / "type").exists() and re.search(r"x86_pkg_temp|cpu", (zone / "type").read_text(), re.IGNORECASE)
    ]
    sensors += [
        chip / "temp1_input"
        for chip in sorted(sys_dir.glob("class/hwmon/hwmon*"))
        if (chip / "name").exists() and (chip / "name").read_text().strip() in ("coretemp", "k10temp")
    ]
    for sensor in sensors:
        try:
            degrees = int(sensor.read_text()) / 1000
        except (OSError, ValueError):
            continue
        if 0 < degrees < 150:
            return round(degrees, 1)
    return None


def validate_jpeg_upload(data: bytes, max_bytes: int, max_side: int, label: str) -> Image.Image:
    """Validates an uploaded JPEG payload for size, format and dimensions."""
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"{label} is too large")
    try:
        # Only the reader for JPEG, because the others are of no use here and each could have a fault
        image = Image.open(io.BytesIO(data), formats=("JPEG",))
        if image.format != "JPEG":
            raise ValueError("not a JPEG")
        if max(image.size) > max_side:
            raise ValueError(f"{label} is too large in pixels")
        image.load()
        return image
    except Exception:
        raise HTTPException(status_code=422, detail=f"{label} must be a JPEG image")


def describe_browser(user_agent: str) -> Optional[str]:
    """
    A short name for the device list, such as "Chrome on Android". Only this name is stored. Browsers
    also name the ones they are built on, so the order matters.
    """
    browsers = (
        ("OnlyGuarderViewer/", "OnlyGuarder Viewer"), ("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser/", "Samsung Internet"), ("Firefox/", "Firefox"),
        ("FxiOS/", "Firefox"), ("CriOS/", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari"),
    )
    systems = (
        ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
        ("CrOS", "ChromeOS"), ("Macintosh", "Mac"), ("Linux", "Linux"),
    )
    browser = next((name for mark, name in browsers if mark in user_agent), None)
    system = next((name for mark, name in systems if mark in user_agent), None)
    if browser and system:
        return f"{browser} on {system}"
    return browser or system


def create_app(
    data_dir: Optional[Path] = None,
    guard_tokens: Optional[dict] = None,
    admin_password: Optional[str] = None,
    notify: Optional[Callable[[str, str], None]] = None,
    pairing_ttl_s: int = PAIRING_TTL_S,
    update_starter: Optional[Callable[[], None]] = None,
    startup_grace_s: float = ONLINE_WINDOW_S,
    admins_need_second_factor: bool = True,
    local_introducer: bool = False,
    introducer_starter: Optional[Callable[[str], None]] = None,
    line_starter: Optional[Callable[[], None]] = None,
) -> FastAPI:
    """
    Builds the app. Everything the owner changes is stored in the database and set from the admin panel.
    The parameters guard_tokens, admin_password, notify, update_starter, admins_need_second_factor,
    local_introducer, introducer_starter and line_starter exist for tests only.
    """
    data_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR

    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "onlyguarder.sqlite3"
    setup = sqlite3.connect(db_path)
    setup.executescript(SCHEMA + pairing.SCHEMA + offline_alarm.SCHEMA + fingerprint.SCHEMA)
    # Databases created before a column existed get it added
    migrations = {
        "heartbeats": {
            "recording": "INTEGER NOT NULL DEFAULT 1",
            "moving": "INTEGER NOT NULL DEFAULT 0",
        },
        "devices": {
            "motion_sensitivity": "TEXT NOT NULL DEFAULT 'medium'",
            "label": "TEXT NOT NULL DEFAULT ''",
            "room_id": "INTEGER",
            "general_view": "INTEGER NOT NULL DEFAULT 0",
            # What the owner asked for on the phone. The phone reads it from the heartbeat reply and applies it.
            "desired_recording": "INTEGER NOT NULL DEFAULT 1",
            "desired_resolution": "TEXT",
            "desired_preview_fps": "REAL NOT NULL DEFAULT 0.5",
        },
        "segments": {
            "watermarked": "INTEGER NOT NULL DEFAULT 0",
            "protected": "INTEGER NOT NULL DEFAULT 0",
        },
        "sessions": {
            "user_id": "INTEGER REFERENCES users(id) ON DELETE CASCADE",
            # When the person last proved who they are. Sessions from an older version have no time here.
            # It is 0 when the login needed only the password although the account has a second factor
            "verified_at": "REAL",
            # Sessions from an older version have no login time, so they cannot be extended
            "created_at": "REAL",
            "trusted_device_id": "INTEGER",
            # How the browser is connected: "home", or "remote" for a phone outside. Each way accepts only its own
            "channel": "TEXT NOT NULL DEFAULT 'home'",
            # A login from outside works only on the phone it was made on, and ends when that phone is removed
            "paired_device_id": "INTEGER REFERENCES paired_devices(id) ON DELETE CASCADE",
        },
        "users": {
            "last_seen_notification": "INTEGER NOT NULL DEFAULT 0",
            "totp_secret": "TEXT",
            # The second factor is on once this has a time
            "totp_confirmed_at": "REAL",
            "totp_last_step": "INTEGER",
        },
        "trusted_devices": {
            # Until then this device needs only the password
            "code_valid_until": "REAL",
            "name": "TEXT",
        },
        "paired_devices": {
            "own_name": "TEXT",
            "push_confirmed_at": "REAL",
            "push_tested_at": "REAL",
            "push_warned_at": "REAL",
            "push_reported_at": "INTEGER",
            "alarm_app": "INTEGER",
            "alarm_tested_at": "REAL",
            "alarm_confirmed_at": "REAL",
            "alarm_warned_at": "REAL",
            "guide_alert_at": "REAL",
            "guide_alarm_at": "REAL",
            "try_confirmed_at": "REAL",
        },
    }
    for table, columns in migrations.items():
        existing = {row[1] for row in setup.execute(f"PRAGMA table_info({table})")}
        for column, definition in columns.items():
            if column not in existing:
                setup.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        if table == "paired_devices" and "guide_alert_at" not in existing:
            # Phones from before the setup guide are not tested again, and an alert that they confirmed is enough
            setup.execute("UPDATE paired_devices SET guide_alert_at = 0, guide_alarm_at = 0, try_confirmed_at = push_confirmed_at")
    # After the columns, which older homes get only above
    setup.executescript(INDEXES)
    setup.commit()
    setup.close()

    @contextmanager
    def connect() -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(db_path)
        try:
            # Deleting a room or a user also removes its links in groups and sessions
            conn.execute("PRAGMA foreign_keys = ON")
            with conn:
                yield conn
        finally:
            conn.close()

    def get_setting(db: sqlite3.Connection, key: str) -> Optional[str]:
        row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_setting(db: sqlite3.Connection, key: str, value: str) -> None:
        db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def validate_guard_id(guard_id: str) -> None:
        if not GUARD_ID_PATTERN.fullmatch(guard_id):
            raise HTTPException(status_code=400, detail="invalid guard id")

    def check_guard(guard_id: str, token: Optional[str]) -> None:
        validate_guard_id(guard_id)
        if token is None:
            raise HTTPException(status_code=401, detail="invalid device token")
        with connect() as db:
            row = db.execute("SELECT token_hash FROM devices WHERE guard_id = ?", (guard_id,)).fetchone()
        # A removed phone has no row left, so the phone is told it was removed and goes back to pairing
        if row is None:
            raise HTTPException(status_code=401, detail="guard removed")
        if not hmac.compare_digest(row[0], hash_token(token)):
            raise HTTPException(status_code=401, detail="invalid device token")

    # Accounts and sessions

    def session_user(request: Request) -> Optional[dict]:
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            return None
        line = remote.line_of(request)
        with connect() as db:
            row = db.execute(
                "SELECT u.id, u.username, u.is_admin, s.expires_at, u.totp_confirmed_at, s.verified_at, s.created_at, "
                "s.trusted_device_id, d.last_used_at FROM sessions s JOIN users u ON u.id = s.user_id "
                "LEFT JOIN trusted_devices d ON d.id = s.trusted_device_id WHERE s.token_hash = ? AND s.channel = ? "
                "AND s.paired_device_id IS ?",
                (hash_token(token), "remote" if line else "home", line.device.id if line else None),
            ).fetchone()
        now = time.time()
        if row is None or row[3] <= now:
            return None
        if row[8] is not None and now - row[8] >= DEVICE_USE_SAVED_EVERY_S:
            save_device_use(row[7], now)
        return {
            "id": row[0],
            "username": row[1],
            "is_admin": bool(row[2]),
            "expires_at": row[3],
            "second_factor": row[4] is not None,
            "can_change": can_change(bool(row[2]), row[4] is not None, row[5] is not None),
            "verified_at": row[5],
            "device_id": row[7],
            # The latest time this session can be extended to
            "extend_limit": row[3] if row[6] is None else max(row[3], row[6] + SESSION_MAX_S),
        }

    def save_device_use(device_id: int, now: float) -> None:
        try:
            with connect() as db:
                db.execute("UPDATE trusted_devices SET last_used_at = ? WHERE id = ?", (now, device_id))
        except sqlite3.OperationalError:
            # A busy database must not stop the page. The next request tries again
            pass

    def can_change(is_admin: bool, second_factor: bool, verified: bool) -> bool:
        """An admin without a second factor, or with a session that never asked for it, can only watch."""
        return is_admin and (not admins_need_second_factor or (second_factor and verified))

    def require_session(request: Request) -> dict:
        user = session_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="log in to continue")
        return user

    def require_admin_account(request: Request) -> dict:
        """For the few admin pages that stay readable without a second factor."""
        user = require_session(request)
        if not user["is_admin"]:
            raise HTTPException(status_code=403, detail="only admin users can do this")
        return user

    def require_admin(request: Request) -> dict:
        user = require_admin_account(request)
        if not user["can_change"]:
            raise HTTPException(
                status_code=403,
                detail="Log in again to change anything."
                if user["second_factor"]
                else "Set up your second factor in Settings, Security. Until then you can watch, but not change anything.",
            )
        return user

    def require_recent_check(user: dict = Depends(require_session)) -> dict:
        """Status 428 tells the viewer to ask for the password, and a code, and then to try again."""
        # A clock that was set back gives a negative time, which is not a recent check
        if user["verified_at"] is None or not 0 <= time.time() - user["verified_at"] < RECENT_CHECK_S:
            raise HTTPException(status_code=428, detail="Confirm that it is you, and then try again.")
        return user

    def set_session_cookie(request: Request, response: Response, token: str, max_age: int) -> None:
        # No Secure flag at home, because the home LAN is served over plain HTTP.
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=max_age,
            httponly=True,
            secure=remote.line_of(request) is not None,
            samesite="strict",
            path="/",
        )

    def start_session(
        request: Request, response: Response, db: sqlite3.Connection, user_id: int, device_id: int, fully_checked: bool = True
    ) -> tuple[str, float]:
        """
        Returns the hash the session is stored under and the time it ends. A login is not fully checked
        when the account has a second factor and the device was remembered, so no code was asked for.
        """
        token = secrets.token_urlsafe(32)
        now = time.time()
        expires_at = now + SESSION_TTL_S
        line = remote.line_of(request)
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        db.execute(
            "INSERT INTO sessions (token_hash, expires_at, user_id, verified_at, created_at, trusted_device_id, channel, paired_device_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                hash_token(token), expires_at, user_id, now if fully_checked else 0, now, device_id,
                "remote" if line else "home", line.device.id if line else None,
            ),
        )
        set_session_cookie(request, response, token, SESSION_TTL_S)
        return hash_token(token), expires_at

    def trusted_hash(request: Request, token: str) -> str:
        """
        A phone that is remembered at home still needs a code outside, so the same mark is another one there. It also
        works on no other phone. remote.py removes the marks of removed phones by the number in them.
        """
        line = remote.line_of(request)
        return f"remote:{line.device.id}:{hash_token(token)}" if line else hash_token(token)

    def find_trusted_device(db: sqlite3.Connection, request: Request, user_id: Optional[int]) -> Optional[int]:
        token = request.cookies.get(TRUSTED_COOKIE)
        if not token or user_id is None:
            return None
        row = db.execute(
            "SELECT id FROM trusted_devices WHERE token_hash = ? AND user_id = ? AND last_used_at > ?",
            (trusted_hash(request, token), user_id, time.time() - TRUSTED_DEVICE_TTL_S),
        ).fetchone()
        return row[0] if row else None

    def trust_device(
        request: Request, response: Response, db: sqlite3.Connection, user_id: int, code_entered: bool = False
    ) -> int:
        """
        Marks the browser as trusted for this account after a complete login. The mark does not log
        anyone in. It gives the browser its own limit for wrong passwords, and after a code it lets
        the browser log in with only the password for 30 days. Returns the id of the device.
        """
        now = time.time()
        db.execute("DELETE FROM trusted_devices WHERE last_used_at <= ?", (now - TRUSTED_DEVICE_TTL_S,))
        token = request.cookies.get(TRUSTED_COOKIE)
        # A browser shared by several accounts keeps one token. A token the server did not issue is replaced
        if not token or db.execute(
            "SELECT 1 FROM trusted_devices WHERE token_hash = ?", (trusted_hash(request, token),)
        ).fetchone() is None:
            token = secrets.token_urlsafe(32)
        line = remote.line_of(request)
        db.execute(
            "INSERT INTO trusted_devices (user_id, token_hash, created_at, last_used_at, code_valid_until, name) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(token_hash, user_id) DO UPDATE SET last_used_at = excluded.last_used_at, "
            "code_valid_until = COALESCE(excluded.code_valid_until, code_valid_until), "
            "name = COALESCE(excluded.name, name)",
            (
                user_id, trusted_hash(request, token), now, now, now + CODE_REMEMBERED_S if code_entered else None,
                f"{line.device.name}, from outside" if line else describe_browser(request.headers.get("user-agent", "")),
            ),
        )
        # No Secure flag at home, for the same reason as the session cookie
        response.set_cookie(
            TRUSTED_COOKIE,
            token,
            max_age=TRUSTED_DEVICE_TTL_S,
            httponly=True,
            secure=line is not None,
            samesite="strict",
            path="/",
        )
        return db.execute(
            "SELECT id FROM trusted_devices WHERE token_hash = ? AND user_id = ?", (trusted_hash(request, token), user_id)
        ).fetchone()[0]

    def reserve_login_attempt(name_hash: str, device_id: int, has_account: bool) -> tuple[float, Optional[float]]:
        """
        Counts a password or code as wrong before it is checked, so many logins sent at once cannot
        pass the limit together. A complete login clears the count, and release_login_attempt takes
        one try back. Returns the time of this try and of the one before it. Refuses, and counts
        nothing, during a wait.
        """
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # Read only now, because a time from before the queue for the database would be older than the
            # newest mistake, look like a clock that was set back, and skip the wait
            now = time.time()
            db.execute("DELETE FROM login_attempts WHERE last_failure_at <= ?", (now - LOGIN_ATTEMPTS_KEPT_S,))
            row = db.execute(
                "SELECT failures, last_failure_at FROM login_attempts WHERE name_hash = ? AND device_id = ?",
                (name_hash, device_id),
            ).fetchone()
            failures = row[0] if row else 0
            if row:
                # A clock that was set back gives a negative time, which must not lengthen the wait
                passed = now - row[1]
                wait = login_wait_s(failures)
                if 0 <= passed < wait:
                    left = wait - passed
                    raise HTTPException(
                        status_code=429,
                        detail=f"Too many wrong tries. Try again in {describe_wait(left)}.",
                        headers={"Retry-After": str(math.ceil(left))},
                    )
            db.execute(
                "INSERT INTO login_attempts (name_hash, device_id, has_account, failures, last_failure_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(name_hash, device_id) DO UPDATE SET "
                "has_account = excluded.has_account, failures = excluded.failures, "
                "last_failure_at = excluded.last_failure_at",
                (name_hash, device_id, int(has_account), failures + 1, now),
            )
            if not has_account:
                db.execute(
                    "DELETE FROM login_attempts WHERE has_account = 0 AND rowid NOT IN "
                    "(SELECT rowid FROM login_attempts WHERE has_account = 0 "
                    "ORDER BY last_failure_at DESC LIMIT ?)",
                    (MAX_UNKNOWN_NAMES,),
                )
        return now, row[1] if row else None

    def release_login_attempt(attempt_key: tuple[str, int], reserved: tuple[float, Optional[float]]) -> None:
        """Takes back one counted try. Earlier wrong tries stay, with the time of the last one."""
        reserved_at, previous_at = reserved
        with connect() as db:
            db.execute(
                "UPDATE login_attempts SET failures = failures - 1, "
                "last_failure_at = CASE WHEN last_failure_at = ? THEN ? ELSE last_failure_at END "
                "WHERE name_hash = ? AND device_id = ? AND failures > 0",
                (reserved_at, reserved_at if previous_at is None else previous_at, *attempt_key),
            )
            db.execute(
                "DELETE FROM login_attempts WHERE name_hash = ? AND device_id = ? AND failures <= 0", attempt_key
            )

    def clear_login_attempts(db: sqlite3.Connection, attempt_key: tuple[str, int]) -> None:
        db.execute("DELETE FROM login_attempts WHERE name_hash = ? AND device_id = ?", attempt_key)
        with login_lock:
            wrong_codes.pop(attempt_key, None)

    def check_password(
        attempt_key: tuple[str, int], password: str, stored: Optional[str]
    ) -> tuple[bool, tuple[float, Optional[float]]]:
        """Counts the try, then checks it. Names without an account are checked against an unused password."""
        # Each trusted device has its own count. All unknown devices share the count stored under 0
        if attempt_key[1]:
            checks = trusted_device_checks
            checks.acquire()
        else:
            # Logins from unknown devices do not queue, because a flood of them would use up the server's threads
            checks = unknown_device_checks
            if not checks.acquire(blocking=False):
                raise HTTPException(
                    status_code=429,
                    detail="The server is busy with other logins. Try again in a moment.",
                    headers={"Retry-After": "1"},
                )
        try:
            reserved = reserve_login_attempt(*attempt_key, has_account=stored is not None)
            return verify_password(password, stored or UNUSED_PASSWORD_HASH) and stored is not None, reserved
        finally:
            checks.release()

    def use_code(db: sqlite3.Connection, user_id: int, code: str) -> Optional[str]:
        """Accepts a code once and tells which kind it was: "app" or "recovery". None means it is wrong."""
        now = time.time()
        row = db.execute(
            "SELECT totp_secret FROM users WHERE id = ? AND totp_confirmed_at IS NOT NULL", (user_id,)
        ).fetchone()
        if row is None:
            return None
        step = matching_totp_step(row[0], code, now)
        if step is not None:
            # A last step far ahead was stored while the clock was wrong, and must not block every new code
            newest = int(now // TOTP_STEP_S) + TOTP_DRIFT_STEPS
            used = db.execute(
                "UPDATE users SET totp_last_step = ? WHERE id = ? "
                "AND (totp_last_step IS NULL OR totp_last_step < ? OR totp_last_step > ?)",
                (step, user_id, step, newest),
            )
            return "app" if used.rowcount == 1 else None
        used = db.execute(
            "UPDATE recovery_codes SET used_at = ? WHERE user_id = ? AND code_hash = ? AND used_at IS NULL",
            (now, user_id, hash_recovery_code(code)),
        )
        return "recovery" if used.rowcount == 1 else None

    def note_wrong_code(attempt_key: tuple[str, int], username: str) -> None:
        """Warns the admins when a right password is followed by several wrong codes."""
        now = time.monotonic()
        with login_lock:
            wrong_codes[attempt_key] = wrong_codes.get(attempt_key, 0) + 1
            name_hash = attempt_key[0]
            due = wrong_codes[attempt_key] >= WRONG_CODES_BEFORE_ALERT and (
                name_hash not in last_code_alert or now - last_code_alert[name_hash] >= WRONG_CODE_ALERT_COOLDOWN_S
            )
            if due:
                last_code_alert[name_hash] = now
        if due:
            record_notification(
                "security",
                "",
                None,
                f"Wrong login codes: {username}",
                f"Someone entered the right password for {username}, but {WRONG_CODES_BEFORE_ALERT} or more wrong codes. "
                "If this was not you, change the password.",
                push=True,
            )

    def recovery_codes_left(db: sqlite3.Connection, user_id: int) -> int:
        return db.execute(
            "SELECT COUNT(*) FROM recovery_codes WHERE user_id = ? AND used_at IS NULL", (user_id,)
        ).fetchone()[0]

    def replace_recovery_codes(db: sqlite3.Connection, user_id: int) -> list[str]:
        codes = [new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
        db.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
        db.executemany(
            "INSERT INTO recovery_codes (user_id, code_hash) VALUES (?, ?)",
            [(user_id, hash_recovery_code(code)) for code in codes],
        )
        return codes

    def remove_second_factor(db: sqlite3.Connection, user_id: int) -> None:
        db.execute(
            "UPDATE users SET totp_secret = NULL, totp_confirmed_at = NULL, totp_last_step = NULL WHERE id = ?",
            (user_id,),
        )
        db.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
        db.execute("UPDATE trusted_devices SET code_valid_until = NULL WHERE user_id = ?", (user_id,))
        db.execute("DELETE FROM fingerprint_keys WHERE user_id = ?", (user_id,))

    def set_password(db: sqlite3.Connection, request: Request, user_id: int, password_hash: str) -> None:
        """
        Whoever knew the old password loses access: the other sessions of the account end and its other
        devices lose their trust. The session and the browser the change is made on keep theirs.
        """
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))
        db.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, session_key_of(request)))
        db.execute(
            "DELETE FROM trusted_devices WHERE user_id = ? AND id IS NOT ?",
            (user_id, find_trusted_device(db, request, user_id)),
        )

    def drop_expired(entries: dict, now: float) -> None:
        for key in [key for key, entry in entries.items() if entry["ends"] <= now]:
            del entries[key]

    def admin_count(db: sqlite3.Connection) -> int:
        return db.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1").fetchone()[0]

    def visible_room_ids(user: dict) -> Optional[set]:
        """Admin users see every room, so None means no limit. Viewers see the rooms of their groups."""
        if user["is_admin"]:
            return None
        with connect() as db:
            rows = db.execute(
                "SELECT DISTINCT gr.room_id FROM viewer_group_members gm "
                "JOIN viewer_group_rooms gr ON gr.group_id = gm.group_id WHERE gm.user_id = ?",
                (user["id"],),
            ).fetchall()
        return {row[0] for row in rows}

    def require_camera_access(user: dict, guard_id: str) -> None:
        """Viewers get the same answer for a camera they cannot see as for one that does not exist."""
        validate_guard_id(guard_id)
        rooms = visible_room_ids(user)
        if rooms is None:
            return
        with connect() as db:
            row = db.execute("SELECT room_id FROM devices WHERE guard_id = ?", (guard_id,)).fetchone()
        if row is None or row[0] not in rooms:
            raise HTTPException(status_code=404, detail="not found")

    def get_quota(db: sqlite3.Connection) -> Optional[int]:
        value = int(get_setting(db, "storage_quota_bytes") or 0)
        # Older versions accepted a limit of 0, which would delete everything
        return value if value > 0 else None

    def enforce_quota() -> None:
        """Deletes the oldest segments until the footage fits the quota."""
        with connect() as db:
            quota = get_quota(db)
            if quota is None:
                return
            total = db.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM segments").fetchone()[0]
            surplus = total - quota
            while surplus > 0:
                rows = db.execute(
                    "SELECT id, path, size_bytes FROM segments WHERE protected = 0 ORDER BY started_at LIMIT 100"
                ).fetchall()
                if not rows:
                    return
                for segment_id, path, size in rows:
                    if surplus <= 0:
                        break
                    db.execute("DELETE FROM segments WHERE id = ?", (segment_id,))
                    Path(path).unlink(missing_ok=True)
                    surplus -= size

    def read_settings(db: sqlite3.Connection) -> dict:
        used = db.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM segments").fetchone()[0]
        gap_raw = get_setting(db, "incident_gap_seconds")
        return {
            "quota_bytes": get_quota(db),
            "used_bytes": used,
            "alert_min_score": float(get_setting(db, "alert_min_score") or DEFAULT_ALERT_SCORE),
            "incident_gap_seconds": int(gap_raw) if gap_raw not in (None, "") else DEFAULT_INCIDENT_GAP_S,
            "alerts_mode": get_setting(db, "alerts_mode") or DEFAULT_ALERTS_MODE,
        }

    with connect() as db:
        # A password saved by an older version becomes the owner's account
        legacy_hash = get_setting(db, "admin_password_hash")
        if legacy_hash is not None and admin_count(db) == 0:
            db.execute(
                "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES ('admin', ?, 1, ?)",
                (legacy_hash, time.time()),
            )
        db.execute("DELETE FROM settings WHERE key = 'admin_password_hash'")
        # Tests can set the password directly. In a real install the owner sets it with the setup code.
        if admin_password is not None and admin_count(db) == 0:
            db.execute(
                "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES ('admin', ?, 1, ?)",
                (hash_password(admin_password), time.time()),
            )
        # Saving any setting used to store the old gap, which joined separate movements. A gap chosen later is kept.
        if get_setting(db, "incident_gap_migrated") is None:
            if get_setting(db, "incident_gap_seconds") == str(OLD_DEFAULT_INCIDENT_GAP_S):
                db.execute("DELETE FROM settings WHERE key = 'incident_gap_seconds'")
            set_setting(db, "incident_gap_migrated", "1")
        # Devices given in tests are paired without a code
        for seeded_id, seeded_token in (guard_tokens or {}).items():
            db.execute(
                "INSERT OR REPLACE INTO devices (guard_id, token_hash, created_at) VALUES (?, ?, ?)",
                (seeded_id, hash_token(seeded_token), time.time()),
            )
        needs_setup = admin_count(db) == 0

    # The setup code is printed at each start until the owner's account exists, so only someone
    # with access to the server's log can take the first setup.
    setup_state = {"code": None}
    if needs_setup:
        setup_state["code"] = secrets.token_urlsafe(9)
        log.warning(
            "No admin account is set yet. Open the viewer and enter this setup code: %s",
            setup_state["code"],
        )

    # Logins that wait for their code, setups that wait for their first code, and sessions that began with
    # a recovery code. They last minutes, so they are kept in memory only
    login_lock = threading.Lock()
    waiting_logins: dict = {}
    waiting_setups: dict = {}
    recovery_logins: dict = {}
    fingerprint_challenges = fingerprint.Challenges()
    wrong_codes: dict = {}
    last_code_alert: dict = {}
    unknown_device_checks = threading.BoundedSemaphore(UNKNOWN_DEVICE_CHECKS)
    trusted_device_checks = threading.BoundedSemaphore(1)
    last_movement_alert: dict = {}
    # When the live view of each camera was last asked for, on the monotonic clock
    live_watched: dict = {}
    # Time ranges with new events or footage, whose clips are prepared before anyone asks
    clip_queue: "queue.Queue[tuple[str, float, float]]" = queue.Queue()

    def send_alert(title: str, message: str, is_security: bool) -> None:
        # The test sender replaces every channel, so tests never reach the network
        if notify is not None:
            send_quietly(notify, title, message)
        else:
            phone_alerts.submit(title, message, is_security)

    def send_backup(title: str, message: str) -> None:
        """The way without the Viewer app, for alerts that no phone can get or has confirmed."""
        with connect() as db:
            bot_token = get_setting(db, "telegram_bot_token") or ""
            chat_id = get_setting(db, "telegram_chat_id") or ""
        if bot_token and chat_id:
            try:
                send_telegram(bot_token, chat_id, f"{title}\n{message}")
            except Exception as error:
                # Only the error type is logged, so the bot token never reaches the log
                log.warning("Could not send the alert to Telegram (%s)", type(error).__name__)

    def record_notification(
        kind: str, guard_id: str, ref_id: Optional[int], title: str, message: str, push: Optional[bool] = None
    ) -> int:
        """
        Records a notification in the same code path as the push, and pushes unless Home mode is on.
        With push=True it is always pushed, and with push=False only recorded. A notification without a camera is shown to admins only.
        """
        with connect() as db:
            home = (get_setting(db, "alerts_mode") or DEFAULT_ALERTS_MODE) == "home"
            muted = int(home if push is None else not push)
            cursor = db.execute(
                "INSERT INTO notifications (created_at, kind, guard_id, ref_id, title, message, muted) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (time.time(), kind, guard_id, ref_id, title, message, muted),
            )
            notif_id = cursor.lastrowid
        if not muted:
            send_alert(title, message, is_security=not guard_id)
        return notif_id

    # What was only half stored when the power failed. The phones send it again
    for unfinished in (*data_dir.glob("snapshots/*.part"), *data_dir.glob("*/*/*.part")):
        unfinished.unlink(missing_ok=True)

    # Only the way into a full disk is told, and not every recording that is refused
    disk_state = {"is_full": False}
    storing_lock = threading.Lock()

    def make_room_for(size: int) -> None:
        """Refuses a recording when the disk is full. The phone keeps it and tries again. Only the storage limit deletes footage."""
        free = shutil.disk_usage(data_dir).free
        is_full = free - size < DISK_RESERVE_BYTES
        with storing_lock:
            is_new = is_full and not disk_state["is_full"]
            # A little room that comes and goes is not told again and again
            if is_full or free > 2 * DISK_RESERVE_BYTES:
                disk_state["is_full"] = is_full
        if is_new:
            record_notification(
                "security", "", None, "The disk is full",
                "New footage waits on the phones, and they have little room for it. Delete footage or set a lower storage limit under Settings, Storage.",
                push=True,
            )
        if is_full:
            raise HTTPException(status_code=507, detail="the disk of the server is full")

    def record_change(admin: dict, title: str, message: str, push: Optional[bool] = None) -> None:
        """Tells all admins what one of them did, so nobody can do it unnoticed with a stolen login."""
        record_notification("security", "", None, title, f"{message} Done by {admin['username']}.", push=push)

    def camera_name(db: sqlite3.Connection, guard_id: str) -> str:
        row = db.execute("SELECT label FROM devices WHERE guard_id = ?", (guard_id,)).fetchone()
        return (row[0] if row else "") or guard_id

    # Offline and online transitions are recorded once each, after a start-up grace period

    grace_until = time.time() + startup_grace_s

    def check_online_transitions() -> None:
        now = time.time()
        if now < grace_until:
            return
        transitions = []
        with connect() as db:
            rows = db.execute(
                "SELECT d.guard_id, d.label, h.last_seen FROM devices d "
                "LEFT JOIN heartbeats h ON h.guard_id = d.guard_id ORDER BY d.guard_id"
            ).fetchall()
            for guard_id, label, last_seen in rows:
                online = last_seen is not None and now - last_seen <= ONLINE_WINDOW_S
                previous = db.execute(
                    "SELECT online FROM camera_online_state WHERE guard_id = ?", (guard_id,)
                ).fetchone()
                if previous is None:
                    # A newly paired camera starts in its current state without a transition
                    db.execute(
                        "INSERT INTO camera_online_state (guard_id, online) VALUES (?, ?)",
                        (guard_id, int(online)),
                    )
                    continue
                if bool(previous[0]) == online:
                    continue
                db.execute(
                    "UPDATE camera_online_state SET online = ? WHERE guard_id = ?",
                    (int(online), guard_id),
                )
                name = label or guard_id
                when = time.strftime("%H:%M:%S", time.localtime(now))
                if online:
                    transitions.append(("online", guard_id, None, f"Camera online: {name}", f"{name} is back online at {when}"))
                else:
                    transitions.append(("offline", guard_id, None, f"Camera offline: {name}", f"{name} went offline at {when}"))
        for kind, guard_id, ref_id, title, message in transitions:
            record_notification(kind, guard_id, ref_id, title, message)

    # Without the pages that describe all requests, which FastAPI otherwise shows to everybody
    app = FastAPI(title="OnlyGuarder server", docs_url=None, redoc_url=None, openapi_url=None)
    page = VIEWER_DIR / "index.html"
    # Read as text, which turns every line break into one character, as the browser does before it counts the checksums
    app.add_middleware(SafeHeaders, rules=page_rules(page.read_text(encoding="utf-8") if page.exists() else ""))
    app.state.setup_code = setup_state["code"]

    @app.exception_handler(RequestValidationError)
    async def refuse_wrong_request(_: Request, error: RequestValidationError):
        """Says what is wrong without sending it back. It may be a password, or something that JSON cannot hold."""
        return JSONResponse({"detail": [{key: each[key] for key in ("type", "loc", "msg")} for each in error.errors()]}, status_code=422)

    @app.exception_handler(OverflowError)
    @app.exception_handler(UnicodeEncodeError)
    async def refuse_unusable_value(request: Request, _: Exception):
        """A number too large for the database, or a text with half a letter. Both fit their type and no real client sends them."""
        log.warning("Refused a value that cannot be stored, at %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "a value in this request cannot be used"}, status_code=422)

    app.state.check_online_transitions = check_online_transitions

    def end_ntfy() -> None:
        """Older versions could also send alerts through ntfy. Says once that this has ended, if nothing is left in its place."""
        with connect() as db:
            if not get_setting(db, "ntfy_url"):
                return
            db.execute("DELETE FROM settings WHERE key = 'ntfy_url'")
            has_backup = guide.is_backup_set(db)
        if not has_backup:
            record_notification(
                "alerts", "", None, "Alerts have no second way",
                "OnlyGuarder no longer uses ntfy, and Telegram is not set up. An alert that no phone confirms is only shown "
                "in the viewer. Open Settings, Alerts, and press Set up Telegram.",
                push=True,
            )

    app.state.end_ntfy = end_ntfy

    def online_watcher() -> None:
        began = time.monotonic()
        while True:
            time.sleep(OFFLINE_CHECK_S)
            if time.monotonic() - began > NTFY_ENDS_AFTER_S:
                try:
                    end_ntfy()
                except Exception:
                    log.exception("Could not end the use of ntfy")
            try:
                check_online_transitions()
            except Exception:
                log.exception("Could not check camera online state")
            try:
                setup_of_introducer.look()
            except Exception:
                log.exception("Could not check the build of the introducer")

    threading.Thread(target=online_watcher, name="camera-online-watcher", daemon=True).start()

    cloud_use = cloud_limits.CloudLimits(
        connect, lambda message: record_notification("cloud", "", None, "Cloud limits", message)
    )

    def outside_is_down() -> None:
        message = "The outside connection has been down for ten minutes."
        if home_alarm.is_used():
            message += " Phones may say that your home is silent, and until it is back they cannot notice a real failure."
        record_notification("outside", "", None, "Outside connection", message)

    outside_connection = outside.OutsideConnection(
        connect,
        outside_is_down,
        allow_local=local_introducer,
        note_usage=cloud_use.note_report,
        # The introducer keeps an alarm only for a phone that it knows, so the list comes first
        on_connected=lambda: (paired_devices.connected(), home_alarm.connected()),
        on_message=lambda message: remote_access.received(message)
        or (paired_devices.received(message), phone_alerts.received(message), home_alarm.received(message)),
        on_lost=lambda: (paired_devices.lost(), home_alarm.lost()),
    )
    # The separate service that line-service.sh registers. The script finds the folder by the same rule
    line_folder = data_dir.absolute().with_name(data_dir.absolute().name + "-line")

    def start_line_service() -> None:
        # Only this exact command is allowed in the sudo rule that the script writes
        subprocess.run(
            ["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", LINE_UNIT], check=True, capture_output=True, timeout=30,
        )

    def line_problem() -> Optional[str]:
        """Why the line service cannot run: "not installed", "loading" or "failed" for its packages, or None."""
        if line_starter is not None:
            return None
        # The script removes the unit when anything about the service is wrong
        if not LINE_UNIT_FILE.is_file() or not os.access(line_folder, os.W_OK):
            return "not installed"
        try:
            state = json.loads(LINE_PACKAGES_STATUS.read_text(encoding="utf-8"))["state"]
        except (OSError, ValueError, KeyError, TypeError):
            return "loading"
        return None if state == "ready" else "failed" if state == "failed" else "loading"

    remote_access = remote.RemoteAccess(
        connect,
        outside_connection.send,
        outside_connection.right_time,
        start_service=line_starter or start_line_service,
        problem=line_problem,
        folder=line_folder,
        warn=lambda message: record_notification("outside", "", None, "Video from outside", message, push=True),
    )
    app.state.remote_access = remote_access

    def live_encoder() -> Optional[list[str]]:
        ffmpeg = shutil.which("ffmpeg")
        return None if ffmpeg is None else [*low_priority(), *live.encoder_command(ffmpeg)]

    live_videos = live.LiveVideos(live_encoder)
    app.state.live_videos = live_videos
    remote_access.line_closed = live_videos.end_of
    paired_devices = pairing.PairedDevices(connect, outside_connection.send, on_change=remote_access.devices_changed)
    phone_alerts = alerts.Alerts(
        connect,
        outside_connection.send,
        can_confirm=lambda: outside_connection.passes_messages() and outside_connection.is_set_up()
        and not cloud_use.must_save(outside_connection.right_time()),
        backup=send_backup,
        warn=lambda title, message: record_notification("alerts", "", None, title, message, push=True),
        right_time=outside_connection.right_time,
    )
    home_alarm = offline_alarm.OfflineAlarm(
        connect,
        phone_alerts,
        outside_connection.send,
        has_alarm=outside_connection.has_alarm,
        can_test=lambda: not cloud_use.must_save(outside_connection.right_time()),
        warn=lambda title, message: record_notification("alerts", "", None, title, message, push=True),
    )

    # The separate service that introducer-service.sh registers. The script finds the file for the code by the same rule
    introducer_code_file = data_dir.absolute().with_name(data_dir.absolute().name + "-introducer") / "code"

    def start_introducer_service(code: str) -> None:
        introducer_code_file.write_text(code + "\n", encoding="ascii")
        # Only this exact command is allowed in the sudo rule that the script writes
        subprocess.run(
            ["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", INTRODUCER_UNIT],
            check=True,
            capture_output=True,
            timeout=30,
        )

    setup_of_introducer = introducer_setup.IntroducerSetup(
        connect,
        outside_connection,
        new_code=new_recovery_code,
        starter=introducer_starter or start_introducer_service,
        # The script removes the unit when anything about the service is wrong
        can_start=lambda: introducer_starter is not None
        or (INTRODUCER_UNIT_FILE.is_file() and os.access(introducer_code_file, os.W_OK)),
        note_change=lambda username, title, message: record_change({"username": username}, title, message, push=True),
        warn=lambda title, message: record_notification("outside", "", None, title, message, push=True),
        build=introducer_build.of_folder(INTRODUCER_FOLDER),
    )
    app.state.introducer_setup = setup_of_introducer
    setup_guide = guide.SetupGuide(connect, outside_connection, phone_alerts, home_alarm, setup_of_introducer.needs_update, remote_access)
    app.state.phone_alerts = phone_alerts
    app.state.home_alarm = home_alarm
    phone_alerts.start()
    app.state.outside_connection = outside_connection
    outside_connection.start_if_set_up()

    # Software update, run by a root service that the web service starts through one sudo rule. The updater works in
    # a folder of its own that this server can only read, because nothing that runs as root may trust files from here

    start_dir = data_dir / "update"
    # update.sh finds it by the same rule
    updater_dir = data_dir.absolute().with_name(data_dir.absolute().name + "-update")

    def from_updater(name: str) -> Path:
        """An updater from before this folder existed wrote everything beside the server's own note."""
        path = updater_dir / name
        return path if path.exists() else start_dir / name

    def read_update_status() -> dict:
        """The newer one of what this server noted at the start and what the updater wrote."""
        found = []
        for folder in (start_dir, updater_dir):
            try:
                status = json.loads((folder / "status.json").read_text(encoding="utf-8"))
                found.append((float(status["updated_at"]), status))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return max(found, key=lambda each: each[0])[1] if found else {"state": "idle", "message": "No update has run yet."}

    def update_source() -> str:
        """Where the next update comes from. The updater reads the same file and knows the same word."""
        try:
            return "main" if (start_dir / "source").read_text(encoding="utf-8").strip() == "main" else "releases"
        except (OSError, ValueError):
            return "releases"

    def is_updating() -> bool:
        current = read_update_status()
        return current.get("state") == "running" and time.time() - current.get("updated_at", 0) < UPDATE_STALE_S

    # An update and a setup of the introducer refuse each other
    maintenance_lock = threading.Lock()

    def write_update_status(state: str, message: str) -> dict:
        start_dir.mkdir(parents=True, exist_ok=True)
        status = {"state": state, "message": message, "updated_at": time.time()}
        partial = start_dir / "status.json.part"
        partial.write_text(json.dumps(status), encoding="utf-8")
        partial.replace(start_dir / "status.json")
        return status

    def start_updater() -> None:
        # Only this exact command is allowed in the sudo rule that the install script writes
        subprocess.run(
            ["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", UPDATE_UNIT],
            check=True,
            capture_output=True,
            timeout=30,
        )

    starter = update_starter if update_starter is not None else start_updater

    # Sessions and login. Owners and viewers use the same login.

    @app.get("/admin")
    def admin_page():
        """The address of an older page. The viewer itself now creates the first account."""
        return RedirectResponse("/")

    def describe_session(user: dict) -> dict:
        return {key: user[key] for key in ("username", "is_admin", "expires_at", "extend_limit", "second_factor", "can_change")}

    def describe_login(username: str, is_admin: bool, expires_at: float, second_factor: bool) -> dict:
        return {
            "ok": True,
            "username": username,
            "is_admin": is_admin,
            "expires_at": expires_at,
            "extend_limit": expires_at - SESSION_TTL_S + SESSION_MAX_S,
            "second_factor": second_factor,
            "can_change": can_change(is_admin, second_factor, verified=True),
        }

    @app.get("/admin/status")
    def admin_status(request: Request):
        with connect() as db:
            configured = admin_count(db) > 0
        user = session_user(request)
        return {
            "configured": configured,
            # The page hides what works only at home
            "outside": remote.line_of(request) is not None,
            "logged_in": user is not None,
            **(describe_session(user) if user else {"username": None, "is_admin": False, "expires_at": None,
                                                  "extend_limit": None, "second_factor": False, "can_change": False}),
        }

    @app.post("/admin/setup")
    def admin_setup(body: SetupRequest, request: Request, response: Response):
        with connect() as db:
            if admin_count(db) > 0:
                raise HTTPException(status_code=409, detail="the admin account is already set up")
        expected = setup_state["code"]
        if expected is None or not hmac.compare_digest(expected, body.setup_code):
            raise HTTPException(status_code=401, detail="wrong setup code")
        with connect() as db:
            try:
                cursor = db.execute(
                    "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 1, ?)",
                    (body.username, hash_password(body.password), time.time()),
                )
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="that username already exists")
            user_id = cursor.lastrowid
            _, expires_at = start_session(request, response, db, user_id, trust_device(request, response, db, user_id))
        setup_state["code"] = None
        app.state.setup_code = None
        return describe_login(body.username, True, expires_at, second_factor=False)

    @app.get("/remote/challenge")
    def get_remote_challenge(request: Request):
        """What a phone outside signs for a login, see remote.py."""
        line = remote.line_of(request)
        if line is None:
            raise HTTPException(status_code=404, detail="not found")
        return {"challenge": line.new_challenge()}

    def check_line_login(line: remote.Line, request: Request, username: Optional[str] = None) -> None:
        """
        Before any password is looked at, the phone itself must have asked. So the line service, which passes the bytes on,
        cannot try passwords. A login with a fingerprint has no name, and compares the account itself.
        """
        headers = (request.headers.get(name, "") for name in ("x-onlyguarder-challenge", "x-onlyguarder-signature"))
        if not line.is_signed(*headers) or not remote_access.still_belongs(line.device):
            raise HTTPException(status_code=401, detail="This phone did not prove that it is paired. Try again.")
        # The same answer for names with and without an account
        if username is not None and username.lower() != line.device.username.lower():
            raise HTTPException(status_code=403, detail=WRONG_ACCOUNT_OUTSIDE)

    @app.post("/login")
    @app.post("/admin/login")
    def login(body: LoginRequest, request: Request, response: Response):
        now = time.time()
        line = remote.line_of(request)
        if line is not None:
            check_line_login(line, request, body.username)
        with connect() as db:
            row = db.execute(
                "SELECT id, username, password_hash, is_admin, totp_confirmed_at FROM users WHERE username = ?",
                (body.username,),
            ).fetchone()
            device_id = find_trusted_device(db, request, row[0] if row else None)
            remembered = device_id is not None and db.execute(
                "SELECT 1 FROM trusted_devices WHERE id = ? AND code_valid_until > ?", (device_id, now)
            ).fetchone() is not None
        # Only the hash of the name is kept, because people sometimes type a password into the name field
        attempt_key = (hash_token(body.username.lower()), device_id or 0)
        matches, reserved = check_password(attempt_key, body.password, row[2] if row else None)
        if not matches:
            raise HTTPException(status_code=401, detail="wrong username or password")
        user_id, username, password_hash, is_admin, second_factor_since = row
        if second_factor_since is not None and not remembered:
            # The right password is not a wrong try, but it does not clear the earlier ones either
            release_login_attempt(attempt_key, reserved)
            login_token = secrets.token_urlsafe(32)
            with login_lock:
                drop_expired(waiting_logins, now)
                waiting_logins[hash_token(login_token)] = {
                    "user_id": user_id,
                    "password_hash": password_hash,
                    "attempt_key": attempt_key,
                    # The code must come the same way, because only the first step asks for the proof of a phone outside
                    "phone": line and line.device.id,
                    "ends": now + LOGIN_SECOND_STEP_S,
                }
            return {"code_required": True, "login_token": login_token}
        with connect() as db:
            clear_login_attempts(db, attempt_key)
            device_id = trust_device(request, response, db, user_id)
            _, expires_at = start_session(
                request, response, db, user_id, device_id, fully_checked=second_factor_since is None
            )
        return describe_login(username, bool(is_admin), expires_at, second_factor_since is not None)

    @app.post("/login/code")
    def login_code(body: LoginCodeRequest, request: Request, response: Response):
        """The second step of a login: a code from the authenticator app, or a recovery code."""
        now = time.time()
        waiting_key = hash_token(body.login_token)
        with login_lock:
            drop_expired(waiting_logins, now)
            waiting = waiting_logins.get(waiting_key)
        start_again = HTTPException(status_code=410, detail="This login took too long. Enter your password again.")
        line = remote.line_of(request)
        if waiting is None or waiting["phone"] != (line and line.device.id):
            raise start_again
        user_id, attempt_key = waiting["user_id"], waiting["attempt_key"]
        reserved = reserve_login_attempt(*attempt_key, has_account=True)
        kind = None
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT username, is_admin FROM users "
                "WHERE id = ? AND password_hash = ? AND totp_confirmed_at IS NOT NULL",
                (user_id, waiting["password_hash"]),
            ).fetchone()
            if row is not None:
                kind = use_code(db, user_id, body.code)
            if kind is not None:
                clear_login_attempts(db, attempt_key)
                device_id = trust_device(request, response, db, user_id, code_entered=True)
                session_key, expires_at = start_session(request, response, db, user_id, device_id)
                codes_left = recovery_codes_left(db, user_id)
        if row is None:
            # The password or the second factor was changed in the meantime
            release_login_attempt(attempt_key, reserved)
            with login_lock:
                waiting_logins.pop(waiting_key, None)
            raise start_again
        if kind is None:
            note_wrong_code(attempt_key, row[0])
            raise HTTPException(status_code=401, detail=wrong_code_text(now))
        with login_lock:
            waiting_logins.pop(waiting_key, None)
            if kind == "recovery":
                drop_expired(recovery_logins, now)
                recovery_logins[session_key] = {"ends": now + RECOVERY_LOGIN_SETUP_S}
        if line is not None:
            record_notification(
                "security", "", None, "Login from outside",
                f"{row[0]} logged in from outside with \"{line.device.name}\" and a code. "
                "If this was not expected, remove this phone in the settings and change the password.",
                push=True,
            )
        return {
            **describe_login(row[0], bool(row[1]), expires_at, second_factor=True),
            "used_recovery_code": kind == "recovery",
            "recovery_codes_left": codes_left,
        }

    @app.get("/login/fingerprint")
    def get_fingerprint_challenge():
        return {"challenge": fingerprint_challenges.new()}

    def check_fingerprint(name: str, body: FingerprintProof) -> None:
        if not fingerprint_challenges.take(body.challenge):
            raise HTTPException(status_code=410, detail="This took too long. Try again.")
        if not fingerprint.is_signed(name, own_public_key(), body.key, body.challenge, body.signature):
            raise HTTPException(status_code=401, detail="This fingerprint login is not valid. Log in with your password.")

    @app.post("/login/fingerprint")
    def login_with_fingerprint(body: FingerprintProof, request: Request, response: Response):
        """
        Needs no limit for wrong tries, because a signature cannot be guessed. Unlike a password and a code, it allows no
        sensitive changes, and it does not clear the count of wrong passwords.
        """
        line = remote.line_of(request)
        if line is not None:
            check_line_login(line, request)
        check_fingerprint("login", body)
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT f.id, f.trusted_device_id, u.id, u.username, u.is_admin, u.totp_confirmed_at "
                "FROM fingerprint_keys f JOIN users u ON u.id = f.user_id WHERE f.public_key = ?",
                (body.key,),
            ).fetchone()
            # Only this answer makes the app forget its key
            if row is None:
                raise HTTPException(
                    status_code=404, detail="The fingerprint login of this phone has ended. Log in with your password, and turn it on again."
                )
            if line is not None and line.device.user_id != row[2]:
                raise HTTPException(status_code=403, detail=WRONG_ACCOUNT_OUTSIDE)
            key_id, home_device_id, user_id, username, is_admin, second_factor_since = row
            is_new = find_trusted_device(db, request, user_id) is None
            device_id = trust_device(request, response, db, user_id)
            if line is None and device_id != home_device_id:
                # The app lost its mark. The key goes on with the new one
                db.execute("DELETE FROM fingerprint_keys WHERE trusted_device_id = ?", (device_id,))
                db.execute("UPDATE fingerprint_keys SET trusted_device_id = ? WHERE id = ?", (device_id, key_id))
            # Somebody who is always away would otherwise lose the entry at home, and the key with it
            db.execute("UPDATE trusted_devices SET last_used_at = ? WHERE id = ?", (time.time(), home_device_id))
            _, expires_at = start_session(request, response, db, user_id, device_id, fully_checked=False)
        if line is not None and is_new:
            record_notification(
                "security", "", None, "Login from outside",
                f"{username} logged in from outside with \"{line.device.name}\" and a fingerprint. "
                "If this was not expected, remove this phone in the settings and change the password.",
                push=True,
            )
        return describe_login(username, bool(is_admin), expires_at, second_factor_since is not None)

    @app.post("/login/recover")
    def recover_admin(body: RecoveryRequest, request: Request, response: Response):
        """
        Sets a new password with a code from the recovery command on the server, and removes the second
        factor, which may be lost too. Wrong codes need no limit, because a code is too long to guess in
        the minutes it works.
        """
        now = time.time()
        code_hash = hash_recovery_code(body.code)
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT u.id, u.username FROM admin_recovery r JOIN users u ON u.id = r.user_id "
                "WHERE r.code_hash = ? AND r.expires_at > ? AND u.username = ? AND u.is_admin = 1",
                (code_hash, now, body.username),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=401, detail="Wrong account name, or the code is wrong or too old.")
            user_id, username = row
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.password), user_id))
            # Whoever used the account before has to log in again, and earlier mistakes no longer count
            db.execute("DELETE FROM admin_recovery WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM trusted_devices WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM paired_devices WHERE user_id = ?", (user_id,))
            remove_second_factor(db, user_id)
            db.execute("DELETE FROM login_attempts WHERE name_hash = ?", (hash_token(username.lower()),))
            _, expires_at = start_session(request, response, db, user_id, trust_device(request, response, db, user_id))
        paired_devices.send_list()
        log.warning("The admin account %s got a new password with a code from the recovery command.", username)
        return describe_login(username, True, expires_at, second_factor=False)

    @app.post("/logout")
    @app.post("/admin/logout")
    def logout(request: Request, response: Response):
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            with connect() as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"ok": True}

    @app.post("/session/extend")
    def extend_session(request: Request, response: Response, user: dict = Depends(require_session)):
        token = request.cookies.get(SESSION_COOKIE)
        now = time.time()
        expires_at = min(now + SESSION_TTL_S, user["extend_limit"])
        if expires_at <= user["expires_at"]:
            raise HTTPException(status_code=409, detail="This login cannot be extended any more. Log in again.")
        with connect() as db:
            db.execute(
                "UPDATE sessions SET expires_at = ? WHERE token_hash = ?",
                (expires_at, hash_token(token)),
            )
        set_session_cookie(request, response, token, math.ceil(expires_at - now))
        return {"expires_at": expires_at, "extend_limit": user["extend_limit"], "session_seconds": SESSION_TTL_S}

    # The account of the person who is logged in: recent check, password, devices and second factor

    def session_key_of(request: Request) -> str:
        return hash_token(request.cookies.get(SESSION_COOKIE, ""))

    def code_needed(request: Request, user: dict) -> bool:
        """A code is needed to change a second factor, except shortly after a login with a recovery code."""
        if not user["second_factor"]:
            return False
        with login_lock:
            drop_expired(recovery_logins, time.time())
            return session_key_of(request) not in recovery_logins

    def prove_identity(request: Request, user: dict, body: IdentityProof | RemoteAccessSwitch, needs_code: bool) -> None:
        """Asks for the password again, and for a code. Mistakes count like those at the login."""
        with connect() as db:
            stored = db.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()[0]
            device_id = find_trusted_device(db, request, user["id"])
        attempt_key = (hash_token(user["username"].lower()), device_id or 0)
        matches, reserved = check_password(attempt_key, body.password, stored)
        if not matches:
            raise HTTPException(status_code=403, detail="Wrong password.")
        if needs_code and not (body.code or "").strip():
            release_login_attempt(attempt_key, reserved)
            raise HTTPException(status_code=403, detail="Enter a code from your authenticator app or a recovery code.")
        with connect() as db:
            accepted = not needs_code or use_code(db, user["id"], body.code) is not None
            if accepted:
                clear_login_attempts(db, attempt_key)
        if not accepted:
            note_wrong_code(attempt_key, user["username"])
            raise HTTPException(status_code=403, detail=wrong_code_text(time.time()))

    @app.post("/me/check")
    def check_again(body: IdentityProof, request: Request, user: dict = Depends(require_session)):
        """Allows sensitive changes in this session for the next ten minutes."""
        prove_identity(request, user, body, needs_code=user["second_factor"])
        with connect() as db:
            kept = db.execute(
                "UPDATE sessions SET verified_at = ? WHERE token_hash = ?", (time.time(), session_key_of(request))
            )
            if kept.rowcount == 0:
                raise HTTPException(status_code=401, detail="log in to continue")
        return {"ok": True}

    @app.put("/me/password")
    def change_own_password(body: NewPassword, request: Request, user: dict = Depends(require_recent_check)):
        password_hash = hash_password(body.password)
        with connect() as db:
            set_password(db, request, user["id"], password_hash)
        return {"ok": True}

    def current_device(db: sqlite3.Connection, request: Request, user: dict) -> Optional[int]:
        """Sessions from an older version do not know their device, so the browser's own mark is used."""
        return user["device_id"] or find_trusted_device(db, request, user["id"])

    @app.get("/me/devices")
    def list_own_devices(request: Request, user: dict = Depends(require_session)):
        now = time.time()
        with connect() as db:
            here = current_device(db, request, user)
            rows = db.execute(
                "SELECT d.id, d.name, d.created_at, d.last_used_at, EXISTS (SELECT 1 FROM sessions s "
                "WHERE s.trusted_device_id = d.id AND s.expires_at > ?), "
                "EXISTS (SELECT 1 FROM fingerprint_keys f WHERE f.trusted_device_id = d.id) FROM trusted_devices d "
                "WHERE d.user_id = ? AND d.last_used_at > ? ORDER BY d.id IS ? DESC, d.last_used_at DESC",
                (now, user["id"], now - TRUSTED_DEVICE_TTL_S, here),
            ).fetchall()
        return [
            {
                "id": row[0],
                "name": row[1],
                "first_used_at": row[2],
                "last_used_at": row[3],
                "logged_in": bool(row[4]) or row[0] == here,
                "current": row[0] == here,
                "fingerprint": bool(row[5]),
            }
            for row in rows
        ]

    @app.delete("/me/devices/{device_id}")
    def remove_own_device(
        device_id: int, request: Request, response: Response, user: dict = Depends(require_recent_check)
    ):
        session_key = session_key_of(request)
        with connect() as db:
            is_current = device_id == current_device(db, request, user)
            removed = db.execute(
                "DELETE FROM trusted_devices WHERE id = ? AND user_id = ?", (device_id, user["id"])
            )
            if removed.rowcount == 0:
                raise HTTPException(status_code=404, detail="unknown device")
            # A session without a known device could belong to the removed one, so it ends too
            db.execute(
                "DELETE FROM sessions WHERE user_id = ? AND token_hash != ? "
                "AND (trusted_device_id = ? OR trusted_device_id IS NULL)",
                (user["id"], session_key, device_id),
            )
            if is_current:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (session_key,))
        if is_current:
            response.delete_cookie(SESSION_COOKIE, path="/")
        return {"removed": device_id, "logged_out": is_current}

    # The login with a fingerprint on the device of this session, see fingerprint.py

    @app.post("/me/fingerprint/challenge", dependencies=[Depends(require_recent_check)])
    def begin_fingerprint():
        """Asks for the password and a code before the phone asks for the finger."""
        return {"challenge": fingerprint_challenges.new()}

    @app.put("/me/fingerprint")
    def add_fingerprint(body: FingerprintProof, request: Request, user: dict = Depends(require_recent_check)):
        check_fingerprint("add", body)
        with connect() as db:
            device_id = current_device(db, request, user)
            if device_id is None:
                raise HTTPException(status_code=409, detail="Log out and log in again, and then turn this on.")
            db.execute("DELETE FROM fingerprint_keys WHERE trusted_device_id = ?", (device_id,))
            try:
                db.execute(
                    "INSERT INTO fingerprint_keys (user_id, trusted_device_id, public_key, created_at) VALUES (?, ?, ?, ?)",
                    (user["id"], device_id, body.key, time.time()),
                )
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="This key is already in use. Try again.")
            name = db.execute("SELECT name FROM trusted_devices WHERE id = ?", (device_id,)).fetchone()[0]
        record_change(user, "Fingerprint login", f"It was turned on for \"{name or 'an unknown device'}\".", push=True)
        return {"ok": True}

    @app.delete("/me/fingerprint")
    def remove_fingerprint(request: Request, user: dict = Depends(require_session)):
        with connect() as db:
            db.execute("DELETE FROM fingerprint_keys WHERE trusted_device_id = ?", (current_device(db, request, user),))
        return {"ok": True}

    # Paired devices. Only admins pair them, for any account. A code belongs to the session that made it, and
    # only that session can add the device

    def pairing_owner(request: Request, user: dict) -> tuple:
        return user["id"], session_key_of(request)

    def removed_paired_device(user_id: int, device_id: int) -> dict:
        if not paired_devices.remove(user_id, device_id):
            raise HTTPException(status_code=404, detail="unknown device")
        return {"removed": device_id}

    @app.get("/me/paired-devices")
    def list_paired_devices(user: dict = Depends(require_session)):
        return paired_devices.of_user(user["id"])

    @app.put("/me/paired-devices/{device_id}")
    def rename_paired_device(device_id: int, body: DeviceName, user: dict = Depends(require_session)):
        name = pairing.clean_name(body.name)
        if not name:
            raise HTTPException(status_code=422, detail="Enter a name.")
        if not paired_devices.rename(user["id"], device_id, name):
            raise HTTPException(status_code=404, detail="unknown device")
        return {"id": device_id, "name": name}

    @app.post("/me/paired-devices/{device_id}/test-alert")
    def send_test_alert(device_id: int, user: dict = Depends(require_session)):
        try:
            found = phone_alerts.try_out(user["id"], device_id)
        except alerts.Refused as reason:
            raise HTTPException(status_code=409, detail=str(reason))
        if not found:
            raise HTTPException(status_code=404, detail="unknown device")
        return {"ok": True}

    @app.delete("/me/paired-devices/{device_id}")
    def remove_paired_device(device_id: int, user: dict = Depends(require_recent_check)):
        return removed_paired_device(user["id"], device_id)

    @app.post("/admin/pairings", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def begin_pairing(request: Request, body: Optional[NewPairing] = None, admin: dict = Depends(require_admin)):
        if not pairing.is_at_home(request.client.host if request.client else ""):
            raise HTTPException(
                status_code=409, detail="Pair devices at home. This connection does not come from your home network, for example because it uses Tailscale."
            )
        # The new device keeps the address of this browser as the address of the home
        if not pairing.works_for_others(request.url.hostname or ""):
            raise HTTPException(
                status_code=409, detail="Open the viewer with the address that other devices at home use, for example http://192.168.1.50:8000, and try again."
            )
        user_id = admin["id"] if body is None or body.user_id is None else body.user_id
        with connect() as db:
            account = db.execute("SELECT totp_confirmed_at FROM users WHERE id = ?", (user_id,)).fetchone()
        if account is None:
            raise HTTPException(status_code=404, detail="unknown user")
        if account[0] is None:
            raise HTTPException(
                status_code=409,
                detail="Set up your second factor first. Every paired device needs it."
                if user_id == admin["id"]
                else "This account has no second factor yet, and every paired device needs it. Its owner sets it up in Settings, Security.",
            )
        own_public_key()
        with connect() as db:
            host = outside.saved_host(db)
        if host is None:
            raise HTTPException(status_code=409, detail="The outside connection is not set up yet. An admin can do this in the settings.")
        knows_devices = outside_connection.knows_devices()
        if knows_devices is None:
            raise HTTPException(status_code=409, detail="There is no outside connection at the moment. Try again in a minute.")
        if not knows_devices:
            raise HTTPException(
                status_code=409, detail="Your introducer is too old for paired devices. Run the setup of the outside connection again."
            )
        if cloud_use.must_save(outside_connection.right_time()):
            raise HTTPException(
                status_code=409, detail="Today's free allowance at Cloudflare is almost used up. Pair the device after midnight UTC."
            )
        try:
            return paired_devices.begin(pairing_owner(request, admin), user_id, host, str(request.base_url).rstrip("/"))
        except pairing.Refused as reason:
            raise HTTPException(status_code=409, detail=str(reason))

    @app.get("/admin/pairings/{pairing_id}", dependencies=[Depends(require_admin)])
    def get_pairing(pairing_id: str, request: Request, admin: dict = Depends(require_admin)):
        found = paired_devices.describe(pairing_owner(request, admin), pairing_id)
        if found is None:
            raise HTTPException(status_code=404, detail="This code has ended. Make a new one.")
        return found

    @app.post("/admin/pairings/{pairing_id}/add", dependencies=[Depends(require_admin)])
    def add_paired_device(pairing_id: str, request: Request, admin: dict = Depends(require_admin)):
        try:
            added = paired_devices.add(pairing_owner(request, admin), pairing_id)
        except pairing.Refused as reason:
            raise HTTPException(status_code=409, detail=str(reason))
        record_change(admin, "New paired device", f"\"{added['name']}\" was paired with the account {added['username']}.", push=True)
        return added

    @app.delete("/admin/pairings/{pairing_id}", dependencies=[Depends(require_admin)])
    def stop_pairing(pairing_id: str, request: Request, admin: dict = Depends(require_admin)):
        paired_devices.stop(pairing_owner(request, admin), pairing_id)
        return {"ok": True}

    @app.get("/me/second-factor")
    def get_second_factor(request: Request, user: dict = Depends(require_session)):
        with connect() as db:
            since = db.execute("SELECT totp_confirmed_at FROM users WHERE id = ?", (user["id"],)).fetchone()[0]
            left = recovery_codes_left(db, user["id"])
        return {
            "enabled": since is not None,
            "since": since,
            "recovery_codes_left": left,
            "setup_needs_code": code_needed(request, user),
        }

    @app.post("/me/second-factor/setup")
    def begin_second_factor(body: IdentityProof, request: Request, user: dict = Depends(require_session)):
        """Creates a key for the authenticator app. An earlier one keeps working until the new one is confirmed."""
        prove_identity(request, user, body, code_needed(request, user))
        secret = base64.b32encode(secrets.token_bytes(TOTP_SECRET_BYTES)).decode("ascii")
        now = time.time()
        with login_lock:
            drop_expired(waiting_setups, now)
            waiting_setups[session_key_of(request)] = {"secret": secret, "ends": now + SECOND_FACTOR_SETUP_S}
        return {
            "secret": secret,
            "uri": f"otpauth://totp/OnlyGuarder:{quote(user['username'])}?secret={secret}&issuer=OnlyGuarder",
        }

    @app.post("/me/second-factor/confirm")
    def confirm_second_factor(
        body: SecondFactorCode, request: Request, response: Response, user: dict = Depends(require_session)
    ):
        """Switches the second factor on after the first right code, and shows the recovery codes once."""
        now = time.time()
        session_key = session_key_of(request)
        with login_lock:
            drop_expired(waiting_setups, now)
            waiting = waiting_setups.get(session_key)
        if waiting is None:
            raise HTTPException(status_code=410, detail="This setup took too long. Start it again.")
        step = matching_totp_step(waiting["secret"], body.code, now)
        if step is None:
            raise HTTPException(status_code=403, detail=wrong_code_text(now))
        with login_lock:
            # Two requests sent together must not both switch it on
            if waiting_setups.get(session_key) is not waiting:
                raise HTTPException(status_code=410, detail="This setup is already finished.")
            del waiting_setups[session_key]
            recovery_logins.pop(session_key, None)
        with connect() as db:
            # A session ended in the meantime, for example by a new password, must not change anything
            kept = db.execute("UPDATE sessions SET verified_at = ? WHERE token_hash = ?", (now, session_key))
            if kept.rowcount == 0:
                raise HTTPException(status_code=401, detail="log in to continue")
            remove_second_factor(db, user["id"])
            db.execute(
                "UPDATE users SET totp_secret = ?, totp_confirmed_at = ?, totp_last_step = ? WHERE id = ?",
                (waiting["secret"], now, step, user["id"]),
            )
            codes = replace_recovery_codes(db, user["id"])
            # The other sessions never asked for this second factor, so they end
            db.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user["id"], session_key))
            device_id = trust_device(request, response, db, user["id"], code_entered=True)
            db.execute("UPDATE sessions SET trusted_device_id = ? WHERE token_hash = ?", (device_id, session_key))
        return {"recovery_codes": codes}

    @app.post("/me/second-factor/recovery-codes")
    def renew_recovery_codes(user: dict = Depends(require_recent_check)):
        if not user["second_factor"]:
            raise HTTPException(status_code=409, detail="Set up the second factor first.")
        with connect() as db:
            return {"recovery_codes": replace_recovery_codes(db, user["id"])}

    @app.post("/me/second-factor/off")
    def switch_off_second_factor(body: IdentityProof, request: Request, user: dict = Depends(require_session)):
        if user["is_admin"]:
            raise HTTPException(status_code=409, detail="Admins need a second factor. You can replace it instead.")
        if not user["second_factor"]:
            raise HTTPException(status_code=409, detail="The second factor is already off.")
        prove_identity(request, user, body, needs_code=True)
        with connect() as db:
            remove_second_factor(db, user["id"])
            # Every paired device needs the second factor. Replacing it does not come this way
            db.execute("DELETE FROM paired_devices WHERE user_id = ?", (user["id"],))
        paired_devices.send_list()
        return {"ok": True}

    # Admin settings, guards and rooms

    @app.get("/admin/settings", dependencies=[Depends(require_admin)])
    def get_admin_settings():
        with connect() as db:
            return read_settings(db)

    @app.put("/admin/settings", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def put_admin_settings(body: AdminSettings, admin: dict = Depends(require_admin)):
        if body.quota_bytes is not None and body.quota_bytes < MIN_QUOTA_BYTES:
            raise HTTPException(status_code=422, detail="The storage limit must be at least 1 GB. A smaller one would delete almost everything.")
        with connect() as db:
            before = read_settings(db)
        changes_alerts = body.alert_min_score != before["alert_min_score"]
        changes = {
            "the storage limit": body.quota_bytes != before["quota_bytes"],
            "the incident gap": body.incident_gap_seconds not in (None, before["incident_gap_seconds"]),
            "the motion score for alerts": changes_alerts,
        }
        changed = [name for name, is_new in changes.items() if is_new]
        if changed:
            record_change(admin, "Settings changed", f"Changed: {', '.join(changed)}.", push=True if changes_alerts else None)
        with connect() as db:
            set_setting(db, "storage_quota_bytes", "" if body.quota_bytes is None else str(body.quota_bytes))
            set_setting(db, "alert_min_score", str(body.alert_min_score))
            if body.incident_gap_seconds is not None:
                set_setting(db, "incident_gap_seconds", str(body.incident_gap_seconds))
        enforce_quota()
        with connect() as db:
            return read_settings(db)

    # Telegram, the second way for alerts

    telegram_way = telegram.Telegram(
        connect,
        note_change=lambda username, title, message: record_change({"username": username}, title, message, push=True),
        send=lambda *values: send_telegram(*values),
    )

    def telegram_step(action: Callable, *values: object) -> dict:
        setup_step(action, *values)
        return telegram_way.describe()

    @app.get("/admin/telegram", dependencies=[Depends(require_admin)])
    def get_telegram():
        return telegram_way.describe()

    @app.post("/admin/telegram/setup", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def start_telegram_setup(body: TelegramToken):
        return telegram_step(telegram_way.start, body.token)

    @app.post("/admin/telegram/setup/look")
    def look_for_telegram_chat(admin: dict = Depends(require_admin)):
        return telegram_step(telegram_way.look, admin["username"])

    @app.delete("/admin/telegram/setup", dependencies=[Depends(require_admin)])
    def stop_telegram_setup():
        return telegram_step(telegram_way.stop)

    @app.post("/admin/telegram/test", dependencies=[Depends(require_admin)])
    def test_telegram():
        return telegram_step(telegram_way.test)

    @app.delete("/admin/telegram", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def remove_telegram(admin: dict = Depends(require_admin)):
        return telegram_step(telegram_way.remove, admin["username"])

    # The outside connection. The setup tool has no login, only the code that an admin reads to it

    def own_public_key() -> str:
        try:
            with connect() as db:
                return keys.public_key_text(keys.server_key(db))
        except ImportError:
            raise HTTPException(
                status_code=503, detail="A Python package is missing on the server. Update the server to install it."
            )
        except ValueError:
            raise HTTPException(status_code=503, detail="The server's own key cannot be read.")

    def setup_step(action: Callable, *values: object) -> object:
        try:
            return action(*values)
        except (introducer_setup.Refused, telegram.Refused) as reason:
            raise HTTPException(status_code=reason.status, detail=str(reason))

    def address_of(request: Request) -> str:
        return request.client.host if request.client else ""

    @app.get("/admin/outside", dependencies=[Depends(require_admin)])
    def get_outside():
        # An introducer from before the alerts still works, but phones cannot answer through it
        is_old = outside_connection.connection is not None and not outside_connection.passes_messages()
        return {
            **outside_connection.describe(),
            "is_old": is_old,
            "needs_update": setup_of_introducer.needs_update(),
            "can_set_up": setup_of_introducer.can_start(),
            "setup": setup_of_introducer.describe(),
        }

    @app.post("/admin/outside/setup", status_code=202, dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def start_outside_setup(admin: dict = Depends(require_admin)):
        own_public_key()
        with maintenance_lock:
            if is_updating():
                raise HTTPException(status_code=409, detail="The server is being updated. Try again when that has ended.")
            try:
                setup_step(setup_of_introducer.start, admin["username"])
            except (OSError, subprocess.SubprocessError):
                log.exception("Could not start the setup of the introducer")
                raise HTTPException(status_code=500, detail="The setup could not be started. Use the way from a computer.")
        return get_outside()

    @app.post("/admin/outside/setup/answer", dependencies=[Depends(require_admin)])
    def answer_outside_setup(body: OutsideSetupAnswer):
        setup_step(setup_of_introducer.choose, body.step, body.account)
        return get_outside()

    @app.delete("/admin/outside/setup", dependencies=[Depends(require_admin)])
    def stop_outside_setup():
        setup_step(setup_of_introducer.stop)
        return get_outside()

    # An admin without a second factor sees only the first step
    @app.get("/admin/guide")
    def get_guide(admin: dict = Depends(require_admin_account)):
        return setup_guide.describe(admin)

    @app.get("/admin/cloud-limits", dependencies=[Depends(require_admin)])
    def get_cloud_limits():
        return {"state": outside_connection.describe()["state"], **cloud_use.describe(outside_connection.right_time())}

    @app.post("/admin/outside/code", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def create_outside_code(admin: dict = Depends(require_admin)):
        # A server that cannot make its key says so now, and not in the middle of the setup
        own_public_key()
        return {"code": setup_step(setup_of_introducer.make_code, admin["username"]), "expires_in_seconds": introducer_setup.CODE_S}

    @app.delete("/admin/outside", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def disconnect_outside(admin: dict = Depends(require_admin)):
        setup_step(setup_of_introducer.forget)
        with connect() as db:
            was_set_up = outside.saved_host(db) is not None
        with connect() as db:
            outside.forget_host(db)
        # Otherwise the introducer would take the goodbye for a silence
        was_told = home_alarm.turn_off()
        outside_connection.address_changed()
        if was_set_up:
            # This also ends the offline alarm. Told after the end, because no phone can confirm the alert any more
            record_change(admin, "Outside connection off", "No phone is told any more when your home goes silent.", push=True)
        return {"ok": True, "alarm_stays": not was_told}

    @app.get("/admin/remote", dependencies=[Depends(require_admin)])
    def get_remote_access():
        return remote_access.describe()

    @app.put("/admin/remote")
    def put_remote_access(body: RemoteAccessSwitch, request: Request, admin: dict = Depends(require_admin)):
        if not pairing.is_at_home(address_of(request)):
            raise HTTPException(
                status_code=409,
                detail="Change this at home. This connection does not come from your home network, for example because it uses Tailscale.",
            )
        problem = line_problem()
        if body.is_on and problem is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "not installed": "The service for this is not installed. Update the server.",
                    "loading": "The server is still loading what it needs for this. Try again in a few minutes.",
                    "failed": "The server could not load what it needs for this. It tries again every ten minutes.",
                }[problem],
            )
        prove_identity(request, admin, body, needs_code=admin["second_factor"])
        if remote_access.switch(body.is_on):
            title, message = (
                ("Video from outside on", "Paired phones can now connect to your home from outside, with the password and a code.")
                if body.is_on
                else ("Video from outside off", "No phone can connect to your home from outside any more. It can be turned on again only at home.")
            )
            record_change(admin, title, message, push=True)
        return remote_access.describe()

    @app.get("/admin/offline-alarm", dependencies=[Depends(require_admin)])
    def get_offline_alarm():
        return home_alarm.describe()

    @app.put("/admin/offline-alarm", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def put_offline_alarm(body: OfflineAlarmSettings, admin: dict = Depends(require_admin)):
        if body.wait_minutes != home_alarm.describe()["wait_minutes"]:
            record_change(admin, "Offline alarm changed", f"It now goes out after {body.wait_minutes} minutes of silence.", push=True)
            home_alarm.save_wait(body.wait_minutes)
        return home_alarm.describe()

    @app.post("/admin/offline-alarm/pause", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def pause_offline_alarm(body: OfflineAlarmPause, admin: dict = Depends(require_admin)):
        try:
            home_alarm.need_introducer()
        except alerts.Refused as reason:
            raise HTTPException(status_code=409, detail=str(reason))
        if body.hours:
            until = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + body.hours * 3600))
            # Always pushed, so nobody can switch the alarm off unnoticed
            record_change(admin, "Offline alarm paused", f"Until {until}, no phone is told when your home goes silent.", push=True)
        elif home_alarm.describe()["paused_until"]:
            record_change(admin, "Offline alarm resumed", "It is watching your home again.", push=True)
        home_alarm.pause(body.hours, admin["username"])
        return home_alarm.describe()

    @app.post("/admin/offline-alarm/test", dependencies=[Depends(require_admin)])
    def test_offline_alarm():
        try:
            home_alarm.try_out()
        except alerts.Refused as reason:
            raise HTTPException(status_code=409, detail=str(reason))
        return home_alarm.describe()

    @app.post("/outside/begin")
    def begin_outside_setup(body: OutsideSetupStart, request: Request):
        # The code is too long to be guessed, so wrong tries are not counted
        ticket = setup_step(setup_of_introducer.begin, body.code, address_of(request))
        public_key = own_public_key()
        with connect() as db:
            host = outside.saved_host(db)
        # The present address lets a repeated setup update the same introducer
        return {"public_key": public_key, "ticket": ticket, "host": host}

    @app.post("/outside/progress")
    def note_outside_progress(body: dict, request: Request):
        return setup_step(setup_of_introducer.progress, body, address_of(request))

    @app.post("/outside/finish")
    def finish_outside_setup(body: OutsideSetupEnd, request: Request):
        setup_step(setup_of_introducer.finish, body.ticket, body.host, address_of(request))
        return {"ok": True}

    @app.put("/admin/alerts-mode", dependencies=[Depends(require_admin)])
    def put_alerts_mode(body: AlertsModeRequest, request: Request, admin: dict = Depends(require_admin)):
        # Somebody with a stolen phone must not be able to silence the alerts
        if body.mode == "home" and remote.line_of(request) is not None:
            require_recent_check(admin)
        with connect() as db:
            before = get_setting(db, "alerts_mode") or DEFAULT_ALERTS_MODE
            set_setting(db, "alerts_mode", body.mode)
        if body.mode != before:
            record_change(admin, f"Alerts: {body.mode.capitalize()}", f"The alerts were switched to {body.mode.capitalize()}.", push=False)
        return {"alerts_mode": body.mode}

    @app.get("/admin/guards", dependencies=[Depends(require_admin)])
    def list_guards():
        with connect() as db:
            rows = db.execute(
                "SELECT d.guard_id, h.last_seen, h.battery, h.queue_size, h.recording, h.moving, "
                "d.motion_sensitivity, "
                "(SELECT MAX(m.started_at) FROM movements m WHERE m.guard_id = d.guard_id) AS last_movement, "
                "d.label, d.room_id, (SELECT r.name FROM rooms r WHERE r.id = d.room_id) AS room_name, "
                "d.general_view "
                "FROM devices d LEFT JOIN heartbeats h ON h.guard_id = d.guard_id ORDER BY d.guard_id"
            ).fetchall()
        return [
            {
                "guard_id": r[0],
                "last_seen": r[1],
                "battery": r[2],
                "queue_size": r[3],
                "recording": None if r[4] is None else bool(r[4]),
                "moving": None if r[5] is None else bool(r[5]),
                "motion_sensitivity": r[6],
                "last_movement": r[7],
                "label": r[8],
                "room_id": r[9],
                "room_name": r[10],
                "general_view": bool(r[11]),
            }
            for r in rows
        ]

    @app.put("/admin/guards/{guard_id}/sensitivity", dependencies=[Depends(require_admin)])
    def admin_sensitivity(guard_id: str, body: SensitivityRequest):
        validate_guard_id(guard_id)
        with connect() as db:
            cursor = db.execute(
                "UPDATE devices SET motion_sensitivity = ? WHERE guard_id = ?",
                (body.motion_sensitivity, guard_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="unknown guard")
        return {"motion_sensitivity": body.motion_sensitivity}

    @app.get("/admin/rooms", dependencies=[Depends(require_admin)])
    def list_rooms():
        with connect() as db:
            rows = db.execute("SELECT id, name FROM rooms ORDER BY name COLLATE NOCASE").fetchall()
        return [{"id": r[0], "name": r[1]} for r in rows]

    @app.post("/admin/rooms", dependencies=[Depends(require_admin)])
    def create_room(body: RoomRequest):
        name = body.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="the room needs a name")
        with connect() as db:
            try:
                cursor = db.execute("INSERT INTO rooms (name) VALUES (?)", (name,))
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="a room with this name already exists")
        return {"id": cursor.lastrowid, "name": name}

    @app.delete("/admin/rooms/{room_id}", dependencies=[Depends(require_admin)])
    def delete_room(room_id: int):
        with connect() as db:
            cursor = db.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="unknown room")
            # Cameras stay paired and simply lose their room and general view
            db.execute(
                "UPDATE devices SET room_id = NULL, general_view = 0 WHERE room_id = ?", (room_id,)
            )
        return {"removed": room_id}

    def viewers_of_room(db: sqlite3.Connection, room_id: Optional[int]) -> list[str]:
        """The accounts that see this room through a group. Admins see every room and are left out."""
        rows = db.execute(
            "SELECT DISTINCT u.username FROM viewer_group_rooms gr "
            "JOIN viewer_group_members gm ON gm.group_id = gr.group_id JOIN users u ON u.id = gm.user_id "
            "WHERE gr.room_id = ? AND u.is_admin = 0 ORDER BY u.username COLLATE NOCASE",
            (room_id,),
        ).fetchall()
        return [row[0] for row in rows]

    def describe_move(db: sqlite3.Connection, name: str, room_id: int, viewers: list[str]) -> tuple[str, str]:
        room = db.execute("SELECT name FROM rooms WHERE id = ?", (room_id,)).fetchone()[0]
        return f"Camera moved: {name}", f"{name} is now in the room {room}. Accounts that can see it: {', '.join(viewers)}."

    @app.put("/admin/guards/{guard_id}/setup", dependencies=[Depends(require_admin)])
    def camera_setup(guard_id: str, body: CameraSetup, admin: dict = Depends(require_admin)):
        validate_guard_id(guard_id)
        label = body.label.strip()
        if body.general_view and body.room_id is None:
            raise HTTPException(status_code=422, detail="a general view needs a room")
        with connect() as db:
            if body.room_id is not None:
                if db.execute("SELECT 1 FROM rooms WHERE id = ?", (body.room_id,)).fetchone() is None:
                    raise HTTPException(status_code=422, detail="unknown room")
            current = db.execute("SELECT label, room_id FROM devices WHERE guard_id = ?", (guard_id,)).fetchone()
            if current is None:
                raise HTTPException(status_code=404, detail="unknown guard")
            # A move into a room that viewers see shows them this camera and all its footage
            viewers = viewers_of_room(db, body.room_id) if current[1] != body.room_id else []
            if viewers:
                require_recent_check(admin)
            db.execute(
                "UPDATE devices SET label = ?, room_id = ?, general_view = ? WHERE guard_id = ?",
                (label, body.room_id, int(body.general_view), guard_id),
            )
            move = describe_move(db, current[0] or label or guard_id, body.room_id, viewers) if viewers else None
            if body.general_view:
                # Only one general view per room, so the room card always has one camera to show
                db.execute(
                    "UPDATE devices SET general_view = 0 WHERE room_id = ? AND guard_id != ?",
                    (body.room_id, guard_id),
                )
        if move:
            record_change(admin, *move)
        return {
            "guard_id": guard_id,
            "label": label,
            "room_id": body.room_id,
            "general_view": body.general_view,
        }

    @app.put("/admin/guards/{guard_id}/control", dependencies=[Depends(require_admin)])
    def admin_control(guard_id: str, body: ControlRequest, admin: dict = Depends(require_admin)):
        validate_guard_id(guard_id)
        with connect() as db:
            row = db.execute("SELECT desired_recording FROM devices WHERE guard_id = ?", (guard_id,)).fetchone()
        stops = row is not None and bool(row[0]) and not body.recording
        if stops:
            require_recent_check(admin)
        with connect() as db:
            cursor = db.execute(
                "UPDATE devices SET desired_recording = ?, desired_resolution = ?, "
                "desired_preview_fps = COALESCE(?, desired_preview_fps) WHERE guard_id = ?",
                (int(body.recording), body.resolution, body.preview_fps, guard_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="unknown guard")
            name = camera_name(db, guard_id)
        if stops:
            record_change(admin, f"Recording stopped: {name}", f"{name} was told to stop recording.")
        return {"recording": body.recording, "resolution": body.resolution, "preview_fps": body.preview_fps}

    @app.delete("/admin/guards/{guard_id}", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def remove_guard(guard_id: str, admin: dict = Depends(require_admin)):
        validate_guard_id(guard_id)
        with connect() as db:
            name = camera_name(db, guard_id)
            # Deleting the device row revokes its token, so the phone is refused from now on.
            # Recorded footage stays and is removed later by the storage quota, as for any guard.
            cursor = db.execute("DELETE FROM devices WHERE guard_id = ?", (guard_id,))
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="unknown guard")
            db.execute("DELETE FROM heartbeats WHERE guard_id = ?", (guard_id,))
            db.execute("DELETE FROM movements WHERE guard_id = ?", (guard_id,))
            db.execute("DELETE FROM camera_online_state WHERE guard_id = ?", (guard_id,))
        (data_dir / "snapshots" / f"{guard_id}.jpg").unlink(missing_ok=True)
        record_change(admin, f"Camera removed: {name}", f"{name} was removed and can no longer upload.")
        return {"removed": guard_id}

    @app.post("/admin/pairing-codes", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def create_pairing_code(body: PairingRequest, admin: dict = Depends(require_admin)):
        validate_guard_id(body.guard_id)
        code = f"{secrets.randbelow(1_000_000):06d}"
        with connect() as db:
            exists = db.execute("SELECT 1 FROM devices WHERE guard_id = ?", (body.guard_id,)).fetchone() is not None
            if exists and not body.replace:
                raise HTTPException(status_code=409, detail="A camera with this id exists already. Another phone would take its place.")
            name = camera_name(db, body.guard_id)
            db.execute("DELETE FROM pairing_codes WHERE guard_id = ?", (body.guard_id,))
            db.execute("DELETE FROM pairing_attempts WHERE guard_id = ?", (body.guard_id,))
            db.execute(
                "INSERT INTO pairing_codes (code, guard_id, expires_at) VALUES (?, ?, ?)",
                (code, body.guard_id, time.time() + pairing_ttl_s),
            )
        record_change(
            admin,
            f"Camera code: {name}",
            f"A code was made with which another phone can take the place of {name}." if exists else f"A code was made for the new camera {name}.",
        )
        return {"code": code, "expires_in_seconds": pairing_ttl_s}

    @app.put("/admin/guards/{guard_id}/protect", dependencies=[Depends(require_admin)])
    def protect_footage(guard_id: str, body: ProtectRequest, request: Request):
        validate_guard_id(guard_id)
        if not body.protected and remote.line_of(request) is not None:
            raise HTTPException(status_code=403, detail="Footage can be released only at home.")
        if body.to_ts <= body.from_ts:
            raise HTTPException(status_code=422, detail="to must be after from")
        with connect() as db:
            cursor = db.execute(
                "UPDATE segments SET protected = ? WHERE guard_id = ? "
                "AND started_at < ? AND ended_at > ?",
                (int(body.protected), guard_id, body.to_ts, body.from_ts),
            )
        return {"updated": cursor.rowcount, "protected": body.protected}

    @app.delete("/admin/guards/{guard_id}/segments/{segment_id}", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def delete_footage(guard_id: str, segment_id: int, admin: dict = Depends(require_admin)):
        validate_guard_id(guard_id)
        with connect() as db:
            row = db.execute(
                "SELECT path, started_at, ended_at FROM segments WHERE id = ? AND guard_id = ?", (segment_id, guard_id)
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="segment not found")
            db.execute("DELETE FROM segments WHERE id = ?", (segment_id,))
            name = camera_name(db, guard_id)
            pictures = event_picture_files(db, guard_id, row[1], row[2])
        for path in (Path(row[0]), *pictures):
            path.unlink(missing_ok=True)
        # Prepared clips are copies of footage, so deleted footage must not stay in them
        shutil.rmtree(data_dir / "event_clips" / guard_id, ignore_errors=True)
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row[1]))
        record_change(admin, f"Footage deleted: {name}", f"The recording of {name} from {when} was deleted.")
        return {"removed": segment_id}

    # Cleanup. The admin sees which footage goes first and confirms exactly that list.

    def event_picture_files(db: sqlite3.Connection, guard_id: str, started_at: float, ended_at: float) -> list[Path]:
        """The pictures of all events in a part of time. They are frames of its footage."""
        files = []
        for event_id, event_start in db.execute(
            "SELECT id, started_at FROM events WHERE guard_id = ? AND started_at < ? AND ended_at > ?",
            (guard_id, ended_at, started_at),
        ):
            phone_picture = event_picture_path(guard_id, event_start)
            files += [
                phone_picture,
                phone_picture.with_name(phone_picture.stem + "_stamped.jpg"),
                data_dir / "event_pictures" / f"event_{event_id}_stamped.jpg",
            ]
        return files

    def cleanup_candidates(db: sqlite3.Connection) -> list[dict]:
        """Returns footage that may be deleted, the lowest motion score first and the oldest first within a score."""
        labels = dict(db.execute("SELECT guard_id, label FROM devices").fetchall())
        by_guard: dict[str, list[dict]] = {}
        for segment_id, guard_id, started_at, ended_at, size in db.execute(
            "SELECT id, guard_id, started_at, ended_at, size_bytes FROM segments "
            "WHERE +protected = 0 AND ended_at < ? ORDER BY guard_id, started_at",
            (time.time() - CLEANUP_MIN_AGE_S,),
        ):
            by_guard.setdefault(guard_id, []).append(
                {
                    "id": segment_id,
                    "guard_id": guard_id,
                    "label": labels.get(guard_id, ""),
                    "started_at": started_at,
                    "ended_at": ended_at,
                    "size_bytes": size,
                    "score": 0.0,
                }
            )
        for guard_id, segments in by_guard.items():
            ends = [segment["ended_at"] for segment in segments]
            for started_at, ended_at, score in db.execute(
                "SELECT started_at, ended_at, score FROM events WHERE guard_id = ?", (guard_id,)
            ):
                index = bisect.bisect_right(ends, started_at)
                while index < len(segments) and segments[index]["started_at"] < ended_at:
                    segments[index]["score"] = max(segments[index]["score"], score)
                    index += 1
        found = [segment for segments in by_guard.values() for segment in segments]
        found.sort(key=lambda segment: (segment["score"], segment["started_at"], segment["id"]))
        return found

    @app.get("/admin/cleanup", dependencies=[Depends(require_admin)])
    def plan_cleanup(free_bytes: int = Query(..., gt=0)):
        with connect() as db:
            candidates = cleanup_candidates(db)
        chosen = []
        total = 0
        for segment in candidates:
            if total >= free_bytes or len(chosen) >= CLEANUP_MAX_SEGMENTS:
                break
            chosen.append(segment)
            total += segment["size_bytes"]
        return {
            "segments": chosen,
            "bytes": total,
            "available_bytes": sum(segment["size_bytes"] for segment in candidates),
        }

    @app.post("/admin/cleanup", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def run_cleanup(body: CleanupRequest, admin: dict = Depends(require_admin)):
        removed = 0
        freed = 0
        guards = set()
        paths = []
        with connect() as db:
            for segment_id in set(body.segment_ids):
                # Footage kept since the list was shown stays
                row = db.execute(
                    "SELECT guard_id, path, size_bytes, started_at, ended_at FROM segments WHERE id = ? AND protected = 0",
                    (segment_id,),
                ).fetchone()
                if row is None:
                    continue
                db.execute("DELETE FROM segments WHERE id = ?", (segment_id,))
                guards.add(row[0])
                paths += [Path(row[1]), *event_picture_files(db, row[0], row[3], row[4])]
                removed += 1
                freed += row[2]
        for path in paths:
            path.unlink(missing_ok=True)
        for guard_id in guards:
            shutil.rmtree(data_dir / "event_clips" / guard_id, ignore_errors=True)
        if removed:
            what = "1 recording was" if removed == 1 else f"{removed} recordings were"
            record_change(admin, "Footage deleted", f"{what} deleted to free space.")
        return {"removed": removed, "freed_bytes": freed}

    # Viewer accounts and groups, managed by admin users

    def user_rows(db: sqlite3.Connection, where: str = "", params: tuple = ()) -> list:
        rows = db.execute(
            "SELECT id, username, is_admin, totp_confirmed_at IS NOT NULL FROM users " + where + " ORDER BY username COLLATE NOCASE",
            params,
        ).fetchall()
        result = []
        for user_id, username, is_admin, second_factor in rows:
            groups = db.execute(
                "SELECT g.id, g.name FROM viewer_group_members m JOIN viewer_groups g ON g.id = m.group_id "
                "WHERE m.user_id = ? ORDER BY g.name COLLATE NOCASE",
                (user_id,),
            ).fetchall()
            result.append(
                {
                    "id": user_id,
                    "username": username,
                    "is_admin": bool(is_admin),
                    "second_factor": bool(second_factor),
                    "groups": [{"id": g[0], "name": g[1]} for g in groups],
                }
            )
        return result

    @app.get("/admin/users", dependencies=[Depends(require_admin)])
    def list_users():
        with connect() as db:
            return user_rows(db)

    @app.post("/admin/users", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def create_user(body: UserCreate):
        with connect() as db:
            try:
                cursor = db.execute(
                    "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
                    (body.username, hash_password(body.password), int(body.is_admin), time.time()),
                )
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="that username already exists")
            return {"id": cursor.lastrowid, "username": body.username, "is_admin": body.is_admin}

    @app.put("/admin/users/{user_id}", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def update_user(user_id: int, body: UserUpdate, request: Request):
        with connect() as db:
            row = db.execute("SELECT is_admin FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="unknown user")
            if body.is_admin is False and row[0] and admin_count(db) <= 1:
                raise HTTPException(status_code=409, detail="the last admin user cannot be made a viewer")
            try:
                if body.username is not None:
                    db.execute("UPDATE users SET username = ? WHERE id = ?", (body.username, user_id))
                if body.is_admin is not None:
                    db.execute("UPDATE users SET is_admin = ? WHERE id = ?", (int(body.is_admin), user_id))
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="that username already exists")
            if body.password is not None:
                set_password(db, request, user_id, hash_password(body.password))
            changed = user_rows(db, "WHERE id = ?", (user_id,))[0]
        # Only phones of admins get the offline alarm
        home_alarm.refresh()
        return changed

    @app.delete("/admin/users/{user_id}", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def delete_user(user_id: int):
        with connect() as db:
            row = db.execute("SELECT is_admin FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="unknown user")
            if row[0] and admin_count(db) <= 1:
                raise HTTPException(status_code=409, detail="the last admin user cannot be deleted")
            db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        # The database has removed the paired devices of the account too
        paired_devices.send_list()
        return {"removed": user_id}

    @app.get("/admin/users/{user_id}/paired-devices", dependencies=[Depends(require_admin)])
    def list_paired_devices_of(user_id: int):
        return paired_devices.of_user(user_id)

    @app.delete(
        "/admin/users/{user_id}/paired-devices/{device_id}", dependencies=[Depends(require_admin), Depends(require_recent_check)]
    )
    def remove_paired_device_of(user_id: int, device_id: int):
        return removed_paired_device(user_id, device_id)

    @app.delete("/admin/users/{user_id}/second-factor", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def reset_second_factor(user_id: int, admin: dict = Depends(require_admin)):
        """For someone who lost their phone and recovery codes. Their password stays the same."""
        if user_id == admin["id"]:
            raise HTTPException(status_code=409, detail="Replace your own second factor in Settings, Security.")
        with connect() as db:
            if db.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
                raise HTTPException(status_code=404, detail="unknown user")
            remove_second_factor(db, user_id)
            db.execute("DELETE FROM paired_devices WHERE user_id = ?", (user_id,))
            changed = user_rows(db, "WHERE id = ?", (user_id,))[0]
        paired_devices.send_list()
        return changed

    @app.delete("/admin/users/{user_id}/logins", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def end_logins(user_id: int, admin: dict = Depends(require_admin)):
        """Signs an account out everywhere. Its password and paired devices stay."""
        if user_id == admin["id"]:
            raise HTTPException(status_code=409, detail="Remove your own devices in Settings, Security.")
        with connect() as db:
            if db.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
                raise HTTPException(status_code=404, detail="unknown user")
            db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM trusted_devices WHERE user_id = ?", (user_id,))
        return {"ok": True}

    def group_rows(db: sqlite3.Connection, where: str = "", params: tuple = ()) -> list:
        groups = db.execute(
            "SELECT id, name FROM viewer_groups " + where + " ORDER BY name COLLATE NOCASE", params
        ).fetchall()
        result = []
        for group_id, name in groups:
            rooms = db.execute(
                "SELECT room_id FROM viewer_group_rooms WHERE group_id = ? ORDER BY room_id", (group_id,)
            ).fetchall()
            members = db.execute(
                "SELECT user_id FROM viewer_group_members WHERE group_id = ? ORDER BY user_id", (group_id,)
            ).fetchall()
            result.append(
                {
                    "id": group_id,
                    "name": name,
                    "room_ids": [r[0] for r in rooms],
                    "user_ids": [m[0] for m in members],
                }
            )
        return result

    def replace_group_links(db: sqlite3.Connection, group_id: int, room_ids: list, user_ids: list) -> None:
        for room_id in set(room_ids):
            if db.execute("SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone() is None:
                raise HTTPException(status_code=422, detail="unknown room")
        for user_id in set(user_ids):
            if db.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
                raise HTTPException(status_code=422, detail="unknown user")
        db.execute("DELETE FROM viewer_group_rooms WHERE group_id = ?", (group_id,))
        db.execute("DELETE FROM viewer_group_members WHERE group_id = ?", (group_id,))
        for room_id in set(room_ids):
            db.execute("INSERT INTO viewer_group_rooms (group_id, room_id) VALUES (?, ?)", (group_id, room_id))
        for user_id in set(user_ids):
            db.execute("INSERT INTO viewer_group_members (group_id, user_id) VALUES (?, ?)", (group_id, user_id))

    def names_of(db: sqlite3.Connection, sql: str, ids: list) -> str:
        return ", ".join(db.execute(sql, (each,)).fetchone()[0] for each in ids) or "none"

    @app.get("/admin/groups", dependencies=[Depends(require_admin)])
    def list_groups():
        with connect() as db:
            return group_rows(db)

    @app.post("/admin/groups", dependencies=[Depends(require_admin)])
    def create_group(body: GroupCreate):
        with connect() as db:
            try:
                cursor = db.execute("INSERT INTO viewer_groups (name) VALUES (?)", (body.name.strip(),))
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="a group with this name already exists")
            return {"id": cursor.lastrowid, "name": body.name.strip()}

    @app.put("/admin/groups/{group_id}", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def update_group(group_id: int, body: GroupUpdate, admin: dict = Depends(require_admin)):
        with connect() as db:
            if db.execute("SELECT 1 FROM viewer_groups WHERE id = ?", (group_id,)).fetchone() is None:
                raise HTTPException(status_code=404, detail="unknown group")
            try:
                db.execute("UPDATE viewer_groups SET name = ? WHERE id = ?", (body.name.strip(), group_id))
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="a group with this name already exists")
            before = group_rows(db, "WHERE id = ?", (group_id,))[0]
            replace_group_links(db, group_id, body.room_ids, body.user_ids)
            group = group_rows(db, "WHERE id = ?", (group_id,))[0]
            rooms = names_of(db, "SELECT name FROM rooms WHERE id = ?", group["room_ids"])
            accounts = names_of(db, "SELECT username FROM users WHERE id = ?", group["user_ids"])
        if (before["room_ids"], before["user_ids"]) != (group["room_ids"], group["user_ids"]):
            record_change(admin, f"Group changed: {group['name']}", f"Accounts: {accounts}. Rooms they can see: {rooms}.")
        return group

    @app.delete("/admin/groups/{group_id}", dependencies=[Depends(require_admin), Depends(require_recent_check)])
    def delete_group(group_id: int, admin: dict = Depends(require_admin)):
        with connect() as db:
            row = db.execute("SELECT name FROM viewer_groups WHERE id = ?", (group_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="unknown group")
            db.execute("DELETE FROM viewer_groups WHERE id = ?", (group_id,))
        record_change(admin, f"Group deleted: {row[0]}", f"The group {row[0]} was deleted.")
        return {"removed": group_id}

    # Software update

    # Readable without a second factor, so the page that started an update can still report how it ended
    @app.get("/admin/update", dependencies=[Depends(require_admin_account)])
    def get_update(logs: bool = False):
        status = read_update_status()
        log_file = from_updater("update.log")

        def installed(name: str) -> str | None:
            file = from_updater(name)
            return (file.read_text(encoding="utf-8").strip() or None) if file.exists() else None

        result = {
            **status, "installed_commit": installed("installed_commit"), "installed_version": installed("installed_version"),
            "source": update_source(),
        }
        if logs:
            text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
            result["log"] = "\n".join(text.splitlines()[-300:])
        return result

    @app.put("/admin/update/source")
    def choose_update_source(body: UpdateSource, admin: dict = Depends(require_admin)):
        with maintenance_lock:
            if is_updating():
                raise HTTPException(status_code=409, detail="an update is already running")
            before = update_source()
            start_dir.mkdir(parents=True, exist_ok=True)
            partial = start_dir / "source.part"
            partial.write_text(body.source, encoding="utf-8")
            chosen_file = start_dir / "source"
            if chosen_file.is_dir():
                # The updater of older versions kept its copy of the code here. It belongs to root, so it can only be moved
                chosen_file.rename(start_dir / f"old-source-{time.time_ns()}")
            partial.replace(chosen_file)
        if before != body.source:
            chosen = "the newest changes, which are not released yet" if body.source == "main" else "released versions"
            record_change(admin, "Source of updates changed", f"The server now updates to {chosen}.")
        return {"source": body.source}

    @app.post("/admin/update", status_code=202, dependencies=[Depends(require_admin)])
    def start_update():
        with maintenance_lock:
            if is_updating():
                raise HTTPException(status_code=409, detail="an update is already running")
            # Its restart of the server would end the setup in the middle
            setup_step(setup_of_introducer.refuse_while_running)
            write_update_status("running", "Starting the updater")
        try:
            starter()
        except Exception:
            log.exception("Could not start the updater")
            write_update_status(
                "error", "The updater could not be started. Run the install script once to set it up."
            )
            raise HTTPException(status_code=500, detail="the updater could not be started")
        return {"state": "running"}

    # Server health. The values come from /proc, so other systems report only the disk.

    cpu_lock = threading.Lock()
    last_cpu: dict = {"times": None, "at": 0.0, "percent": None}

    def cpu_percent() -> float:
        """The processor load since the previous request, or over a short moment when that was long ago."""
        stat = Path("/proc/stat")
        with cpu_lock:
            if last_cpu["percent"] is not None and time.monotonic() - last_cpu["at"] < 1:
                return last_cpu["percent"]
            if last_cpu["times"] is None or time.monotonic() - last_cpu["at"] > 30:
                last_cpu["times"] = parse_cpu_times(stat.read_text())
                time.sleep(0.3)
            busy, total = parse_cpu_times(stat.read_text())
            old_busy, old_total = last_cpu["times"]
            percent = round(100 * (busy - old_busy) / max(1, total - old_total), 1)
            last_cpu.update(times=(busy, total), at=time.monotonic(), percent=percent)
            return percent

    health_history: collections.deque = collections.deque(maxlen=int(HEALTH_HISTORY_S / HEALTH_SAMPLE_S))
    app_started = time.monotonic()

    def sample_health() -> None:
        """Remembers the processor load and memory use of each interval, for the graphs."""
        try:
            before = parse_cpu_times(Path("/proc/stat").read_text())
            while True:
                time.sleep(HEALTH_SAMPLE_S)
                after = parse_cpu_times(Path("/proc/stat").read_text())
                used, total = parse_memory(Path("/proc/meminfo").read_text())
                cpu = 100 * (after[0] - before[0]) / max(1, after[1] - before[1])
                health_history.append((round(time.time()), round(cpu, 1), round(100 * used / total, 1)))
                before = after
        except (OSError, ValueError, KeyError, IndexError):
            # Systems without /proc have no graphs
            pass

    threading.Thread(target=sample_health, name="health-sampler", daemon=True).start()

    @app.get("/admin/system", dependencies=[Depends(require_admin)])
    def get_system():
        disk = shutil.disk_usage(data_dir)
        with connect() as db:
            footage_bytes = db.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM segments").fetchone()[0]
        result = {
            "cpu_percent": None,
            "memory_used_bytes": None,
            "memory_total_bytes": None,
            "uptime_s": None,
            "disk_free_bytes": disk.free,
            "disk_total_bytes": disk.total,
            "footage_bytes": footage_bytes,
            "cpu_cores": os.cpu_count(),
            "load_average": round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else None,
            "temperature_c": None,
            "app_uptime_s": round(time.monotonic() - app_started),
            "history_s": HEALTH_HISTORY_S,
            "history": list(health_history),
        }
        try:
            result["temperature_c"] = read_cpu_temperature()
            result["cpu_percent"] = cpu_percent()
            used, total = parse_memory(Path("/proc/meminfo").read_text())
            result.update(memory_used_bytes=used, memory_total_bytes=total)
            result["uptime_s"] = float(Path("/proc/uptime").read_text().split()[0])
        except (OSError, ValueError, KeyError, IndexError):
            pass
        return result

    # Device pairing and ingestion

    @app.post("/pairing/complete")
    def complete_pairing(body: PairingCompletion, request: Request):
        validate_guard_id(body.guard_id)
        now = time.time()
        address = request.client.host if request.client else ""
        token = None
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT code FROM pairing_codes WHERE guard_id = ? AND expires_at > ?",
                (body.guard_id, now),
            ).fetchone()
            # Without an active code there is nothing to guess, so nothing is counted
            if row is None:
                raise HTTPException(status_code=401, detail="invalid or expired code")
            failures = dict(
                db.execute("SELECT address, failures FROM pairing_attempts WHERE guard_id = ?", (body.guard_id,))
            )
            if failures.get(address, 0) >= MAX_PAIRING_ATTEMPTS_PER_ADDRESS:
                raise HTTPException(status_code=429, detail="too many wrong codes, create a new code")
            matches = hmac.compare_digest(row[0].encode("utf-8"), body.code.encode("utf-8"))
            if matches:
                token = secrets.token_urlsafe(32)
                # A phone that takes the place of another keeps its name, room and sensitivity, but it records
                db.execute(
                    "INSERT INTO devices (guard_id, token_hash, created_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(guard_id) DO UPDATE SET token_hash = excluded.token_hash, "
                    "created_at = excluded.created_at, desired_recording = 1, desired_resolution = NULL",
                    (body.guard_id, hash_token(token), now),
                )
            else:
                db.execute(
                    "INSERT INTO pairing_attempts (guard_id, address, failures) VALUES (?, ?, 1) "
                    "ON CONFLICT(guard_id, address) DO UPDATE SET failures = failures + 1",
                    (body.guard_id, address),
                )
            # A code works once, and stops working after too many wrong tries
            if matches or sum(failures.values()) + 1 >= MAX_PAIRING_ATTEMPTS_PER_CODE:
                db.execute("DELETE FROM pairing_codes WHERE guard_id = ?", (body.guard_id,))
                db.execute("DELETE FROM pairing_attempts WHERE guard_id = ?", (body.guard_id,))
        # Raised after the block above, because an error inside it would undo the count
        if token is None:
            raise HTTPException(status_code=401, detail="invalid or expired code")
        return {"guard_id": body.guard_id, "device_token": token}

    @app.post("/guards/{guard_id}/segments")
    def upload_segment(
        guard_id: str,
        started_at: Annotated[Moment, Form()],
        ended_at: Annotated[Moment, Form()],
        file: UploadFile = File(...),
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        if ended_at <= started_at:
            raise HTTPException(status_code=422, detail="ended_at must be after started_at")

        with connect() as db:
            row = db.execute(
                "SELECT id FROM segments WHERE guard_id = ? AND started_at = ?",
                (guard_id, started_at),
            ).fetchone()
        if row is not None:
            # A retried upload of a stored segment is accepted without a second copy
            return {"id": row[0], "duplicate": True}

        target_dir = data_dir / "guards" / guard_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{started_at:.3f}.mp4"
        make_room_for(file.size or 0)
        partial = unfinished_name(target)
        try:
            with partial.open("wb") as out:
                shutil.copyfileobj(file.file, out)
                # The phone deletes its copy after the answer, so the footage must survive a power cut from here on
                out.flush()
                os.fsync(out.fileno())
            size = partial.stat().st_size
            with connect() as db:
                try:
                    cursor = db.execute(
                        "INSERT INTO segments (guard_id, started_at, ended_at, size_bytes, path, uploaded_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (guard_id, started_at, ended_at, size, str(target), time.time()),
                    )
                except sqlite3.IntegrityError:
                    row = db.execute("SELECT id FROM segments WHERE guard_id = ? AND started_at = ?", (guard_id, started_at)).fetchone()
                    return {"id": row[0], "duplicate": True}
                # Inside of the transaction: a recording is listed only with its file, and the name changes in one step
                partial.replace(target)
                sync_folder(target_dir)
        finally:
            partial.unlink(missing_ok=True)
        segment_id = cursor.lastrowid
        enforce_quota()
        clip_queue.put((guard_id, started_at, ended_at))
        return {"id": segment_id, "duplicate": False}

    @app.post("/guards/{guard_id}/events")
    def upload_event(
        guard_id: str,
        body: MotionEvent,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        if body.ended_at <= body.started_at:
            raise HTTPException(status_code=422, detail="ended_at must be after started_at")
        with connect() as db:
            try:
                cursor = db.execute(
                    "INSERT INTO events (guard_id, started_at, ended_at, score) VALUES (?, ?, ?, ?)",
                    (guard_id, body.started_at, body.ended_at, body.score),
                )
                event_id = cursor.lastrowid
            except sqlite3.IntegrityError:
                # The same event sent again after a lost response is not stored twice
                row = db.execute(
                    "SELECT id FROM events WHERE guard_id = ? AND started_at = ?",
                    (guard_id, body.started_at),
                ).fetchone()
                return {"id": row[0], "duplicate": True}
            min_score = float(get_setting(db, "alert_min_score") or DEFAULT_ALERT_SCORE)
            name = camera_name(db, guard_id)
        clip_queue.put((guard_id, body.started_at, body.ended_at))

        if body.score >= min_score:
            when = time.strftime("%H:%M:%S", time.localtime(body.started_at))
            record_notification("motion", guard_id, event_id, f"Motion: {name}", f"Motion at {when}, score {body.score:.2f}")
        return {"id": event_id, "duplicate": False}

    @app.post("/guards/{guard_id}/heartbeat")
    def heartbeat(
        guard_id: str,
        body: Heartbeat,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        with connect() as db:
            db.execute(
                "INSERT INTO heartbeats (guard_id, last_seen, battery, queue_size, recording, moving) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(guard_id) DO UPDATE SET "
                "last_seen = excluded.last_seen, battery = excluded.battery, "
                "queue_size = excluded.queue_size, recording = excluded.recording, moving = excluded.moving",
                (guard_id, time.time(), body.battery, body.queue_size, int(body.recording), int(body.moving)),
            )
            row = db.execute(
                "SELECT motion_sensitivity, desired_recording, desired_resolution, desired_preview_fps "
                "FROM devices WHERE guard_id = ?",
                (guard_id,),
            ).fetchone()
        # Each phone gets its own sensitivity, which the admin panel or the phone itself can change
        sensitivity = row[0] if row else DEFAULT_MOTION_SENSITIVITY
        recording = bool(row[1]) if row else True
        resolution = row[2] if row else None
        preview_fps = row[3] if row else 0.5
        # The phone applies recording and resolution when they change, so the reply carries the current request
        return {
            "ok": True,
            "motion_sensitivity": sensitivity,
            "recording": recording,
            "resolution": resolution,
            "preview_fps": preview_fps,
        }

    @app.get("/guards/{guard_id}/setup")
    def device_get_setup(
        guard_id: str,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        with connect() as db:
            row = db.execute("SELECT label, room_id FROM devices WHERE guard_id = ?", (guard_id,)).fetchone()
            rooms = db.execute("SELECT id, name FROM rooms ORDER BY name COLLATE NOCASE").fetchall()
        return {
            "label": row[0],
            "room_id": row[1],
            "rooms": [{"id": r[0], "name": r[1]} for r in rooms],
        }

    @app.put("/guards/{guard_id}/setup")
    def device_set_setup(
        guard_id: str,
        body: DeviceSetup,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        # The phone can name itself and choose its room during setup. The general view is cleared when the room changes.
        check_guard(guard_id, x_guard_token)
        with connect() as db:
            current = db.execute("SELECT label, room_id FROM devices WHERE guard_id = ?", (guard_id,)).fetchone()
            if current is None:
                raise HTTPException(status_code=404, detail="unknown guard")
            label = current[0] if body.label is None else body.label.strip()
            # The phone leaves room_id out when the room list could not be loaded, which keeps the saved room
            room_id = body.room_id if "room_id" in body.model_fields_set else current[1]
            if room_id is not None and db.execute("SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone() is None:
                raise HTTPException(status_code=422, detail="unknown room")
            room_changed = current[1] != room_id
            db.execute(
                "UPDATE devices SET label = ?, room_id = ?, general_view = CASE WHEN ? THEN 0 ELSE general_view END "
                "WHERE guard_id = ?",
                (label, room_id, int(room_changed), guard_id),
            )
            viewers = viewers_of_room(db, room_id) if room_changed else []
            move = describe_move(db, current[0] or label or guard_id, room_id, viewers) if viewers else None
        if move:
            # The phone has no account that could be checked, so the admins are only told
            record_notification("security", "", None, move[0], f"{move[1]} The room was chosen on the phone itself.")
        return {"label": label, "room_id": room_id}

    @app.put("/guards/{guard_id}/sensitivity")
    def device_sensitivity(
        guard_id: str,
        body: SensitivityRequest,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        with connect() as db:
            db.execute(
                "UPDATE devices SET motion_sensitivity = ? WHERE guard_id = ?",
                (body.motion_sensitivity, guard_id),
            )
        return {"motion_sensitivity": body.motion_sensitivity}

    @app.post("/guards/{guard_id}/movements")
    def upload_movement(
        guard_id: str,
        body: MovementEvent,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        if body.ended_at <= body.started_at:
            raise HTTPException(status_code=422, detail="ended_at must be after started_at")
        with connect() as db:
            row = db.execute(
                "SELECT id FROM movements WHERE guard_id = ? AND started_at = ?",
                (guard_id, body.started_at),
            ).fetchone()
            if row is not None:
                # The phone reports the same movement again to close it, so only its end changes
                db.execute("UPDATE movements SET ended_at = ? WHERE id = ?", (body.ended_at, row[0]))
                return {"id": row[0], "duplicate": True}
            cursor = db.execute(
                "INSERT INTO movements (guard_id, started_at, ended_at) VALUES (?, ?, ?)",
                (guard_id, body.started_at, body.ended_at),
            )
            movement_id = cursor.lastrowid
            name = camera_name(db, guard_id)
        # At most one alert per phone per minute, so a phone that keeps shaking does not flood the owner
        now = time.time()
        if now - last_movement_alert.get(guard_id, 0.0) >= MOVEMENT_ALERT_COOLDOWN_S:
            last_movement_alert[guard_id] = now
            when = time.strftime("%H:%M:%S", time.localtime(body.started_at))
            record_notification("movement", guard_id, movement_id, f"Camera moved: {name}", f"The camera moved at {when}")
        return {"id": movement_id, "duplicate": False}

    @app.post("/guards/{guard_id}/snapshot")
    async def upload_snapshot(
        guard_id: str,
        request: Request,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        data = await request.body()
        # Decoding and stamping take a while, so they stay off the event loop that serves everyone
        return await run_in_threadpool(store_snapshot, guard_id, data)

    def store_snapshot(guard_id: str, data: bytes) -> dict:
        image = validate_jpeg_upload(data, SNAPSHOT_MAX_BYTES, SNAPSHOT_MAX_SIDE, "snapshot")
        with connect() as db:
            row = db.execute(
                "SELECT d.label, r.name, d.desired_preview_fps FROM devices d LEFT JOIN rooms r ON r.id = d.room_id "
                "WHERE d.guard_id = ?",
                (guard_id,),
            ).fetchone()
        label, room_name, wanted_fps = row if row else ("", None, IDLE_PREVIEW_FPS)
        top_line = " · ".join(part for part in (label or guard_id, room_name) if part)
        time_line = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        stamped = draw_watermark(image, top_line, time_line)
        target_dir = data_dir / "snapshots"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{guard_id}.jpg"
        partial = unfinished_name(target)
        picture = io.BytesIO()
        stamped.save(picture, "JPEG", quality=SNAPSHOT_QUALITY)
        partial.write_bytes(picture.getvalue())
        partial.replace(target)  # rename is atomic, so a half-written image is never served
        for video in live_videos.of_camera(guard_id):
            video.show(stamped.size, picture.getvalue())
        watched = time.monotonic() - live_watched.get(guard_id, -math.inf) <= LIVE_WATCH_S
        return {"ok": True, "preview_fps": wanted_fps if watched else min(wanted_fps, IDLE_PREVIEW_FPS)}

    def event_picture_path(guard_id: str, started_at: float) -> Path:
        return data_dir / "event_pictures" / f"{guard_id}_{started_at:.3f}.jpg"

    @app.post("/guards/{guard_id}/events/{started_at}/picture")
    async def upload_event_picture(
        guard_id: str,
        started_at: Moment,
        request: Request,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        data = await request.body()
        # For the same reason as a snapshot
        return await run_in_threadpool(store_event_picture, guard_id, started_at, data)

    def store_event_picture(guard_id: str, started_at: float, data: bytes) -> dict:
        image = validate_jpeg_upload(data, SNAPSHOT_MAX_BYTES, SNAPSHOT_MAX_SIDE, "event picture")
        with connect() as db:
            row = db.execute(
                "SELECT d.label, r.name FROM devices d LEFT JOIN rooms r ON r.id = d.room_id WHERE d.guard_id = ?",
                (guard_id,),
            ).fetchone()
        label, room_name = row if row else ("", None)
        top_line = " · ".join(part for part in (label or guard_id, room_name) if part)
        time_line = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started_at))
        stamped = draw_watermark(image, top_line, time_line)
        raw_target = event_picture_path(guard_id, started_at)
        target = raw_target.with_name(raw_target.stem + "_stamped.jpg")
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = unfinished_name(target)
        stamped.save(partial, "JPEG", quality=SNAPSHOT_QUALITY)
        partial.replace(target)
        return {"ok": True}

    # Viewer read endpoints. These need a login, and viewers only see the rooms of their groups.

    # The incidents of each camera, and what they were made from. Years of them stay the same while a new one comes
    grouped: dict[str, tuple[tuple, list[dict]]] = {}

    def group_incidents(
        db: sqlite3.Connection, guard_ids: list[str], from_ts: float = 0, to_ts: float = float("inf"), most: Optional[int] = None,
        is_wanted: Callable[[dict], bool] = lambda incident: True, with_footage: bool = False,
    ) -> list[dict]:
        """
        The incidents that touch this time, camera by camera and the oldest first, or only the newest ones of each camera.
        footage_missing says that the footage was deleted or never recorded. Footage that has not arrived is not missing: a
        phone that was destroyed after its last motion must not take that motion out of the lists.
        """
        present = {row[0] for row in db.execute("SELECT guard_id FROM devices")}
        gap_raw = get_setting(db, "incident_gap_seconds")
        gap_s = int(gap_raw) if gap_raw not in (None, "") else DEFAULT_INCIDENT_GAP_S
        found = []
        for guard_id in guard_ids:
            incidents = known_incidents(db, guard_id, gap_s)
            newest = db.execute("SELECT MAX(ended_at) FROM segments WHERE guard_id = ?", (guard_id,)).fetchone()[0] or 0.0
            reached = db.execute("SELECT ended_at FROM footage_reached WHERE guard_id = ?", (guard_id,)).fetchone()
            newest = max(newest, reached[0] if reached else 0.0)
            oldest = db.execute("SELECT MIN(started_at) FROM segments WHERE guard_id = ?", (guard_id,)).fetchone()[0] or 0.0

            def described(incident: dict) -> dict:
                is_ready = newest >= incident["ended_at"]
                # Nothing more comes from a camera that was removed
                is_final = is_ready or guard_id not in present
                is_missing = is_final and (incident["ended_at"] <= oldest or first_segment(db, incident) is None)
                return {**incident, "footage_ready": is_ready, "footage_missing": is_missing}

            chosen = (
                described(incident)
                for incident in reversed(incidents)
                if incident["ended_at"] >= from_ts and incident["started_at"] <= to_ts and is_wanted(incident)
            )
            if with_footage:
                chosen = (incident for incident in chosen if not incident["footage_missing"])
            found += list(itertools.islice(chosen, most))[::-1]
        return found

    def known_incidents(db: sqlite3.Connection, guard_id: str, gap_s: int) -> list[dict]:
        """Events are only added and never changed, and nearly always at the end. Then only the last incident is made again."""
        made_from = (gap_s, *db.execute("SELECT COUNT(*), MAX(id) FROM events WHERE guard_id = ?", (guard_id,)).fetchone())
        known = grouped.get(guard_id)
        if known is not None and known[0] == made_from:
            return known[1]
        kept: list[dict] = []
        if known is not None and known[1] and known[0][0] == gap_s:
            added, first = db.execute(
                "SELECT COUNT(*), MIN(started_at) FROM events WHERE guard_id = ? AND id > ?", (guard_id, known[0][2]),
            ).fetchone()
            if added and known[0][1] + added == made_from[1] and first >= known[1][-1]["started_at"]:
                kept = known[1][:-1]
        incidents = kept + incidents_of(db, guard_id, gap_s, known[1][-1]["started_at"] if kept else 0)
        grouped[guard_id] = (made_from, incidents)
        return incidents

    def incidents_of(db: sqlite3.Connection, guard_id: str, gap_s: int, from_ts: float) -> list[dict]:
        rows = db.execute(
            "SELECT id, guard_id, started_at, ended_at, score FROM events WHERE guard_id = ? AND started_at >= ? ORDER BY started_at, id",
            (guard_id, from_ts),
        ).fetchall()
        incidents: list[dict] = []
        current: Optional[dict] = None
        for event_id, g_id, started_at, ended_at, score in rows:
            if current is None or started_at - current["ended_at"] > gap_s:
                if current is not None:
                    incidents.append(current)
                current = {
                    "id": event_id,
                    "guard_id": g_id,
                    "started_at": started_at,
                    "ended_at": ended_at,
                    "event_count": 1,
                    "max_score": score,
                    "picture_event_id": event_id,
                    "parts": [(started_at, ended_at)],
                }
            else:
                current["ended_at"] = max(current["ended_at"], ended_at)
                current["event_count"] += 1
                current["parts"].append((started_at, ended_at))
                if score > current["max_score"]:
                    current["max_score"] = score
                    current["picture_event_id"] = event_id
        if current is not None:
            incidents.append(current)
        for incident in incidents:
            windows = clip_windows(incident.pop("parts"))
            # The length of the clip that plays, which leaves out the time between movements
            incident["clip_seconds"] = sum(end - start for start, end in windows)
        return incidents

    def removed_cameras(db: sqlite3.Connection, table: Literal["segments", "events"]) -> list[str]:
        """Cameras that left something behind. One step for each name, instead of reading every row."""
        names, last = [], ""
        while (last := db.execute(f"SELECT MIN(guard_id) FROM {table} WHERE guard_id > ?", (last,)).fetchone()[0]) is not None:
            names.append(last)
        present = {row[0] for row in db.execute("SELECT guard_id FROM devices")}
        return [name for name in names if name not in present]

    def describe_segments(db: sqlite3.Connection, guard_id: str, rows: list[tuple]) -> list[dict]:
        """Recordings with the number of events in each. The rows hold id, start, end, size and watermarked."""
        events = db.execute(
            "SELECT started_at, ended_at FROM events WHERE guard_id = ? AND ended_at > ? AND started_at < ?",
            (guard_id, min((row[1] for row in rows), default=0), max((row[2] for row in rows), default=0)),
        ).fetchall()
        starts, ends = sorted(event[0] for event in events), sorted(event[1] for event in events)
        return [
            {
                "id": segment_id, "started_at": started_at, "ended_at": ended_at, "size_bytes": size, "watermarked": bool(watermarked),
                # All that began before its end, without those that were over before its start
                "motion_events": bisect.bisect_left(starts, ended_at) - bisect.bisect_right(ends, started_at),
            }
            for segment_id, started_at, ended_at, size, watermarked in rows
        ]

    def first_segment(db: sqlite3.Connection, incident: dict) -> Optional[tuple]:
        return db.execute(
            "SELECT id, started_at, ended_at, watermarked FROM segments "
            "WHERE guard_id = ? AND started_at > ? AND started_at < ? AND ended_at > ? "
            "ORDER BY started_at LIMIT 1",
            (
                incident["guard_id"],
                incident["started_at"] - MAX_SEGMENT_S,
                incident["ended_at"],
                incident["started_at"],
            ),
        ).fetchone()

    def add_first_segment(db: sqlite3.Connection, incidents: list[dict]) -> None:
        """Adds the first recording of each incident, or None when no footage covers it."""
        for incident in incidents:
            row = first_segment(db, incident)
            incident["segment"] = row and {
                "id": row[0], "started_at": row[1], "ended_at": row[2], "watermarked": bool(row[3])
            }

    @app.get("/layout")
    def get_layout(user: dict = Depends(require_session)):
        rooms_filter = visible_room_ids(user)
        with connect() as db:
            rooms = db.execute("SELECT id, name FROM rooms ORDER BY name COLLATE NOCASE").fetchall()
            cameras = db.execute(
                "SELECT d.guard_id, d.label, d.room_id, d.general_view, h.last_seen, h.recording, "
                "h.moving, d.motion_sensitivity, d.desired_recording, d.desired_resolution, d.desired_preview_fps, "
                "(SELECT MAX(m.started_at) FROM movements m WHERE m.guard_id = d.guard_id) AS last_motion, "
                "(SELECT MAX(e.started_at) FROM events e WHERE e.guard_id = d.guard_id) AS last_event, "
                "(SELECT MAX(e.ended_at) FROM events e WHERE e.guard_id = d.guard_id) AS last_event_end, "
                "(SELECT MAX(s.ended_at) FROM segments s WHERE s.guard_id = d.guard_id) AS last_footage_end, "
                "h.battery, h.queue_size "
                "FROM devices d LEFT JOIN heartbeats h ON h.guard_id = d.guard_id ORDER BY d.guard_id"
            ).fetchall()
            recorded = [] if rooms_filter is not None else [
                (name, db.execute("SELECT MAX(started_at) FROM events WHERE guard_id = ?", (name,)).fetchone()[0])
                for name in removed_cameras(db, "segments")
            ]

        now = time.time()

        def snapshot_time(guard_id: str) -> Optional[int]:
            path = data_dir / "snapshots" / f"{guard_id}.jpg"
            return int(path.stat().st_mtime) if path.exists() else None

        visible_rooms = [r for r in rooms if rooms_filter is None or r[0] in rooms_filter]
        visible_cameras = [
            c for c in cameras if rooms_filter is None or (c[2] is not None and c[2] in rooms_filter)
        ]
        items = [
            {
                "guard_id": c[0],
                "label": c[1],
                "room_id": c[2],
                "general_view": bool(c[3]),
                "last_seen": c[4],
                "online": c[4] is not None and now - c[4] <= ONLINE_WINDOW_S,
                "removed": False,
                "recording": None if c[5] is None else bool(c[5]),
                "moving": None if c[6] is None else bool(c[6]),
                "motion_sensitivity": c[7],
                "desired_recording": bool(c[8]),
                "desired_resolution": c[9],
                "desired_preview_fps": c[10],
                "snapshot_at": snapshot_time(c[0]),
                # The viewer reloads a camera's motion list when this changes
                "last_motion_at": c[11],
                "last_event_at": c[12],
                # Changes when the footage of the latest event arrives, so an open page can show it at once
                "last_event_ready": c[13] is not None and c[14] is not None and c[14] >= c[13],
                "battery": c[15],
                "queue_size": c[16],
            }
            for c in visible_cameras
        ]
        for guard_id, last_event_at in recorded:
            items.append(
                {
                    "guard_id": guard_id,
                    "label": "",
                    "room_id": None,
                    "general_view": False,
                    "last_seen": None,
                    "online": False,
                    "removed": True,
                    "recording": None,
                    "moving": None,
                    "motion_sensitivity": DEFAULT_MOTION_SENSITIVITY,
                    "desired_recording": False,
                    "desired_resolution": None,
                    "desired_preview_fps": 0.5,
                    "snapshot_at": None,
                    "last_motion_at": None,
                    "last_event_at": last_event_at,
                    "last_event_ready": True,
                    "battery": None,
                    "queue_size": None,
                }
            )
        with connect() as db:
            alerts_mode = get_setting(db, "alerts_mode") or DEFAULT_ALERTS_MODE
        return {
            "user": {key: user[key] for key in ("username", "is_admin", "second_factor", "can_change")},
            **({"alerts_mode": alerts_mode} if user["is_admin"] else {}),
            "rooms": [{"id": r[0], "name": r[1]} for r in visible_rooms],
            "cameras": items,
        }

    def allowed_notification_guards(db: sqlite3.Connection, user: dict) -> Optional[set]:
        rooms = visible_room_ids(user)
        if rooms is None:
            return None
        return {
            r[0]
            for r in db.execute("SELECT guard_id, room_id FROM devices").fetchall()
            if r[1] in rooms
        }

    @app.get("/notifications")
    def get_notifications(
        limit: int = Query(default=100, ge=1, le=500),
        user: dict = Depends(require_session),
    ):
        with connect() as db:
            last_seen = db.execute(
                "SELECT last_seen_notification FROM users WHERE id = ?", (user["id"],)
            ).fetchone()[0]
            allowed = allowed_notification_guards(db, user)
            # Chosen before the limit, so messages of other cameras cannot push out the ones this account may see
            only = "" if allowed is None else f"WHERE guard_id IN ({','.join('?' for _ in allowed)}) "
            rows = db.execute(
                "SELECT id, created_at, kind, guard_id, ref_id, title, message, muted "
                f"FROM notifications {only}ORDER BY id DESC LIMIT ?",
                (*(allowed or ()), limit),
            ).fetchall()
            if allowed is None:
                unread = db.execute(
                    "SELECT COUNT(*) FROM notifications WHERE id > ?", (last_seen,)
                ).fetchone()[0]
            elif allowed:
                placeholders = ",".join("?" for _ in allowed)
                unread = db.execute(
                    f"SELECT COUNT(*) FROM notifications WHERE id > ? AND guard_id IN ({placeholders})",
                    (last_seen, *allowed),
                ).fetchone()[0]
            else:
                unread = 0
        items = [
            {
                "id": r[0],
                "created_at": r[1],
                "kind": r[2],
                "guard_id": r[3],
                "ref_id": r[4],
                "title": r[5],
                "message": r[6],
                "muted": bool(r[7]),
            }
            for r in rows
        ]
        return {"items": items, "unread": unread}

    @app.post("/notifications/seen")
    def mark_notifications_seen(body: NotificationSeenRequest, user: dict = Depends(require_session)):
        with connect() as db:
            db.execute(
                "UPDATE users SET last_seen_notification = MAX(last_seen_notification, ?) WHERE id = ?",
                (body.up_to_id, user["id"]),
            )
        return {"ok": True, "up_to_id": body.up_to_id}

    @app.get("/stats")
    def get_stats(
        day_start: Annotated[Moment, Query()],
        user: dict = Depends(require_session),
    ):
        """Dashboard numbers for the viewer's local day. Storage is admin only."""
        now = time.time()
        day_end = day_start + 86400
        yesterday_start = day_start - 86400
        rooms_filter = visible_room_ids(user)
        with connect() as db:
            devices = db.execute(
                "SELECT d.guard_id, d.label, d.room_id, h.last_seen "
                "FROM devices d LEFT JOIN heartbeats h ON h.guard_id = d.guard_id ORDER BY d.guard_id"
            ).fetchall()
            visible_devices = [
                row for row in devices
                if rooms_filter is None or (row[2] is not None and row[2] in rooms_filter)
            ]
            guard_ids = [row[0] for row in visible_devices]
            # A removed camera's events remain visible to admins
            if rooms_filter is None:
                guard_ids += removed_cameras(db, "events")

            # Counted like the lists, which leave out what has no footage any more
            incidents = group_incidents(db, guard_ids, yesterday_start, day_end, with_footage=True)
            event_rows = db.execute(
                "SELECT guard_id, started_at FROM events "
                "WHERE started_at >= ? AND started_at < ?",
                (yesterday_start, day_end),
            ).fetchall()
            last_event_by_guard = {
                name: db.execute("SELECT MAX(started_at) FROM events WHERE guard_id = ?", (name,)).fetchone()[0] for name in guard_ids
            }

            storage = None
            if user["is_admin"]:
                used, protected = db.execute(
                    "SELECT COALESCE(SUM(size_bytes), 0), "
                    "COALESCE(SUM(CASE WHEN protected = 1 THEN size_bytes ELSE 0 END), 0) FROM segments"
                ).fetchone()
                recent = db.execute(
                    "SELECT COALESCE(SUM(size_bytes), 0) FROM segments WHERE uploaded_at >= ?",
                    (now - 7 * 86400,),
                ).fetchone()[0]
                rate = recent / 7.0
                quota = get_quota(db)
                disk = shutil.disk_usage(data_dir)
                forecast_kind = None
                forecast_days = None
                if quota is not None:
                    if used < quota:
                        forecast_kind = "full"
                        forecast_days = round((quota - used) / rate) if rate > 0 else None
                    else:
                        forecast_kind = "keeps"
                        forecast_days = round(used / rate) if rate > 0 else None
                storage = {
                    "used_bytes": used,
                    "protected_bytes": protected,
                    "quota_bytes": quota,
                    "rate_bytes_per_day": rate,
                    "forecast_kind": forecast_kind,
                    "forecast_days": forecast_days,
                    "cleanup_suggested": (quota is not None and used >= CLEANUP_USED_RATIO * quota)
                    or disk.free < CLEANUP_DISK_FREE_RATIO * disk.total,
                    "over_quota_protected": quota is not None and used > quota,
                }

        hourly_today = [0] * 24
        hourly_yesterday = [0] * 24
        for inc in incidents:
            if day_start <= inc["started_at"] < day_end:
                hour = int((inc["started_at"] - day_start) // 3600)
                if 0 <= hour < 24:
                    hourly_today[hour] += 1
            elif yesterday_start <= inc["started_at"] < day_start:
                hour = int((inc["started_at"] - yesterday_start) // 3600)
                if 0 <= hour < 24:
                    hourly_yesterday[hour] += 1

        activity = {guard_id: [0] * 24 for guard_id in guard_ids}
        for guard_id, started_at in event_rows:
            if guard_id in activity and day_start <= started_at < day_end:
                hour = int((started_at - day_start) // 3600)
                if 0 <= hour < 24:
                    activity[guard_id][hour] += 1

        return {
            "day_start": day_start,
            "cameras_online": sum(
                1 for row in visible_devices if row[3] is not None and now - row[3] <= ONLINE_WINDOW_S
            ),
            "cameras_total": len(visible_devices),
            "incidents_today": sum(hourly_today),
            "incidents_yesterday": sum(hourly_yesterday),
            "hourly_today": hourly_today,
            "hourly_yesterday": hourly_yesterday,
            "last_motion": [
                {
                    "guard_id": row[0],
                    "label": row[1],
                    "room_id": row[2],
                    "last_event_at": last_event_by_guard.get(row[0]),
                }
                for row in visible_devices
            ],
            "activity": [{"guard_id": guard_id, "buckets": buckets} for guard_id, buckets in activity.items()],
            **({"storage": storage} if storage is not None else {}),
        }

    @app.get("/incidents")
    def list_incidents(
        guard_id: Optional[str] = None,
        room_id: Optional[int] = None,
        from_ts: Optional[Moment] = Query(default=None, alias="from"),
        to_ts: Optional[Moment] = Query(default=None, alias="to"),
        min_score: Optional[float] = Query(default=None, ge=0, le=1),
        limit: int = Query(default=200, ge=1, le=500),
        before: Optional[Moment] = None,
        with_footage: bool = False,
        user: dict = Depends(require_session),
    ):
        rooms_filter = visible_room_ids(user)
        if guard_id is not None:
            require_camera_access(user, guard_id)
        if room_id is not None and rooms_filter is not None and room_id not in rooms_filter:
            return []
        with connect() as db:
            devices = db.execute("SELECT guard_id, room_id FROM devices ORDER BY guard_id").fetchall()
            device_room = {g: r for g, r in devices}
            if guard_id is not None:
                if room_id is not None and device_room.get(guard_id) != room_id:
                    return []
                guard_ids = [guard_id]
            elif room_id is not None:
                guard_ids = [g for g, r in devices if r == room_id]
            elif rooms_filter is not None:
                guard_ids = [g for g, r in devices if r is not None and r in rooms_filter]
            else:
                guard_ids = [g for g, _ in devices] + removed_cameras(db, "events")

            def is_wanted(incident: dict) -> bool:
                return (min_score is None or incident["max_score"] >= min_score) and (before is None or incident["started_at"] < before)

            incidents = group_incidents(db, guard_ids, from_ts or 0, float("inf") if to_ts is None else to_ts, limit, is_wanted, with_footage)

            incidents.sort(key=lambda inc: (inc["started_at"], inc["id"]), reverse=True)
            newest = incidents[:limit]
            add_first_segment(db, newest)
        return newest

    @app.get("/guards/{guard_id}/snapshot")
    def get_snapshot(guard_id: str, live: bool = False, user: dict = Depends(require_session)):
        require_camera_access(user, guard_id)
        if live:
            live_watched[guard_id] = time.monotonic()
        target = data_dir / "snapshots" / f"{guard_id}.jpg"
        if not target.exists():
            raise HTTPException(status_code=404, detail="no snapshot yet")
        return FileResponse(target, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    # live.py describes both requests
    @app.post("/guards/{guard_id}/live")
    def begin_live_video(guard_id: str, request: Request, user: dict = Depends(require_session)):
        require_camera_access(user, guard_id)
        line = remote.line_of(request)
        if line is None:
            raise HTTPException(status_code=403, detail="At home, the live view uses single pictures.")
        video = live_videos.begin(line, guard_id)
        if video is None:
            raise HTTPException(status_code=503, detail="The home server has no ffmpeg.")
        live_watched[guard_id] = time.monotonic()
        return {"id": video.id}

    @app.get("/guards/{guard_id}/live")
    def next_of_live_video(
        guard_id: str, request: Request, id: str, after: int = Query(ge=0), user: dict = Depends(require_session),
    ):
        # Checked every time, so that a login or a right that ends also ends the video
        require_camera_access(user, guard_id)
        video = live_videos.find(remote.line_of(request), guard_id, id)
        live_watched[guard_id] = time.monotonic()
        parts = None if video is None else video.take(after)
        if parts is None:
            raise HTTPException(status_code=410, detail="This live video has ended.")
        content = {"parts": [[number, kind, base64.b64encode(data).decode()] for number, kind, data in parts]}
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    @app.get("/guards/{guard_id}/timeline")
    def get_timeline(
        guard_id: str,
        from_ts: Annotated[Moment, Query(alias="from")],
        to_ts: Annotated[Moment, Query(alias="to")],
        user: dict = Depends(require_session),
    ):
        require_camera_access(user, guard_id)
        if to_ts <= from_ts:
            raise HTTPException(status_code=422, detail="to must be after from")
        with connect() as db:
            seg_rows = db.execute(
                "SELECT id, started_at, ended_at, size_bytes, watermarked FROM segments "
                "WHERE guard_id = ? AND started_at < ? AND ended_at > ? ORDER BY started_at",
                (guard_id, to_ts, from_ts),
            ).fetchall()
            segments = describe_segments(db, guard_id, seg_rows)
            incidents = [
                inc
                for inc in group_incidents(db, [guard_id], from_ts, to_ts)
                if inc["ended_at"] > from_ts and inc["started_at"] < to_ts
            ]
        return {
            "guard_id": guard_id,
            "from": from_ts,
            "to": to_ts,
            "segments": segments,
            "incidents": incidents,
        }

    @app.get("/guards/{guard_id}/segments")
    def list_segments(
        guard_id: str,
        limit: Optional[int] = Query(default=None, ge=1),
        user: dict = Depends(require_session),
    ):
        """All recordings oldest first, or only the newest ones when a limit is given."""
        require_camera_access(user, guard_id)
        with connect() as db:
            rows = db.execute(
                "SELECT id, started_at, ended_at, size_bytes, watermarked FROM segments "
                "WHERE guard_id = ? ORDER BY started_at DESC LIMIT ?",
                (guard_id, -1 if limit is None else limit),
            ).fetchall()[::-1]
            return describe_segments(db, guard_id, rows)

    @app.get("/guards/{guard_id}/events")
    def list_events(guard_id: str, user: dict = Depends(require_session)):
        require_camera_access(user, guard_id)
        with connect() as db:
            rows = db.execute(
                "SELECT id, started_at, ended_at, score FROM events WHERE guard_id = ? ORDER BY started_at",
                (guard_id,),
            ).fetchall()
        return [{"id": r[0], "started_at": r[1], "ended_at": r[2], "score": r[3]} for r in rows]

    @app.get("/guards/{guard_id}/events/{event_id}/picture")
    def get_event_picture(guard_id: str, event_id: int, user: dict = Depends(require_session)):
        require_camera_access(user, guard_id)
        with connect() as db:
            event = db.execute(
                "SELECT started_at, ended_at FROM events WHERE id = ? AND guard_id = ?",
                (event_id, guard_id),
            ).fetchone()
            if event is None:
                raise HTTPException(status_code=404, detail="event not found")
            phone_pic = event_picture_path(guard_id, event[0])
            stamped_phone_pic = phone_pic.with_name(phone_pic.stem + "_stamped.jpg")
            if stamped_phone_pic.exists():
                return FileResponse(stamped_phone_pic, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
            if phone_pic.exists():
                camera = db.execute(
                    "SELECT d.label, r.name FROM devices d LEFT JOIN rooms r ON r.id = d.room_id WHERE d.guard_id = ?",
                    (guard_id,),
                ).fetchone()
                label, room_name = camera if camera else ("", None)
                raw_image = Image.open(phone_pic).convert("RGB")
                top_line = " · ".join(part for part in (label or guard_id, room_name) if part)
                time_line = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(event[0]))
                stamped = draw_watermark(raw_image, top_line, time_line)
                stamped_phone_pic.parent.mkdir(parents=True, exist_ok=True)
                stamped.save(stamped_phone_pic, "JPEG", quality=SNAPSHOT_QUALITY)
                return FileResponse(stamped_phone_pic, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
            seg = db.execute(
                "SELECT path, started_at FROM segments "
                "WHERE guard_id = ? AND started_at < ? AND ended_at > ? ORDER BY started_at LIMIT 1",
                (guard_id, event[1], event[0]),
            ).fetchone()
            camera = db.execute(
                "SELECT d.label, r.name FROM devices d LEFT JOIN rooms r ON r.id = d.room_id WHERE d.guard_id = ?",
                (guard_id,),
            ).fetchone()
        if seg is None or not Path(seg[0]).exists():
            raise HTTPException(status_code=404, detail="no footage covers this event")
        cached = data_dir / "event_pictures" / f"event_{event_id}_stamped.jpg"
        if cached.exists():
            return FileResponse(cached, media_type="image/jpeg")
        offset_s = max(0.0, (event[0] + event[1]) / 2.0 - seg[1])
        if not extract_event_picture(Path(seg[0]), offset_s, cached):
            raise HTTPException(status_code=404, detail="could not extract event picture")
        image = Image.open(cached).convert("RGB")
        label, room_name = camera if camera else ("", None)
        top_line = " · ".join(part for part in (label or guard_id, room_name) if part)
        time_line = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((event[0] + event[1]) / 2.0))
        stamped = draw_watermark(image, top_line, time_line)
        stamped.save(cached, "JPEG", quality=SNAPSHOT_QUALITY)
        return FileResponse(cached, media_type="image/jpeg")

    # Clips. They are copies of the footage with the label and time as subtitles, so nothing is encoded.

    clip_dir = data_dir / "event_clips"
    clip_locks: dict[str, threading.Lock] = {}
    clip_locks_guard = threading.Lock()

    @contextmanager
    def clip_lock(path: Path) -> Iterator[None]:
        """Lets one request prepare a file while others that want the same file wait for it."""
        with clip_locks_guard:
            lock = clip_locks.setdefault(str(path), threading.Lock())
        with lock:
            yield

    def footage_pieces(guard_id: str, windows: list[tuple[float, float]]) -> list[ClipPiece]:
        pieces = []
        with connect() as db:
            for start, end in windows:
                rows = db.execute(
                    "SELECT path, started_at, ended_at, watermarked FROM segments "
                    "WHERE guard_id = ? AND started_at < ? AND ended_at > ? ORDER BY started_at",
                    (guard_id, end, start),
                ).fetchall()
                for path, seg_start, seg_end, stamped in rows:
                    piece_start, piece_end = max(start, seg_start), min(end, seg_end)
                    if Path(path).exists() and piece_end > piece_start:
                        pieces.append(
                            ClipPiece(
                                Path(path), piece_start - seg_start, piece_end - piece_start, piece_start, bool(stamped)
                            )
                        )
        return pieces

    def camera_line(guard_id: str) -> str:
        with connect() as db:
            row = db.execute(
                "SELECT d.label, r.name FROM devices d LEFT JOIN rooms r ON r.id = d.room_id WHERE d.guard_id = ?",
                (guard_id,),
            ).fetchone()
        label, room_name = row if row else ("", None)
        return " · ".join(part for part in (label or guard_id, room_name) if part)

    def event_windows(guard_id: str, event_id: int, to_ts: Optional[float]) -> list[tuple[float, float]]:
        """The parts of time an event shows. With to_ts it includes the later events of the same incident."""
        with connect() as db:
            event = db.execute(
                "SELECT started_at, ended_at FROM events WHERE id = ? AND guard_id = ?", (event_id, guard_id)
            ).fetchone()
            if event is None:
                raise HTTPException(status_code=404, detail="event not found")
            if to_ts is None:
                return clip_windows([event])
            events = db.execute(
                "SELECT started_at, ended_at FROM events WHERE guard_id = ? AND started_at BETWEEN ? AND ?",
                (guard_id, event[0], max(event[0], to_ts)),
            ).fetchall()
        return clip_windows(events)

    def footage_key(pieces: list[ClipPiece], extra: str = "") -> str:
        """Names a file by the footage inside, so it is made again when more footage arrives."""
        content = json.dumps([[str(p.path), round(p.offset_s, 3), round(p.duration_s, 3), p.stamped] for p in pieces])
        return hashlib.sha256((content + extra).encode("utf-8")).hexdigest()[:24]

    def prepared_clip(guard_id: str, windows: list[tuple[float, float]]) -> tuple[Path, list[tuple[float, float, float]]]:
        """Returns the clip and the spans of time its subtitles describe."""
        pieces = footage_pieces(guard_id, windows)
        if not pieces:
            raise HTTPException(status_code=404, detail="no footage covers this time")
        key = footage_key(pieces)
        cached = clip_dir / guard_id / f"{key}.mp4"
        spans_file = cached.with_suffix(".json")
        with clip_lock(cached):
            if cached.exists() and spans_file.exists():
                os.utime(cached)
                os.utime(spans_file)
                return cached, [tuple(span) for span in json.loads(spans_file.read_text(encoding="utf-8"))]
            early = copy_clip(pieces, cached)
            if early is None:
                raise HTTPException(status_code=503, detail="could not prepare the clip")
            spans = []
            position = 0.0
            for piece, early_s in zip(pieces, early):
                if not piece.stamped:
                    spans.append((position, piece.starts_at - early_s, piece.duration_s + early_s))
                position += piece.duration_s + early_s
            spans_file.write_text(json.dumps(spans), encoding="utf-8")
            prune_clips(clip_dir, cached)
        return cached, spans

    # One export at a time, so several downloads cannot take the whole processor
    export_lock = threading.Lock()

    def saved_video(
        guard_id: str, pieces: list[ClipPiece], progress: Optional[Callable[[float], None]] = None
    ) -> Path:
        """Returns the file for a download: the footage with the label and time drawn into the picture."""
        if not pieces:
            raise HTTPException(status_code=404, detail="no footage covers this time")
        label = camera_line(guard_id)
        # A renamed camera gets a new file
        target = clip_dir / guard_id / f"save_{footage_key(pieces, label)}.mp4"
        with clip_lock(target):
            if target.exists():
                os.utime(target)
                return target
            with export_lock:
                if not export_clip(pieces, target, label, progress):
                    raise HTTPException(status_code=503, detail="could not prepare the video")
            prune_clips(clip_dir, target)
        return target

    def prepare_clips() -> None:
        """Makes the clips of new events as soon as their footage is stored, so they open without a wait."""
        while True:
            guard_id, start, end = clip_queue.get()
            try:
                with connect() as db:
                    incidents = [
                        incident
                        for incident in group_incidents(db, [guard_id], start - CLIP_PAD_S, end + CLIP_PAD_S)
                        if incident["footage_ready"]
                        and incident["started_at"] - CLIP_PAD_S < end
                        and incident["ended_at"] + CLIP_PAD_S > start
                    ]
                for incident in incidents:
                    prepared_clip(guard_id, event_windows(guard_id, incident["id"], incident["ended_at"]))
            except HTTPException:
                # The clip is tried again when it is opened
                pass
            except Exception:
                log.exception("Could not prepare a clip")
            finally:
                clip_queue.task_done()

    app.state.clip_queue = clip_queue
    threading.Thread(target=prepare_clips, name="clip-preparation", daemon=True).start()

    @app.get("/guards/{guard_id}/events/{event_id}/video")
    def get_event_video(
        guard_id: str,
        event_id: int,
        to_ts: Optional[Moment] = Query(default=None, alias="to"),
        download: bool = False,
        user: dict = Depends(require_session),
    ):
        require_camera_access(user, guard_id)
        windows = event_windows(guard_id, event_id, to_ts)
        # The clip grows while its footage arrives, so a browser must not keep an earlier one
        headers = {"Cache-Control": "private, no-cache"}
        if download:
            clip = saved_video(guard_id, footage_pieces(guard_id, windows))
            headers["Content-Disposition"] = f'attachment; filename="{guard_id}_event_{event_id}.mp4"'
        else:
            clip = prepared_clip(guard_id, windows)[0]
        return FileResponse(clip, media_type="video/mp4", headers=headers)

    @app.get("/guards/{guard_id}/events/{event_id}/subtitles.vtt")
    def get_event_subtitles(
        guard_id: str,
        event_id: int,
        to_ts: Optional[Moment] = Query(default=None, alias="to"),
        user: dict = Depends(require_session),
    ):
        require_camera_access(user, guard_id)
        spans = prepared_clip(guard_id, event_windows(guard_id, event_id, to_ts))[1]
        return RawResponse(
            subtitle_cues(spans, camera_line(guard_id)),
            media_type="text/vtt; charset=utf-8",
            headers={"Cache-Control": "private, no-cache"},
        )

    def check_range(from_ts: float, to_ts: float) -> None:
        if to_ts <= from_ts:
            raise HTTPException(status_code=422, detail="to must be after from")
        if to_ts - from_ts > 6 * 60 * 60:
            raise HTTPException(status_code=422, detail="selected range cannot exceed 6 hours")

    @app.get("/guards/{guard_id}/range/video")
    def get_range_video(
        guard_id: str,
        from_ts: Annotated[Moment, Query(alias="from")],
        to_ts: Annotated[Moment, Query(alias="to")],
        download: bool = True,
        user: dict = Depends(require_session),
    ):
        require_camera_access(user, guard_id)
        check_range(from_ts, to_ts)
        if not download:
            return FileResponse(prepared_clip(guard_id, [(from_ts, to_ts)])[0], media_type="video/mp4")
        path = saved_video(guard_id, footage_pieces(guard_id, [(from_ts, to_ts)]))
        headers = {"Content-Disposition": f'attachment; filename="{guard_id}_range.mp4"'}
        return FileResponse(path, media_type="video/mp4", headers=headers)

    range_jobs: dict[tuple, dict] = {}
    range_jobs_lock = threading.Lock()

    @app.post("/guards/{guard_id}/range/prepare")
    def prepare_range_video(
        guard_id: str,
        from_ts: Annotated[Moment, Query(alias="from")],
        to_ts: Annotated[Moment, Query(alias="to")],
        user: dict = Depends(require_session),
    ):
        """
        Starts making the video of a range, or reports how far it is. The viewer asks until it is ready
        and downloads it then, because a browser gives up on a request that stays silent for minutes.
        """
        require_camera_access(user, guard_id)
        check_range(from_ts, to_ts)
        key = (guard_id, from_ts, to_ts)

        def work(job: dict) -> None:
            try:
                saved_video(guard_id, footage_pieces(guard_id, [(from_ts, to_ts)]), lambda part: job.update(done=part))
                job["state"] = "ready"
            except HTTPException as error:
                job.update(state="error", detail=error.detail)
            except Exception:
                log.exception("Could not prepare a download")
                job.update(state="error", detail="could not prepare the video")

        with range_jobs_lock:
            job = range_jobs.get(key)
            if job is None:
                job = range_jobs[key] = {"state": "running", "done": 0.0}
                threading.Thread(target=work, args=(job,), name="range-export", daemon=True).start()
            elif job["state"] != "running":
                # The result is reported once, so a later request can start again
                del range_jobs[key]
            return {"state": job["state"], "percent": math.floor(100 * job["done"]), "detail": job.get("detail")}

    @app.get("/guards/{guard_id}/segments/{segment_id}/video")
    def get_video(
        guard_id: str,
        segment_id: int,
        download: bool = False,
        user: dict = Depends(require_session),
    ):
        require_camera_access(user, guard_id)
        with connect() as db:
            row = db.execute(
                "SELECT path, started_at, ended_at, watermarked FROM segments WHERE id = ? AND guard_id = ?",
                (segment_id, guard_id),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="segment not found")
        path = Path(row[0])
        headers = {}
        if download:
            # Footage stamped by an older version already shows the label and time
            if not row[3]:
                path = saved_video(guard_id, [ClipPiece(path, 0.0, row[2] - row[1], row[1])])
            filename = f"{guard_id}_{time.strftime('%Y%m%d_%H%M%S', time.localtime(row[1]))}_{segment_id}.mp4"
            headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        return FileResponse(path, media_type="video/mp4", headers=headers)

    @app.get("/guards/{guard_id}/segments/{segment_id}/subtitles.vtt")
    def get_segment_subtitles(guard_id: str, segment_id: int, user: dict = Depends(require_session)):
        require_camera_access(user, guard_id)
        with connect() as db:
            row = db.execute(
                "SELECT s.started_at, s.ended_at, d.label, r.name, s.watermarked "
                "FROM segments s LEFT JOIN devices d ON d.guard_id = s.guard_id "
                "LEFT JOIN rooms r ON r.id = d.room_id "
                "WHERE s.id = ? AND s.guard_id = ?",
                (segment_id, guard_id),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="segment not found")

        label = " · ".join(part for part in (row[2] or guard_id, row[3]) if part)
        # Footage stamped by an older version already shows the label and time
        text = subtitle_cues([] if row[4] else [(0.0, row[0], row[1] - row[0])], label)
        return RawResponse(text, media_type="text/vtt; charset=utf-8", headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/app/proof")
    def prove_to_app(challenge: str = Query(..., pattern=r"^[A-Za-z0-9_-]{43}$")):
        """
        Proves to the Viewer app that this is its home server, before the app sends a login. It needs no
        login itself and tells nothing secret: the public key and the hash of the public viewer page.
        """
        viewer_sha256 = hashlib.sha256((VIEWER_DIR / "index.html").read_bytes()).hexdigest()
        try:
            with connect() as db:
                key = keys.server_key(db)
            signature = keys.short_signature(key, keys.app_proof_text(challenge, viewer_sha256).encode())
            public_key = keys.public_key_text(key)
        except (ImportError, ValueError):
            log.exception("Could not use the server's key")
            raise HTTPException(status_code=503, detail="The home server cannot use its key.")
        return {
            "key": public_key,
            "viewer_sha256": viewer_sha256,
            "signature": base64.urlsafe_b64encode(signature).rstrip(b"=").decode(),
        }

    if VIEWER_DIR.exists():
        app.mount("/", StaticFiles(directory=VIEWER_DIR, html=True), name="viewer")

    # Last, when all requests are known
    remote_access.app = app
    remote_access.start_if_on()
    return app
