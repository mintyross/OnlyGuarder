import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import ONLINE_WINDOW_S, create_app

TOKEN = "footage-token"
ADMIN = "correct-horse-battery"


@pytest.fixture
def client(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN)
    http = TestClient(app)
    assert http.post("/login", json={"password": ADMIN}).status_code == 200
    return http


def upload(client, started_at=1000.0, payload=b"fake-mp4"):
    return client.post(
        "/guards/guard-1/segments",
        data={"started_at": started_at, "ended_at": started_at + 60},
        files={"file": ("clip.mp4", payload, "video/mp4")},
        headers={"X-Guard-Token": TOKEN},
    )


def make_real_video(path, seconds=2):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc=size=640x480:rate=10:duration={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
    )


def test_online_camera_is_marked_online(client):
    client.post("/guards/guard-1/heartbeat", json={"battery": 80, "queue_size": 0}, headers={"X-Guard-Token": TOKEN})
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["online"] is True


def test_camera_without_heartbeat_is_offline(client):
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["online"] is False


def test_old_heartbeat_is_offline(client, tmp_path):
    import sqlite3

    client.post("/guards/guard-1/heartbeat", json={"battery": 80, "queue_size": 0}, headers={"X-Guard-Token": TOKEN})
    db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    db.execute("UPDATE heartbeats SET last_seen = ?", (time.time() - ONLINE_WINDOW_S - 5,))
    db.commit()
    db.close()
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["online"] is False


def test_uploaded_segment_is_listed_as_not_watermarked_until_stamped(client):
    upload(client)
    segments = client.get("/guards/guard-1/segments").json()
    assert segments[0]["watermarked"] is False


def test_stamping_keeps_the_clip_playable(tmp_path):
    source = tmp_path / "clip.mp4"
    make_real_video(source)
    before = source.stat().st_size
    assert main.REAL_STAMP_VIDEO(source, "Guard · Kitchen", "2026-12-20 19:05:00") is True
    assert source.exists()
    assert source.stat().st_size != before
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(source)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert float(probe.stdout.strip()) > 1.5


def test_stamping_keeps_the_original_when_ffmpeg_cannot_read_it(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"not a video")
    assert main.REAL_STAMP_VIDEO(source, "Guard", "2026-12-20 19:05:00") is False
    assert source.read_bytes() == b"not a video"
    assert list(tmp_path.iterdir()) == [source]


def test_label_with_special_characters_does_not_break_stamping(tmp_path):
    source = tmp_path / "clip.mp4"
    make_real_video(source)
    assert main.REAL_STAMP_VIDEO(source, "Hall: 'north' & \"west\" % 100", "2026-12-20 19:05:00") is True


def test_watermark_worker_marks_the_segment_after_stamping(tmp_path, monkeypatch):
    done = []
    monkeypatch.setattr(main, "stamp_video", lambda source, top, time_line: done.append((top, time_line)) or True)
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN)
    http = TestClient(app)
    http.post("/login", json={"password": ADMIN})
    http.put("/admin/guards/guard-1/setup", json={"label": "Hall", "room_id": None, "general_view": False})
    upload(http, started_at=1000.0)
    for _ in range(100):
        if done:
            break
        time.sleep(0.02)
    assert done and done[0][0] == "Hall"
    for _ in range(100):
        if http.get("/guards/guard-1/segments").json()[0]["watermarked"]:
            break
        time.sleep(0.02)
    assert http.get("/guards/guard-1/segments").json()[0]["watermarked"] is True


def test_stamp_time_is_the_footage_time(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(main, "stamp_video", lambda source, top, time_line: calls.append(time_line) or False)
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN)
    http = TestClient(app)
    http.post("/login", json={"password": ADMIN})
    upload(http, started_at=1000.0)
    for _ in range(100):
        if calls:
            break
        time.sleep(0.02)
    assert calls == [time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1000.0))]


def test_footage_of_a_removed_camera_stays_reachable(client):
    upload(client)
    assert client.delete("/admin/guards/guard-1").status_code == 200
    cameras = client.get("/layout").json()["cameras"]
    assert [(c["guard_id"], c["removed"]) for c in cameras] == [("guard-1", True)]
    assert len(client.get("/guards/guard-1/segments").json()) == 1


def test_event_clip_endpoint_extracts_exact_duration_and_caches(client, monkeypatch):
    upload(client, started_at=1000.0)
    event_id = client.post(
        "/guards/guard-1/events",
        json={"started_at": 1020.0, "ended_at": 1023.0, "score": 0.9},
        headers={"X-Guard-Token": TOKEN},
    ).json()["id"]

    calls = []

    def fake_clip(parts, output):
        calls.append(parts)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"clipped-mp4")
        return True

    monkeypatch.setattr(main, "clip_video", fake_clip)
    first = client.get(f"/guards/guard-1/events/{event_id}/video")
    assert first.status_code == 200
    assert first.content == b"clipped-mp4"
    assert len(calls) == 1
    assert len(calls[0]) == 1
    assert calls[0][0][1] == pytest.approx(20.0)
    assert calls[0][0][2] == pytest.approx(3.0)

    # Second request uses the cached clip without calling ffmpeg again
    second = client.get(f"/guards/guard-1/events/{event_id}/video")
    assert second.status_code == 200
    assert len(calls) == 1


def test_event_clip_returns_404_when_no_footage_covers_the_event(client):
    event_id = client.post(
        "/guards/guard-1/events",
        json={"started_at": 1020.0, "ended_at": 1023.0, "score": 0.9},
        headers={"X-Guard-Token": TOKEN},
    ).json()["id"]
    assert client.get(f"/guards/guard-1/events/{event_id}/video").status_code == 404


def test_event_clip_with_real_ffmpeg_has_exact_event_length(client, tmp_path):
    clip = tmp_path / "source.mp4"
    make_real_video(clip, seconds=6)
    upload(client, started_at=1000.0, payload=clip.read_bytes())
    event_id = client.post(
        "/guards/guard-1/events",
        json={"started_at": 1002.0, "ended_at": 1003.0, "score": 0.8},
        headers={"X-Guard-Token": TOKEN},
    ).json()["id"]
    response = client.get(f"/guards/guard-1/events/{event_id}/video")
    assert response.status_code == 200
    out = tmp_path / "out.mp4"
    out.write_bytes(response.content)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
        capture_output=True,
        text=True,
        check=True,
    )
    duration = float(probe.stdout.strip())
    assert 0.7 <= duration <= 1.3
