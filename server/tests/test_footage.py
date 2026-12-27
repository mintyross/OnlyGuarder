import os
import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageChops

from app import main
from app.main import ONLINE_WINDOW_S, create_app

TOKEN = "footage-token"
ADMIN = "correct-horse-battery"
STARTED_AT = 1765000000.0


@pytest.fixture
def client(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, watermark=True)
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


def make_gray_video(path, seconds):
    # A plain background keeps the overlay the only thing that changes between frames
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=0x808080:size=640x480:rate=10:duration={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
    )


def time_strip_at(video, second, out):
    # Output-side seeking keeps the original timestamps, which the overlay counts from
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-ss", str(second), "-frames:v", "1", str(out)],
        check=True,
    )
    image = Image.open(out).convert("L")
    strip = image.crop((0, image.height - 60, image.width, image.height))
    return strip.point(lambda value: 255 if value > 200 else 0)


def differing_pixels(first, second):
    diff = ImageChops.difference(first, second)
    return first.width * first.height - diff.histogram()[0]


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


def test_segment_subtitles_include_camera_and_timestamp(client):
    upload(client, started_at=1000.0, payload=b"fake-mp4")
    segment = client.get("/guards/guard-1/segments").json()[0]
    response = client.get(f"/guards/guard-1/segments/{segment['id']}/subtitles.vtt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/vtt")
    assert response.text.startswith("WEBVTT")
    assert "guard-1" in response.text
    assert "00:01:00.000" in response.text


def test_range_download_returns_one_burned_video(client, monkeypatch):
    upload(client, started_at=1000.0, payload=b"first")
    upload(client, started_at=1060.0, payload=b"second")
    calls = []

    def fake_export(pieces, output, top_line):
        calls.append(([(p.offset_s, p.duration_s, p.starts_at) for p in pieces], top_line))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"merged")
        return True

    monkeypatch.setattr(main, "export_clip", fake_export)
    response = client.get("/guards/guard-1/range/video?from=1010&to=1110&download=1")
    assert response.status_code == 200
    assert response.headers["content-disposition"].endswith('filename="guard-1_range.mp4"')
    assert response.content == b"merged"
    # Each piece carries its own start time, so the burned-in time is right across files
    assert calls == [([(10.0, 50.0, 1010.0), (0.0, 50.0, 1060.0)], "guard-1")]


def test_range_download_rejects_long_ranges(client):
    response = client.get("/guards/guard-1/range/video?from=0&to=21601")
    assert response.status_code == 422


def test_stamping_keeps_the_clip_playable(tmp_path):
    source = tmp_path / "clip.mp4"
    make_real_video(source)
    before = source.stat().st_size
    assert main.REAL_STAMP_VIDEO(source, "Guard · Kitchen", STARTED_AT) is True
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
    assert main.REAL_STAMP_VIDEO(source, "Guard", STARTED_AT) is False
    assert source.read_bytes() == b"not a video"
    assert list(tmp_path.iterdir()) == [source]


def test_label_with_special_characters_does_not_break_stamping(tmp_path):
    source = tmp_path / "clip.mp4"
    make_real_video(source)
    assert main.REAL_STAMP_VIDEO(source, "Hall: 'north' & \"west\" % 100", STARTED_AT) is True


def test_watermark_worker_marks_the_segment_after_stamping(tmp_path, monkeypatch):
    done = []
    monkeypatch.setattr(main, "stamp_video", lambda source, top, started_at: done.append((top, started_at)) or True)
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, watermark=True)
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


def test_worker_passes_the_clip_start_to_the_stamp(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(main, "stamp_video", lambda source, top, started_at: calls.append(started_at) or False)
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, watermark=True)
    http = TestClient(app)
    http.post("/login", json={"password": ADMIN})
    upload(http, started_at=1000.0)
    for _ in range(100):
        if calls:
            break
        time.sleep(0.02)
    assert calls == [1000.0]


def test_stamp_filter_counts_time_from_the_clip_start(tmp_path):
    video_filter = main.footage_video_filter(tmp_path / "top.txt", STARTED_AT, None)
    fixed_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(STARTED_AT))
    # The time is an expression evaluated per frame from the start epoch
    assert "text='%{pts" in video_filter
    assert f"{STARTED_AT:.3f}" in video_filter
    # The fixed time string must not be written into the filter
    assert fixed_time not in video_filter
    # Only the camera label is read from a text file
    assert video_filter.count("textfile=") == 1


