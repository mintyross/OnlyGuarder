"""Ingestion, timeline and admin API for the OnlyGuarder server."""

import hashlib
import hmac
import io
import json
import logging
import re
import secrets
import shutil
import sqlite3
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Literal, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

log = logging.getLogger("onlyguarder")
GUARD_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PAIRING_TTL_S = 600
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW_S = 600
SESSION_COOKIE = "onlyguarder_session"
SESSION_TTL_S = 12 * 3600
MIN_PASSWORD_LENGTH = 8
PBKDF2_ITERATIONS = 200_000
DEFAULT_ALERT_SCORE = 0.5
# Motion sensitivity positions the phones understand, set in the admin panel
MotionSensitivityLevel = Literal["low", "medium", "high", "maximum"]
DEFAULT_MOTION_SENSITIVITY = "medium"
MOVEMENT_ALERT_COOLDOWN_S = 60
# The live preview is a series of snapshots, one JPEG per camera, stamped by the server
SNAPSHOT_MAX_BYTES = 512 * 1024
SNAPSHOT_MAX_SIDE = 1920
SNAPSHOT_QUALITY = 80
WATERMARK_FONT_SIZE = 22
ROOM_NAME_MAX = 40
CAMERA_LABEL_MAX = 40
DEFAULT_DATA_DIR = Path("./data")
ROOT_DIR = Path(__file__).resolve().parents[2]
VIEWER_DIR = ROOT_DIR / "viewer"
ADMIN_PAGE = Path(__file__).with_name("admin.html")

SCHEMA = """
CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guard_id TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL NOT NULL,
    size_bytes INTEGER NOT NULL,
    path TEXT NOT NULL,
    uploaded_at REAL NOT NULL,
    UNIQUE (guard_id, started_at)
);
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
    motion_sensitivity TEXT NOT NULL DEFAULT 'medium'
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
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS heartbeats (
    guard_id TEXT PRIMARY KEY,
    last_seen REAL NOT NULL,
    battery INTEGER NOT NULL,
    queue_size INTEGER NOT NULL,
    recording INTEGER NOT NULL DEFAULT 1,
    moving INTEGER NOT NULL DEFAULT 0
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


class PairingCompletion(BaseModel):
    guard_id: str
    code: str = Field(min_length=6, max_length=6)


class AdminSettings(BaseModel):
    # None means no storage limit
    quota_bytes: Optional[int] = Field(default=None, ge=0)
    ntfy_url: str = Field(default="", max_length=300, pattern=r"^(https?://\S+)?$")
    alert_min_score: float = Field(default=DEFAULT_ALERT_SCORE, ge=0, le=1)
    # Omitted means keep the saved token; an empty string removes it
    telegram_bot_token: Optional[str] = Field(
        default=None, max_length=100, pattern=r"^(\d+:[A-Za-z0-9_-]{20,})?$"
    )
    telegram_chat_id: str = Field(default="", max_length=20, pattern=r"^(-?\d+)?$")


class SensitivityRequest(BaseModel):
    motion_sensitivity: MotionSensitivityLevel


class ControlRequest(BaseModel):
    recording: bool
    # None keeps the phone's current recording size
    resolution: Optional[Literal["SD", "HD", "FULL_HD"]] = None


class MovementEvent(BaseModel):
    started_at: float
    ended_at: float


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class SetupRequest(BaseModel):
    setup_code: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class RoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=ROOM_NAME_MAX)


class CameraSetup(BaseModel):
    label: str = Field(default="", max_length=CAMERA_LABEL_MAX)
    # None means the camera is not placed in any room
    room_id: Optional[int] = None
    general_view: bool = False


class MotionEvent(BaseModel):
    started_at: float
    ended_at: float
    score: float = Field(ge=0, le=1)


def hash_token(token: str) -> str:
    """Devices and sessions are stored by token hash, so a leaked database does not reveal working tokens."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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


def ntfy_sender(topic_url: str) -> Callable[[str, str], None]:
    """Posts an alert to a self-hosted ntfy topic."""

    def send(title: str, message: str) -> None:
        request = urllib.request.Request(
            topic_url,
            data=message.encode("utf-8"),
            headers={"Title": title},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10):
            pass

    return send


TELEGRAM_API = "https://api.telegram.org"


