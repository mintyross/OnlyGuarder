"""
Footage must not get lost when the server is ended in the middle, when the disk is full, or when a phone sends twice. The
phone deletes its copy as soon as the server says that a recording is stored, so this promise is tried here.
"""
import hashlib
import io
import os
import random
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.main import create_app

ADMIN = "correct-horse-battery"
TOKEN = {"X-Guard-Token": "token-1"}
SERVER = Path(__file__).resolve().parents[1]
Disk = namedtuple("Disk", "total used free")


@pytest.fixture
def app(tmp_path):
    return create_app(data_dir=tmp_path, guard_tokens={"guard-1": "token-1"}, admin_password=ADMIN, admins_need_second_factor=False)


@pytest.fixture
def admin(app):
    client = TestClient(app)
    assert client.post("/login", json={"password": ADMIN}).status_code == 200
    return client


def send(client, start, content=b"footage"):
    return client.post(
        "/guards/guard-1/segments", data={"started_at": start, "ended_at": start + 60}, files={"file": ("a.mp4", content, "video/mp4")}, headers=TOKEN,
    )


def rows(folder):
    with closing(sqlite3.connect(folder / "onlyguarder.sqlite3")) as db:
        return db.execute("SELECT started_at, path, size_bytes FROM segments ORDER BY started_at").fetchall()


def test_a_recording_that_is_sent_several_times_at_once_is_stored_once(admin, tmp_path):
    content = os.urandom(2_000_000)
    with ThreadPoolExecutor(8) as phones:
        replies = list(phones.map(lambda _: send(admin, 1000, content), range(8)))
    assert [reply.status_code for reply in replies] == [200] * 8
    assert len({reply.json()["id"] for reply in replies}) == 1
    [(_, path, size)] = rows(tmp_path)
    assert Path(path).read_bytes() == content and size == len(content)
    assert [file.name for file in Path(path).parent.iterdir()] == ["1000.000.mp4"]


def test_half_stored_recordings_are_removed_at_the_next_start(app, admin, tmp_path):
    assert send(admin, 1000).status_code == 200
    half = tmp_path / "guards" / "guard-1" / "1060.000.mp4.0a1b2c3d.part"
    half.write_bytes(b"half")
    create_app(data_dir=tmp_path, guard_tokens={"guard-1": "token-1"}, admin_password=ADMIN)
    assert not half.exists() and len(rows(tmp_path)) == 1


@pytest.mark.skipif(os.name == "nt", reason="Windows refuses to replace a file while another thread replaces it")
def test_pictures_that_are_sent_at_the_same_time_do_not_disturb_each_other(admin, tmp_path):
    held = io.BytesIO()
    Image.effect_noise((320, 240), 50).convert("RGB").save(held, "JPEG")
    with ThreadPoolExecutor(8) as phones:
        replies = list(phones.map(lambda _: admin.post("/guards/guard-1/snapshot", content=held.getvalue(), headers=TOKEN), range(40)))
    assert {reply.status_code for reply in replies} == {200}
    assert [file.name for file in (tmp_path / "snapshots").iterdir()] == ["guard-1.jpg"]


@pytest.fixture
def disk(monkeypatch):
    """A disk with a size of its own, which fills only when the test says so."""
    state = {"free": 100 * 10**9}
    monkeypatch.setattr(main.shutil, "disk_usage", lambda _: Disk(10**12, 10**12 - state["free"], state["free"]))
    return state


def told(admin):
    return [item for item in admin.get("/notifications").json()["items"] if item["title"] == "The disk is full"]


def test_a_full_disk_refuses_recordings_until_there_is_room_and_says_so_once(admin, disk, tmp_path):
    assert send(admin, 1000).status_code == 200
    disk["free"] = main.DISK_RESERVE_BYTES
    # The phone keeps what gets this answer, and tries again. Nothing is deleted, because no limit was set
    assert [send(admin, start).status_code for start in (1060, 1120)] == [507, 507]
    assert len(told(admin)) == 1 and len(rows(tmp_path)) == 1
    assert admin.get("/stats?day_start=0").status_code == 200
    disk["free"] = 100 * 10**9
    assert send(admin, 1060).status_code == 200 and len(told(admin)) == 1
    disk["free"] = 0
    assert send(admin, 1120).status_code == 507 and len(told(admin)) == 2


def test_a_disk_that_is_nearly_full_is_not_told_again_and_again(admin, disk):
    for number, free in enumerate((0, 1.2, 0.9, 1.3, 0.5)):
        disk["free"] = int(free * main.DISK_RESERVE_BYTES)
        send(admin, 1000 + 60 * number)
    assert len(told(admin)) == 1


def test_a_limit_deletes_no_more_than_it_says_even_when_the_disk_is_full(admin, disk, tmp_path):
    settings = admin.get("/admin/settings").json()
    assert admin.put("/admin/settings", json={**settings, "quota_bytes": 5000}).status_code == 200
    for start in range(1000, 1600, 60):
        assert send(admin, start, b"x" * 1000).status_code == 200
    kept = [row[0] for row in rows(tmp_path)]
    assert kept == [1300, 1360, 1420, 1480, 1540]
    disk["free"] = 0
    assert send(admin, 2000, b"x" * 1000).status_code == 507
    assert [row[0] for row in rows(tmp_path)] == kept


