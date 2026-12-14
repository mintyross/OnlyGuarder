"""Ingestion and timeline API for the OnlyGuarder server."""

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

log = logging.getLogger("onlyguarder")
GUARD_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PAIRING_TTL_S = 600
MAX_FAILED_PAIRINGS = 5
LOCKOUT_WINDOW_S = 600
VIEWER_DIR = Path(__file__).resolve().parents[2] / "viewer"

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
    created_at REAL NOT NULL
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
CREATE TABLE IF NOT EXISTS heartbeats (
    guard_id TEXT PRIMARY KEY,
    last_seen REAL NOT NULL,
    battery INTEGER NOT NULL,
    queue_size INTEGER NOT NULL
);
"""


class Heartbeat(BaseModel):
    battery: int = Field(ge=0, le=100)
    queue_size: int = Field(ge=0)


class PairingRequest(BaseModel):
    guard_id: str


class PairingCompletion(BaseModel):
    guard_id: str
    code: str = Field(min_length=6, max_length=6)


class StorageSettings(BaseModel):
    quota_bytes: int = Field(ge=0)


class MotionEvent(BaseModel):
    started_at: float
    ended_at: float
    score: float = Field(ge=0, le=1)


def hash_token(token: str) -> str:
    """Devices are stored by token hash, so a leaked database does not reveal working tokens."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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


def create_app(
    data_dir: Optional[Path] = None,
    guard_tokens: Optional[dict] = None,
    owner_token: Optional[str] = None,
    notify: Optional[Callable[[str, str], None]] = None,
    alert_min_score: Optional[float] = None,
    pairing_ttl_s: int = PAIRING_TTL_S,
) -> FastAPI:
    """Builds the app. Tests pass their own data directory, tokens and notifier."""
    data_dir = Path(data_dir or os.environ.get("ONLYGUARDER_DATA_DIR", "./data"))
    if guard_tokens is None:
        # Device tokens keyed by guard id. Pairing replaces this in a later slice.
        guard_tokens = json.loads(os.environ.get("ONLYGUARDER_GUARD_TOKENS", "{}"))
    if owner_token is None:
        # With no owner token configured, settings changes are refused entirely
        owner_token = os.environ.get("ONLYGUARDER_OWNER_TOKEN") or None
    if notify is None and os.environ.get("ONLYGUARDER_NTFY_URL"):
        notify = ntfy_sender(os.environ["ONLYGUARDER_NTFY_URL"])
    if alert_min_score is None:
        alert_min_score = float(os.environ.get("ONLYGUARDER_ALERT_SCORE", "0.5"))

    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "onlyguarder.sqlite3"
    setup = sqlite3.connect(db_path)
    setup.executescript(SCHEMA)
    setup.close()

    @contextmanager
    def connect() -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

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

    def check_owner(token: Optional[str]) -> None:
        if owner_token is None or token is None or not hmac.compare_digest(owner_token, token):
            raise HTTPException(status_code=401, detail="invalid owner token")

    def get_quota(db: sqlite3.Connection) -> Optional[int]:
        row = db.execute("SELECT value FROM settings WHERE key = 'storage_quota_bytes'").fetchone()
        return int(row[0]) if row else None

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

    # Tokens given in configuration are seeded as paired devices, for tests and manual setup
    with connect() as db:
        for seeded_id, seeded_token in guard_tokens.items():
            db.execute(
                "INSERT OR REPLACE INTO devices (guard_id, token_hash, created_at) VALUES (?, ?, ?)",
                (seeded_id, hash_token(seeded_token), time.time()),
            )

    failed_pairings: list = []

    app = FastAPI(title="OnlyGuarder server")

    @app.post("/pairing/codes")
    def create_pairing_code(body: PairingRequest, x_owner_token: Optional[str] = Header(default=None)):
        check_owner(x_owner_token)
        validate_guard_id(body.guard_id)
        code = f"{secrets.randbelow(1_000_000):06d}"
        with connect() as db:
            db.execute("DELETE FROM pairing_codes WHERE guard_id = ?", (body.guard_id,))
            db.execute(
                "INSERT INTO pairing_codes (code, guard_id, expires_at) VALUES (?, ?, ?)",
                (code, body.guard_id, time.time() + pairing_ttl_s),
            )
        return {"code": code, "expires_in_seconds": pairing_ttl_s}

    @app.post("/pairing/complete")
    def complete_pairing(body: PairingCompletion):
        validate_guard_id(body.guard_id)
        now = time.time()
        # Too many wrong codes in a row locks pairing for a while, so six digits cannot be guessed
        failed_pairings[:] = [t for t in failed_pairings if now - t < LOCKOUT_WINDOW_S]
        if len(failed_pairings) >= MAX_FAILED_PAIRINGS:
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

        if notify is not None and body.score >= alert_min_score:
            try:
                when = time.strftime("%H:%M:%S", time.localtime(body.started_at))
                notify(f"Motion: {guard_id}", f"Motion at {when}, score {body.score:.2f}")
            except Exception:
                # A failed alert must not reject the event, which is already stored
                log.exception("Could not send the motion alert")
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
                "INSERT INTO heartbeats (guard_id, last_seen, battery, queue_size) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(guard_id) DO UPDATE SET "
                "last_seen = excluded.last_seen, battery = excluded.battery, queue_size = excluded.queue_size",
                (guard_id, time.time(), body.battery, body.queue_size),
            )
        return {"ok": True}

    # Read endpoints have no authentication yet. They are reachable only on the home LAN
    # until the viewer login is added with the pairing slice.
    @app.get("/guards/{guard_id}/segments")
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

    @app.get("/guards/{guard_id}/events")
    def list_events(guard_id: str):
        validate_guard_id(guard_id)
        with connect() as db:
            rows = db.execute(
                "SELECT id, started_at, ended_at, score FROM events WHERE guard_id = ? ORDER BY started_at",
                (guard_id,),
            ).fetchall()
        return [{"id": r[0], "started_at": r[1], "ended_at": r[2], "score": r[3]} for r in rows]

    @app.get("/settings/storage")
    def get_storage():
        with connect() as db:
            quota = get_quota(db)
            used = db.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM segments").fetchone()[0]
        return {"quota_bytes": quota, "used_bytes": used}

    @app.put("/settings/storage")
    def put_storage(body: StorageSettings, x_owner_token: Optional[str] = Header(default=None)):
        check_owner(x_owner_token)
        with connect() as db:
            db.execute(
                "INSERT INTO settings (key, value) VALUES ('storage_quota_bytes', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(body.quota_bytes),),
            )
        enforce_quota()
        return get_storage()

    @app.get("/guards/{guard_id}/segments/{segment_id}/video")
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