def send_telegram(bot_token: str, chat_id: str, text: str) -> None:
    """Sends a text-only alert through the Telegram Bot API. Footage is never sent this way."""
    body = json.dumps({"chat_id": chat_id, "text": text[:4000]}).encode("utf-8")
    request = urllib.request.Request(
        f"{TELEGRAM_API}/bot{bot_token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10):
        pass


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


def create_app(
    data_dir: Optional[Path] = None,
    guard_tokens: Optional[dict] = None,
    admin_password: Optional[str] = None,
    notify: Optional[Callable[[str, str], None]] = None,
    pairing_ttl_s: int = PAIRING_TTL_S,
) -> FastAPI:
    """
    Builds the app. Everything the owner changes is stored in the database and set from the admin panel.
    The parameters guard_tokens, admin_password and notify exist for tests only.
    """
    data_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR

    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "onlyguarder.sqlite3"
    setup = sqlite3.connect(db_path)
    setup.executescript(SCHEMA)
    # Databases created before the recording flag existed get the column added
    heartbeat_columns = {row[1] for row in setup.execute("PRAGMA table_info(heartbeats)")}
    if "recording" not in heartbeat_columns:
        setup.execute("ALTER TABLE heartbeats ADD COLUMN recording INTEGER NOT NULL DEFAULT 1")
    if "moving" not in heartbeat_columns:
        setup.execute("ALTER TABLE heartbeats ADD COLUMN moving INTEGER NOT NULL DEFAULT 0")
    device_columns = {row[1] for row in setup.execute("PRAGMA table_info(devices)")}
    if "motion_sensitivity" not in device_columns:
        setup.execute("ALTER TABLE devices ADD COLUMN motion_sensitivity TEXT NOT NULL DEFAULT 'medium'")
    if "label" not in device_columns:
        setup.execute("ALTER TABLE devices ADD COLUMN label TEXT NOT NULL DEFAULT ''")
    if "room_id" not in device_columns:
        setup.execute("ALTER TABLE devices ADD COLUMN room_id INTEGER")
    if "general_view" not in device_columns:
        setup.execute("ALTER TABLE devices ADD COLUMN general_view INTEGER NOT NULL DEFAULT 0")
    # What the owner asked for on the phone. The phone reads it from the heartbeat reply and applies it.
    if "desired_recording" not in device_columns:
        setup.execute("ALTER TABLE devices ADD COLUMN desired_recording INTEGER NOT NULL DEFAULT 1")
    if "desired_resolution" not in device_columns:
        setup.execute("ALTER TABLE devices ADD COLUMN desired_resolution TEXT")
    setup.commit()
    setup.close()

    @contextmanager
    def connect() -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(db_path)
        try:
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
        if not GUARD_ID_PATTERN.match(guard_id):
            raise HTTPException(status_code=400, detail="invalid guard id")

    def check_guard(guard_id: str, token: Optional[str]) -> None:
        validate_guard_id(guard_id)
        if token is None:
            raise HTTPException(status_code=401, detail="invalid device token")
        with connect() as db:
            row = db.execute("SELECT token_hash FROM devices WHERE guard_id = ?", (guard_id,)).fetchone()
        if row is None or not hmac.compare_digest(row[0], hash_token(token)):
            raise HTTPException(status_code=401, detail="invalid device token")

    def is_logged_in(request: Request) -> bool:
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            return False
        with connect() as db:
            row = db.execute(
                "SELECT expires_at FROM sessions WHERE token_hash = ?", (hash_token(token),)
            ).fetchone()
        return row is not None and row[0] > time.time()

    def require_session(request: Request) -> None:
        if not is_logged_in(request):
            raise HTTPException(status_code=401, detail="log in to the admin panel")

    def start_session(response: Response, db: sqlite3.Connection) -> None:
        token = secrets.token_urlsafe(32)
        db.execute(
            "INSERT INTO sessions (token_hash, expires_at) VALUES (?, ?)",
            (hash_token(token), time.time() + SESSION_TTL_S),
        )
        # No Secure flag, because the home LAN is served over plain HTTP.
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=SESSION_TTL_S,
            httponly=True,
            samesite="strict",
            path="/",
        )

    def get_quota(db: sqlite3.Connection) -> Optional[int]:
        value = get_setting(db, "storage_quota_bytes")
        return int(value) if value else None

    def enforce_quota() -> None:
        """Deletes the oldest segments until the footage fits the quota."""
        with connect() as db:
            quota = get_quota(db)
            if quota is None:
                return
            total = db.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM segments").fetchone()[0]
            rows = db.execute("SELECT id, path, size_bytes FROM segments ORDER BY started_at").fetchall()
            for segment_id, path, size in rows:
                if total <= quota:
                    break
                db.execute("DELETE FROM segments WHERE id = ?", (segment_id,))
                Path(path).unlink(missing_ok=True)
                total -= size

    def read_settings(db: sqlite3.Connection) -> dict:
        used = db.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM segments").fetchone()[0]
        return {
            "quota_bytes": get_quota(db),
            "used_bytes": used,
            "ntfy_url": get_setting(db, "ntfy_url") or "",
            "alert_min_score": float(get_setting(db, "alert_min_score") or DEFAULT_ALERT_SCORE),
            "telegram_chat_id": get_setting(db, "telegram_chat_id") or "",
            # The token itself is never sent back, only whether one is saved
            "telegram_bot_token_set": bool(get_setting(db, "telegram_bot_token")),
        }

    with connect() as db:
        # Tests can set the password directly. In a real install the owner sets it with the setup code.
        if admin_password is not None and get_setting(db, "admin_password_hash") is None:
            set_setting(db, "admin_password_hash", hash_password(admin_password))
        # Devices given in tests are paired without a code
        for seeded_id, seeded_token in (guard_tokens or {}).items():
            db.execute(
                "INSERT OR REPLACE INTO devices (guard_id, token_hash, created_at) VALUES (?, ?, ?)",
                (seeded_id, hash_token(seeded_token), time.time()),
            )
        needs_setup = get_setting(db, "admin_password_hash") is None

    # The setup code is printed at each start until the password is set, so only someone
    # with access to the server's log can take the first setup.
    setup_state = {"code": None}
    if needs_setup:
        setup_state["code"] = secrets.token_urlsafe(9)
        log.warning(
            "No admin password is set yet. Open /admin and enter this setup code: %s",
            setup_state["code"],
        )

    failed_pairings: list = []
    failed_logins: list = []
    last_movement_alert: dict = {}

    def send_alert(title: str, message: str) -> None:
        # The test sender replaces every channel, so tests never reach the network
        if notify is not None:
            send_quietly(notify, title, message)
            return
        with connect() as db:
            ntfy_url = get_setting(db, "ntfy_url") or ""
            bot_token = get_setting(db, "telegram_bot_token") or ""
            chat_id = get_setting(db, "telegram_chat_id") or ""
        # ntfy comes first. Telegram is the fallback when ntfy is off or fails
        if ntfy_url:
            try:
                ntfy_sender(ntfy_url)(title, message)
                return
            except Exception:
                log.warning("Could not send the alert to ntfy, trying Telegram")
        if bot_token and chat_id:
            try:
                send_telegram(bot_token, chat_id, f"{title}\n{message}")
            except Exception as error:
                # Only the error type is logged, so the bot token never reaches the log
                log.warning("Could not send the alert to Telegram (%s)", type(error).__name__)

    app = FastAPI(title="OnlyGuarder server")
    app.state.setup_code = setup_state["code"]

    # Admin panel and login

    @app.get("/admin")
    def admin_page():
        return FileResponse(ADMIN_PAGE, media_type="text/html")

    @app.get("/admin/status")
    def admin_status(request: Request):
        with connect() as db:
            configured = get_setting(db, "admin_password_hash") is not None
        return {"configured": configured, "logged_in": is_logged_in(request)}

    @app.post("/admin/setup")
    def admin_setup(body: SetupRequest, response: Response):
        with connect() as db:
            if get_setting(db, "admin_password_hash") is not None:
                raise HTTPException(status_code=409, detail="the admin password is already set")
        expected = setup_state["code"]
        if expected is None or not hmac.compare_digest(expected, body.setup_code):
            raise HTTPException(status_code=401, detail="wrong setup code")
        with connect() as db:
            set_setting(db, "admin_password_hash", hash_password(body.password))
            start_session(response, db)
        setup_state["code"] = None
        app.state.setup_code = None
        return {"ok": True}

    @app.post("/admin/login")
    def admin_login(body: LoginRequest, response: Response):
        now = time.time()
        # Repeated wrong passwords lock logins for a while, so the password cannot be guessed
        failed_logins[:] = [t for t in failed_logins if now - t < LOCKOUT_WINDOW_S]
        if len(failed_logins) >= MAX_FAILED_ATTEMPTS:
            raise HTTPException(status_code=429, detail="too many failed attempts, try later")
        with connect() as db:
            stored = get_setting(db, "admin_password_hash")
            if stored is None or not verify_password(body.password, stored):
                failed_logins.append(now)
                raise HTTPException(status_code=401, detail="wrong password")
            start_session(response, db)
        return {"ok": True}

    @app.post("/admin/logout")
    def admin_logout(request: Request, response: Response):
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            with connect() as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"ok": True}

    @app.get("/admin/settings", dependencies=[Depends(require_session)])
    def get_admin_settings():
        with connect() as db:
            return read_settings(db)

    @app.put("/admin/settings", dependencies=[Depends(require_session)])
    def put_admin_settings(body: AdminSettings):
        with connect() as db:
            set_setting(db, "storage_quota_bytes", "" if body.quota_bytes is None else str(body.quota_bytes))
            set_setting(db, "ntfy_url", body.ntfy_url.strip())
            set_setting(db, "alert_min_score", str(body.alert_min_score))
            if body.telegram_bot_token is not None:
                set_setting(db, "telegram_bot_token", body.telegram_bot_token.strip())
            set_setting(db, "telegram_chat_id", body.telegram_chat_id.strip())
        enforce_quota()
        with connect() as db:
            return read_settings(db)

    @app.get("/admin/guards", dependencies=[Depends(require_session)])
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

    @app.put("/admin/guards/{guard_id}/sensitivity", dependencies=[Depends(require_session)])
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

    @app.get("/admin/rooms", dependencies=[Depends(require_session)])
    def list_rooms():
        with connect() as db:
            rows = db.execute("SELECT id, name FROM rooms ORDER BY name COLLATE NOCASE").fetchall()
        return [{"id": r[0], "name": r[1]} for r in rows]

    @app.post("/admin/rooms", dependencies=[Depends(require_session)])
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

    @app.delete("/admin/rooms/{room_id}", dependencies=[Depends(require_session)])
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

    @app.put("/admin/guards/{guard_id}/setup", dependencies=[Depends(require_session)])
    def camera_setup(guard_id: str, body: CameraSetup):
        validate_guard_id(guard_id)
        label = body.label.strip()
        if body.general_view and body.room_id is None:
            raise HTTPException(status_code=422, detail="a general view needs a room")
        with connect() as db:
            if body.room_id is not None:
                if db.execute("SELECT 1 FROM rooms WHERE id = ?", (body.room_id,)).fetchone() is None:
                    raise HTTPException(status_code=422, detail="unknown room")
            cursor = db.execute(
                "UPDATE devices SET label = ?, room_id = ?, general_view = ? WHERE guard_id = ?",
                (label, body.room_id, int(body.general_view), guard_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="unknown guard")
            if body.general_view:
                # Only one general view per room, so the room card always has one camera to show
                db.execute(
                    "UPDATE devices SET general_view = 0 WHERE room_id = ? AND guard_id != ?",
                    (body.room_id, guard_id),
                )
        return {
            "guard_id": guard_id,
            "label": label,
            "room_id": body.room_id,
            "general_view": body.general_view,
        }

    @app.put("/admin/guards/{guard_id}/control", dependencies=[Depends(require_session)])
    def admin_control(guard_id: str, body: ControlRequest):
        validate_guard_id(guard_id)
        with connect() as db:
            cursor = db.execute(
                "UPDATE devices SET desired_recording = ?, desired_resolution = ? WHERE guard_id = ?",
                (int(body.recording), body.resolution, guard_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="unknown guard")
        return {"recording": body.recording, "resolution": body.resolution}

    @app.delete("/admin/guards/{guard_id}", dependencies=[Depends(require_session)])
    def remove_guard(guard_id: str):
        validate_guard_id(guard_id)
        with connect() as db:
            # Deleting the device row revokes its token, so the phone is refused from now on.
            # Recorded footage stays and is removed later by the storage quota, as for any guard.
            cursor = db.execute("DELETE FROM devices WHERE guard_id = ?", (guard_id,))
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="unknown guard")
            db.execute("DELETE FROM heartbeats WHERE guard_id = ?", (guard_id,))
            db.execute("DELETE FROM movements WHERE guard_id = ?", (guard_id,))
        (data_dir / "snapshots" / f"{guard_id}.jpg").unlink(missing_ok=True)
        return {"removed": guard_id}

    @app.post("/admin/pairing-codes", dependencies=[Depends(require_session)])
    def create_pairing_code(body: PairingRequest):
        validate_guard_id(body.guard_id)
        code = f"{secrets.randbelow(1_000_000):06d}"
        with connect() as db:
            db.execute("DELETE FROM pairing_codes WHERE guard_id = ?", (body.guard_id,))
            db.execute(
                "INSERT INTO pairing_codes (code, guard_id, expires_at) VALUES (?, ?, ?)",
                (code, body.guard_id, time.time() + pairing_ttl_s),
            )
        return {"code": code, "expires_in_seconds": pairing_ttl_s}

    # Device pairing and ingestion

    @app.post("/pairing/complete")
    def complete_pairing(body: PairingCompletion):
        validate_guard_id(body.guard_id)
        now = time.time()
        failed_pairings[:] = [t for t in failed_pairings if now - t < LOCKOUT_WINDOW_S]
        if len(failed_pairings) >= MAX_FAILED_ATTEMPTS:
            raise HTTPException(status_code=429, detail="too many failed attempts, try later")
        with connect() as db:
            row = db.execute(
                "SELECT code FROM pairing_codes WHERE guard_id = ? AND expires_at > ?",
                (body.guard_id, now),
            ).fetchone()
            if row is None or not hmac.compare_digest(row[0], body.code):
                failed_pairings.append(now)
                raise HTTPException(status_code=401, detail="invalid or expired code")
            # A code works once
            db.execute("DELETE FROM pairing_codes WHERE guard_id = ?", (body.guard_id,))
            token = secrets.token_urlsafe(32)
            db.execute(
                "INSERT OR REPLACE INTO devices (guard_id, token_hash, created_at) VALUES (?, ?, ?)",
                (body.guard_id, hash_token(token), now),
            )
        return {"guard_id": body.guard_id, "device_token": token}

    @app.post("/guards/{guard_id}/segments")
    def upload_segment(
        guard_id: str,
        started_at: float = Form(...),
        ended_at: float = Form(...),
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
        partial = target.with_name(target.name + ".part")
        with partial.open("wb") as out:
            shutil.copyfileobj(file.file, out)
        partial.replace(target)  # rename is atomic, so a half-written file is never listed

        with connect() as db:
            cursor = db.execute(
                "INSERT INTO segments (guard_id, started_at, ended_at, size_bytes, path, uploaded_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (guard_id, started_at, ended_at, target.stat().st_size, str(target), time.time()),
            )
        segment_id = cursor.lastrowid
        enforce_quota()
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

        if body.score >= min_score:
            when = time.strftime("%H:%M:%S", time.localtime(body.started_at))
            send_alert(f"Motion: {guard_id}", f"Motion at {when}, score {body.score:.2f}")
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
                "SELECT motion_sensitivity, desired_recording, desired_resolution FROM devices WHERE guard_id = ?",
                (guard_id,),
            ).fetchone()
        # Each phone gets its own sensitivity, which the admin panel or the phone itself can change
        sensitivity = row[0] if row else DEFAULT_MOTION_SENSITIVITY
        recording = bool(row[1]) if row else True
        resolution = row[2] if row else None
        # The phone applies recording and resolution when they change, so the reply carries the current request
        return {
            "ok": True,
            "motion_sensitivity": sensitivity,
            "recording": recording,
            "resolution": resolution,
        }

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
        # At most one alert per phone per minute, so a phone that keeps shaking does not flood the owner
        now = time.time()
        if now - last_movement_alert.get(guard_id, 0.0) >= MOVEMENT_ALERT_COOLDOWN_S:
            last_movement_alert[guard_id] = now
            when = time.strftime("%H:%M:%S", time.localtime(body.started_at))
            send_alert(f"Camera moved: {guard_id}", f"The camera moved at {when}")
        return {"id": movement_id, "duplicate": False}

    @app.post("/guards/{guard_id}/snapshot")
    async def upload_snapshot(
        guard_id: str,
        request: Request,
        x_guard_token: Optional[str] = Header(default=None),
    ):
        check_guard(guard_id, x_guard_token)
        data = await request.body()
        if len(data) > SNAPSHOT_MAX_BYTES:
            raise HTTPException(status_code=413, detail="snapshot is too large")
        try:
            image = Image.open(io.BytesIO(data))
            if image.format != "JPEG":
                raise ValueError("not a JPEG")
            if max(image.size) > SNAPSHOT_MAX_SIDE:
                raise ValueError("snapshot is too large in pixels")
            image.load()
        except Exception:
            raise HTTPException(status_code=422, detail="snapshot must be a JPEG image")
        with connect() as db:
            row = db.execute(
                "SELECT d.label, r.name FROM devices d LEFT JOIN rooms r ON r.id = d.room_id "
                "WHERE d.guard_id = ?",
                (guard_id,),
            ).fetchone()
        label, room_name = row if row else ("", None)
        top_line = " · ".join(part for part in (label or guard_id, room_name) if part)
        time_line = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        stamped = draw_watermark(image, top_line, time_line)
        target_dir = data_dir / "snapshots"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{guard_id}.jpg"
        partial = target.with_name(target.name + ".part")
        stamped.save(partial, "JPEG", quality=SNAPSHOT_QUALITY)
        partial.replace(target)  # rename is atomic, so a half-written image is never served
        return {"ok": True}

    # Viewer read endpoints. These need the admin login, so footage is not open to the whole LAN.

    @app.get("/layout", dependencies=[Depends(require_session)])
    def get_layout():
        with connect() as db:
            rooms = db.execute("SELECT id, name FROM rooms ORDER BY name COLLATE NOCASE").fetchall()
            cameras = db.execute(
                "SELECT d.guard_id, d.label, d.room_id, d.general_view, h.last_seen, h.recording, "
                "h.moving, d.motion_sensitivity, d.desired_recording, d.desired_resolution "
                "FROM devices d LEFT JOIN heartbeats h ON h.guard_id = d.guard_id ORDER BY d.guard_id"
            ).fetchall()

        def snapshot_time(guard_id: str) -> Optional[int]:
            path = data_dir / "snapshots" / f"{guard_id}.jpg"
            return int(path.stat().st_mtime) if path.exists() else None

        return {
            "rooms": [{"id": r[0], "name": r[1]} for r in rooms],
            "cameras": [
                {
                    "guard_id": c[0],
                    "label": c[1],
                    "room_id": c[2],
                    "general_view": bool(c[3]),
                    "last_seen": c[4],
                    "recording": None if c[5] is None else bool(c[5]),
                    "moving": None if c[6] is None else bool(c[6]),
                    "motion_sensitivity": c[7],
                    "desired_recording": bool(c[8]),
                    "desired_resolution": c[9],
                    "snapshot_at": snapshot_time(c[0]),
                }
                for c in cameras
            ],
        }

    @app.get("/guards/{guard_id}/snapshot", dependencies=[Depends(require_session)])
    def get_snapshot(guard_id: str):
        validate_guard_id(guard_id)
        target = data_dir / "snapshots" / f"{guard_id}.jpg"
        if not target.exists():
            raise HTTPException(status_code=404, detail="no snapshot yet")
        return FileResponse(target, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/guards/{guard_id}/segments", dependencies=[Depends(require_session)])
    def list_segments(guard_id: str):
        validate_guard_id(guard_id)
        with connect() as db:
            rows = db.execute(
                "SELECT s.id, s.started_at, s.ended_at, s.size_bytes, "
                "(SELECT COUNT(*) FROM events e WHERE e.guard_id = s.guard_id "
                " AND e.started_at < s.ended_at AND e.ended_at > s.started_at) AS motion_events "
                "FROM segments s WHERE s.guard_id = ? ORDER BY s.started_at",
                (guard_id,),
            ).fetchall()
        return [
            {
                "id": r[0],
                "started_at": r[1],
                "ended_at": r[2],
                "size_bytes": r[3],
                "motion_events": r[4],
            }
            for r in rows
        ]

    @app.get("/guards/{guard_id}/events", dependencies=[Depends(require_session)])
    def list_events(guard_id: str):
        validate_guard_id(guard_id)
        with connect() as db:
            rows = db.execute(
                "SELECT id, started_at, ended_at, score FROM events WHERE guard_id = ? ORDER BY started_at",
                (guard_id,),
            ).fetchall()
        return [{"id": r[0], "started_at": r[1], "ended_at": r[2], "score": r[3]} for r in rows]

    @app.get("/guards/{guard_id}/segments/{segment_id}/video", dependencies=[Depends(require_session)])
    def get_video(guard_id: str, segment_id: int):
        validate_guard_id(guard_id)
        with connect() as db:
            row = db.execute(
                "SELECT path FROM segments WHERE id = ? AND guard_id = ?",
                (segment_id, guard_id),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="segment not found")
        return FileResponse(row[0], media_type="video/mp4")

    if VIEWER_DIR.exists():
        app.mount("/", StaticFiles(directory=VIEWER_DIR, html=True), name="viewer")

    return app