def test_months_of_footage_are_answered_quickly(admin, tmp_path):
    """Before the indexes, one day of a camera took ten seconds here."""
    now = 1_800_000_000
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        db.executemany(
            "INSERT INTO segments (guard_id, started_at, ended_at, size_bytes, path, uploaded_at) VALUES ('guard-1', ?, ?, 1, '', ?)",
            ((now - 60 * n, now - 60 * n + 60, now) for n in range(80_000)),
        )
        db.executemany(
            "INSERT INTO events (guard_id, started_at, ended_at, score) VALUES ('guard-1', ?, ?, 0.5)", ((now - 240 * n, now - 240 * n + 90) for n in range(20_000)),
        )
    for path in (f"/guards/guard-1/timeline?from={now - 86400}&to={now}", "/guards/guard-1/segments", "/incidents?limit=60", f"/stats?day_start={now - 40000}", "/layout"):
        began = time.perf_counter()
        reply = admin.get(path)
        assert reply.status_code == 200
        # Far above what it takes, because a slow home server runs this too while it records
        assert time.perf_counter() - began < 8, path
    day = admin.get(f"/guards/guard-1/timeline?from={now - 86400}&to={now}").json()["segments"]
    assert len(day) == 1440
    # Counted the slow way for a few
    events = [(now - 240 * n, now - 240 * n + 90) for n in range(20_000)]
    for segment in day[::97]:
        assert segment["motion_events"] == sum(1 for start, end in events if start < segment["ended_at"] and end > segment["started_at"])


def test_incidents_that_are_kept_equal_those_made_from_the_start(admin, tmp_path):
    """Events come late, twice and out of order after a phone was offline."""
    chance = random.Random(5)
    moments = [chance.randrange(1000, 40_000) for _ in range(60)] + list(range(41_000, 60_000, 700)) + [1000, 30_000, 60_500]
    for start in moments:
        reply = admin.post("/guards/guard-1/events", json={"started_at": start, "ended_at": start + chance.randrange(1, 200), "score": chance.random()}, headers=TOKEN)
        assert reply.status_code == 200
        kept = admin.get("/incidents?limit=500").json()
        fresh = TestClient(create_app(data_dir=tmp_path, guard_tokens={"guard-1": "token-1"}, admin_password=ADMIN, admins_need_second_factor=False))
        if start % 5 == 0:
            assert fresh.post("/login", json={"password": ADMIN}).status_code == 200
            assert kept == fresh.get("/incidents?limit=500").json()
        assert kept[:3] == admin.get("/incidents?limit=3").json()


# The whole program, ended without a warning again and again

PROGRAM = """
import sys
from pathlib import Path
import uvicorn
from app import main
main.PBKDF2_ITERATIONS = 1000
app = main.create_app(data_dir=Path(sys.argv[1]), guard_tokens={f"guard-{n}": "token-1" for n in range(4)}, admin_password="correct-horse-battery")
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[2]), log_level="critical")
"""


def upload(port, guard, start, content):
    edge = "edge-of-the-parts"
    parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode() for name, value in (("started_at", start), ("ended_at", start + 60))]
    body = b"".join(parts) + f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="a.mp4"\r\n\r\n'.encode() + content + f"\r\n--{edge}--\r\n".encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/guards/{guard}/segments", data=body, headers={**TOKEN, "Content-Type": f"multipart/form-data; boundary={edge}"},
    )
    with urllib.request.urlopen(request, timeout=10) as reply:
        return reply.status == 200


def test_what_was_confirmed_survives_every_sudden_end(tmp_path):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    confirmed, over = {}, threading.Event()

    def phone(guard):
        number = 0
        while not over.is_set():
            start, content = 1000 + 60 * number, os.urandom(400_000)
            while not over.is_set():
                try:
                    if upload(port, guard, start, content):
                        confirmed[guard, start] = hashlib.sha256(content).digest()
                        break
                except (OSError, urllib.error.URLError):
                    time.sleep(0.02)
            number += 1

    phones = [threading.Thread(target=phone, args=(f"guard-{n}",)) for n in range(4)]
    for each in phones:
        each.start()
    try:
        for _ in range(4):
            before = len(confirmed)
            server = subprocess.Popen([sys.executable, "-c", PROGRAM, str(tmp_path), str(port)], cwd=SERVER)
            ends = time.monotonic() + 60
            while len(confirmed) < before + 20 and time.monotonic() < ends and server.poll() is None:
                time.sleep(0.01)
            server.kill()
            server.wait()
            assert len(confirmed) >= before + 20, "the server does not take recordings after a sudden end"
    finally:
        over.set()
        for each in phones:
            each.join()
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        stored = {(guard, start): Path(path) for guard, start, path in db.execute("SELECT guard_id, started_at, path FROM segments")}
    assert set(confirmed) <= set(stored)
    # Also what was stored without an answer is complete
    assert all(path.stat().st_size == 400_000 for path in stored.values())
    assert [key for key, seen in confirmed.items() if hashlib.sha256(stored[key].read_bytes()).digest() != seen] == []