def test_motion_clip_time_advances_from_the_event_start(tmp_path):
    clip = tmp_path / "clip.mp4"
    make_gray_video(clip, seconds=61)
    assert main.REAL_STAMP_VIDEO(clip, "Guard", STARTED_AT) is True
    first = time_strip_at(clip, 0.2, tmp_path / "first.png")
    later = time_strip_at(clip, 60.2, tmp_path / "later.png")

    # A one-second clip that starts at the event start shows the same time on its first frame
    start_clip = tmp_path / "start.mp4"
    make_gray_video(start_clip, seconds=1)
    assert main.REAL_STAMP_VIDEO(start_clip, "Guard", STARTED_AT) is True
    expected_first = time_strip_at(start_clip, 0.2, tmp_path / "start.png")

    # A one-second clip that starts one minute later shows the time that the long clip reaches at 60 s
    later_clip = tmp_path / "later.mp4"
    make_gray_video(later_clip, seconds=1)
    assert main.REAL_STAMP_VIDEO(later_clip, "Guard", STARTED_AT + 60) is True
    expected_later = time_strip_at(later_clip, 0.2, tmp_path / "later_start.png")

    # Encoding noise between identical text is about 25 pixels; a changed time differs by well over 100
    assert differing_pixels(first, expected_first) <= 60
    assert differing_pixels(later, expected_later) <= 60
    assert differing_pixels(first, later) >= 80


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

    copies = []
    exports = []

    def fake_copy(pieces, output):
        copies.append(pieces)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"copied-mp4")
        return 0.5

    def fake_export(pieces, output, top_line):
        exports.append((pieces, top_line))
        output.write_bytes(b"stamped-mp4")
        return True

    monkeypatch.setattr(main, "copy_clip", fake_copy)
    monkeypatch.setattr(main, "export_clip", fake_export)
    address = f"/guards/guard-1/events/{event_id}"
    # Playing copies the footage once and encodes nothing
    for _ in range(2):
        played = client.get(f"{address}/video")
        assert played.status_code == 200
        assert played.content == b"copied-mp4"
        assert "content-disposition" not in played.headers
    assert len(copies) == 1
    assert exports == []
    piece = copies[0][0]
    assert (piece.offset_s, piece.duration_s, piece.starts_at) == (20.0, 3.0, 1020.0)

    # The copy begins half a second early, and the subtitles count from there
    subtitles = client.get(f"{address}/subtitles.vtt")
    assert subtitles.status_code == 200
    assert len(copies) == 1
    first = time.strftime("%H:%M:%S", time.localtime(1019))
    second = time.strftime("%H:%M:%S", time.localtime(1020))
    lines = subtitles.text.splitlines()
    assert lines[3].startswith("00:00:00.000 --> 00:00:00.500")
    assert lines[4].endswith(first)
    assert lines[7].startswith("00:00:00.500 --> 00:00:01.500")
    assert lines[8].endswith(second)

    # Only the download is encoded, and once
    for _ in range(2):
        saved = client.get(f"{address}/video?download=1")
        assert saved.content == b"stamped-mp4"
        assert saved.headers["content-disposition"].startswith("attachment;")
    assert len(exports) == 1
    assert exports[0][1] == "guard-1"


def test_deleting_footage_removes_prepared_clips(client, tmp_path, monkeypatch):
    upload(client, started_at=1000.0)
    event_id = client.post(
        "/guards/guard-1/events",
        json={"started_at": 1020.0, "ended_at": 1023.0, "score": 0.9},
        headers={"X-Guard-Token": TOKEN},
    ).json()["id"]

    def fake_copy(pieces, output):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"copied-mp4")
        return 0.0

    monkeypatch.setattr(main, "copy_clip", fake_copy)
    assert client.get(f"/guards/guard-1/events/{event_id}/video").status_code == 200
    assert list((tmp_path / "event_clips").rglob("*.mp4"))
    segment_id = client.get("/guards/guard-1/segments").json()[0]["id"]
    assert client.delete(f"/admin/guards/guard-1/segments/{segment_id}").status_code == 200
    assert not list((tmp_path / "event_clips").rglob("*.mp4"))
    assert client.get(f"/guards/guard-1/events/{event_id}/video").status_code == 404


def test_old_and_excess_clips_are_pruned(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "CLIP_CACHE_MAX_BYTES", 250)
    now = time.time()
    ages = {"new": 10, "recent": 20, "excess": 30, "old": main.CLIP_CACHE_MAX_AGE_S + 60}
    for name, age in ages.items():
        path = tmp_path / f"{name}.mp4"
        path.write_bytes(b"x" * 100)
        os.utime(path, (now - age, now - age))
    main.prune_clips(tmp_path, keep=tmp_path / "new.mp4")
    assert sorted(path.stem for path in tmp_path.iterdir()) == ["new", "recent"]


def test_subtitle_time_follows_a_gap_in_the_footage():
    text = main.subtitle_cues([(0.0, 1000.25, 1.0), (1.0, 5000.0, 1.0)], "Door <1>")
    lines = text.splitlines()
    assert [line for line in lines if "-->" in line] == [
        "00:00:00.000 --> 00:00:00.750",
        "00:00:00.750 --> 00:00:01.000",
        "00:00:01.000 --> 00:00:02.000",
    ]
    assert lines[-1 if lines[-1] else -2].endswith(time.strftime("%H:%M:%S", time.localtime(5000)))
    assert "Door &lt;1&gt;" in text


def test_event_clip_returns_404_when_no_footage_covers_the_event(client):
    event_id = client.post(
        "/guards/guard-1/events",
        json={"started_at": 1020.0, "ended_at": 1023.0, "score": 0.9},
        headers={"X-Guard-Token": TOKEN},
    ).json()["id"]
    assert client.get(f"/guards/guard-1/events/{event_id}/video").status_code == 404


def test_event_clip_with_real_ffmpeg_has_exact_event_length(client, tmp_path, monkeypatch):
    clip = tmp_path / "source.mp4"
    make_real_video(clip, seconds=6)
    upload(client, started_at=1000.0, payload=clip.read_bytes())
    event_id = client.post(
        "/guards/guard-1/events",
        json={"started_at": 1002.0, "ended_at": 1003.0, "score": 0.8},
        headers={"X-Guard-Token": TOKEN},
    ).json()["id"]
    # The played copy may begin up to one keyframe early; only the download has the exact length
    assert client.get(f"/guards/guard-1/events/{event_id}/video").status_code == 200
    response = client.get(f"/guards/guard-1/events/{event_id}/video?download=1")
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

