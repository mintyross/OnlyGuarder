import os
import shutil
import sqlite3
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
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False)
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


def test_online_camera_is_marked_online(client):
    client.post("/guards/guard-1/heartbeat", json={"battery": 80, "queue_size": 0}, headers={"X-Guard-Token": TOKEN})
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["online"] is True


def test_camera_without_heartbeat_is_offline(client):
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["online"] is False


def test_old_heartbeat_is_offline(client, tmp_path):
    client.post("/guards/guard-1/heartbeat", json={"battery": 80, "queue_size": 0}, headers={"X-Guard-Token": TOKEN})
    db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    db.execute("UPDATE heartbeats SET last_seen = ?", (time.time() - ONLINE_WINDOW_S - 5,))
    db.commit()
    db.close()
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["online"] is False


def test_segment_subtitles_include_camera_and_timestamp(client):
    upload(client, started_at=1000.0, payload=b"fake-mp4")
    segment = client.get("/guards/guard-1/segments").json()[0]
    response = client.get(f"/guards/guard-1/segments/{segment['id']}/subtitles.vtt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/vtt")
    assert response.text.startswith("WEBVTT")
    assert "guard-1" in response.text
    assert "00:01:00.000" in response.text


def add_event(client, started_at, ended_at, score=0.9):
    return client.post(
        "/guards/guard-1/events",
        json={"started_at": started_at, "ended_at": ended_at, "score": score},
        headers={"X-Guard-Token": TOKEN},
    ).json()["id"]


@pytest.fixture
def copies(monkeypatch):
    """Replaces ffmpeg: a clip is the text of its parts, and a download adds a mark for the overlay."""
    made = []

    def fake_copy(pieces, output):
        made.append([(p.offset_s, p.duration_s, p.starts_at) for p in pieces])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(repr(made[-1]).encode())
        return [0.5 if p.offset_s else 0.0 for p in pieces]

    def fake_export(pieces, output, label, progress=None):
        exported = [(p.offset_s, p.duration_s, p.starts_at) for p in pieces]
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(repr(exported).encode() + b"+overlay " + label.encode())
        return True

    monkeypatch.setattr(main, "copy_clip", fake_copy)
    monkeypatch.setattr(main, "export_clip", fake_export)
    return made


def test_range_download_is_one_video_with_the_overlay(client, copies):
    upload(client, started_at=1000.0, payload=b"first")
    upload(client, started_at=1060.0, payload=b"second")
    response = client.get("/guards/guard-1/range/video?from=1010&to=1110&download=1")
    assert response.status_code == 200
    assert response.headers["content-disposition"].endswith('filename="guard-1_range.mp4"')
    assert response.content == b"[(10.0, 50.0, 1010.0), (0.0, 50.0, 1060.0)]+overlay guard-1"
    # A download is encoded from the stored footage, so no copy is made for it
    assert copies == []


def prepare_until_done(client, address):
    deadline = time.time() + 120
    while time.time() < deadline:
        status = client.post(address).json()
        if status["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("the export did not finish")


def test_range_download_is_prepared_in_the_background(client, copies):
    address = "/guards/guard-1/range/prepare?from=1010&to=1050"
    failed = prepare_until_done(client, address)
    assert (failed["state"], failed["detail"]) == ("error", "no footage covers this time")
    # A failure is reported once, and the next request tries again
    upload(client, started_at=1000.0)
    assert prepare_until_done(client, address)["state"] == "ready"
    assert client.post("/guards/guard-1/range/prepare?from=0&to=21601").status_code == 422
    client.post("/logout")
    assert client.post(address).status_code == 401


def test_range_download_rejects_long_ranges(client):
    response = client.get("/guards/guard-1/range/video?from=0&to=21601")
    assert response.status_code == 422


def test_footage_of_a_removed_camera_stays_reachable(client):
    upload(client)
    assert client.delete("/admin/guards/guard-1").status_code == 200
    cameras = client.get("/layout").json()["cameras"]
    assert [(c["guard_id"], c["removed"]) for c in cameras] == [("guard-1", True)]
    assert len(client.get("/guards/guard-1/segments").json()) == 1


def test_event_clip_has_a_second_on_both_sides_and_is_made_once(client, copies):
    upload(client, started_at=1000.0)
    event_id = add_event(client, 1020.0, 1023.0)
    address = f"/guards/guard-1/events/{event_id}"
    for _ in range(2):
        played = client.get(f"{address}/video")
        assert played.status_code == 200
        assert "content-disposition" not in played.headers
    assert copies == [[(19.0, 5.0, 1019.0)]]

    # The copy begins half a second early, and the subtitles count from there
    lines = client.get(f"{address}/subtitles.vtt").text.splitlines()
    assert lines[3].startswith("00:00:00.000 --> 00:00:00.500")
    assert lines[4].endswith(time.strftime("%H:%M:%S", time.localtime(1018)))
    assert lines[7].startswith("00:00:00.500 --> 00:00:01.500")
    assert lines[8].endswith(time.strftime("%H:%M:%S", time.localtime(1019)))

    saved = client.get(f"{address}/video?download=1")
    assert saved.content == played.content + b"+overlay guard-1"
    assert saved.headers["content-disposition"].startswith("attachment;")
    assert len(copies) == 1


def test_clip_opened_before_all_footage_arrived_is_made_again(client, copies):
    upload(client, started_at=1000.0)
    event_id = add_event(client, 1010.0, 1079.0)
    address = f"/guards/guard-1/events/{event_id}/video"
    assert client.get("/incidents").json()[0]["footage_ready"] is False
    early = client.get(address).content
    early_saved = client.get(f"{address}?download=1").content

    upload(client, started_at=1060.0)
    assert client.get("/incidents").json()[0]["footage_ready"] is True
    assert client.get(address).content != early
    assert client.get(f"{address}?download=1").content != early_saved
    assert copies[-1] == [(9.0, 51.0, 1009.0), (0.0, 20.0, 1060.0)]


def test_incident_clip_leaves_out_the_time_between_movements(client, copies):
    settings = client.get("/admin/settings").json()
    client.put("/admin/settings", json={**settings, "incident_gap_seconds": 60})
    upload(client, started_at=1000.0)
    event_id = add_event(client, 1005.0, 1008.0)
    add_event(client, 1040.0, 1042.0)
    # The clip of the first event alone, made in the background, would otherwise come last
    client.app.state.clip_queue.join()
    incident = client.get("/incidents").json()[0]
    assert (incident["event_count"], incident["clip_seconds"]) == (2, 9.0)
    client.get(f"/guards/guard-1/events/{event_id}/video?to={incident['ended_at']}")
    assert copies[-1] == [(4.0, 5.0, 1004.0), (39.0, 4.0, 1039.0)]


def test_clip_is_prepared_when_footage_arrives(client, copies):
    add_event(client, 1020.0, 1023.0)
    upload(client, started_at=1000.0)
    client.app.state.clip_queue.join()
    assert copies == [[(19.0, 5.0, 1019.0)]]


def test_footage_stamped_by_an_older_version_gets_no_second_label(client, tmp_path, copies):
    upload(client, started_at=1000.0)
    event_id = add_event(client, 1020.0, 1023.0)
    db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    db.execute("UPDATE segments SET watermarked = 1")
    db.commit()
    db.close()
    assert "-->" not in client.get(f"/guards/guard-1/events/{event_id}/subtitles.vtt").text
    segment_id = client.get("/guards/guard-1/segments").json()[0]["id"]
    assert "-->" not in client.get(f"/guards/guard-1/segments/{segment_id}/subtitles.vtt").text


def test_segment_download_leaves_the_stored_footage_unchanged(client, tmp_path, copies):
    upload(client, started_at=1000.0, payload=b"original")
    segment = client.get("/guards/guard-1/segments").json()[0]
    saved = client.get(f"/guards/guard-1/segments/{segment['id']}/video?download=1")
    assert saved.content == b"[(0.0, 60.0, 1000.0)]+overlay guard-1"
    assert client.get(f"/guards/guard-1/segments/{segment['id']}/video").content == b"original"
    assert client.get("/guards/guard-1/segments").json()[0]["watermarked"] is False


def test_segment_list_can_be_limited_to_the_newest(client):
    for started_at in (1000.0, 1060.0, 1120.0):
        upload(client, started_at=started_at)
    newest = client.get("/guards/guard-1/segments?limit=2").json()
    assert [segment["started_at"] for segment in newest] == [1060.0, 1120.0]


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
        return [0.0]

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


def clip_seconds(path):
    return main.describe_video(shutil.which("ffmpeg"), path)[0]


def make_video(path, seconds, size="640x480", keyframe_every=10):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc=size={size}:rate=10:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=duration={seconds}",
            "-c:v", "libx264", "-g", str(keyframe_every), "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
        ],
        check=True,
    )


def test_real_clip_and_download_have_the_length_of_the_movement(client, tmp_path):
    source = tmp_path / "source.mp4"
    make_video(source, 60)
    upload(client, started_at=1000.0, payload=source.read_bytes())
    upload(client, started_at=1060.0, payload=source.read_bytes())
    event_id = add_event(client, 1050.0, 1070.0)
    for query in ("", "?download=1"):
        out = tmp_path / "out.mp4"
        out.write_bytes(client.get(f"/guards/guard-1/events/{event_id}/video{query}").content)
        # A copy may begin up to one keyframe early
        assert 21.8 <= clip_seconds(out) <= 23.3


def frame(path, second, box):
    """Returns the raw grey pixels of one part of the picture."""
    left, top, width, height = box
    command = [
        "ffmpeg", "-loglevel", "error", "-ss", str(second), "-i", str(path), "-frames:v", "1",
        "-vf", f"crop={width}:{height}:{left}:{top}", "-pix_fmt", "gray", "-f", "rawvideo", "-",
    ]
    return subprocess.run(command, capture_output=True, check=True).stdout


def test_real_range_download_shows_the_label_and_a_running_time(client, tmp_path):
    source = tmp_path / "grey.mp4"
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=gray:size=640x480:rate=10:duration=60",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source)],
        check=True,
    )
    upload(client, started_at=1000.0, payload=source.read_bytes())
    upload(client, started_at=1060.0, payload=source.read_bytes())
    address = "/guards/guard-1/range/{}?from=1050&to=1070"
    assert prepare_until_done(client, address.format("prepare"))["state"] == "ready"
    out = tmp_path / "out.mp4"
    out.write_bytes(client.get(address.format("video")).content)
    assert 19.7 <= clip_seconds(out) <= 20.5
    label, clock, middle = (0, 0, 300, 48), (0, 432, 300, 48), (200, 200, 200, 80)
    for second in (0.5, 15.5):
        assert max(frame(out, second, label)) > 220
        assert max(frame(out, second, clock)) > 220
        assert max(frame(out, second, middle)) < 160
    assert frame(out, 0.5, clock) != frame(out, 15.5, clock)


@pytest.mark.parametrize(
    "first, second",
    [
        ({"keyframe_every": 600}, {"keyframe_every": 600}),
        ({"size": "640x480"}, {"size": "480x640"}),
    ],
)
def test_footage_that_cannot_be_copied_is_encoded_to_the_exact_length(tmp_path, first, second):
    make_video(tmp_path / "a.mp4", 20, **first)
    make_video(tmp_path / "b.mp4", 20, **second)
    parts = [main.ClipPiece(tmp_path / "a.mp4", 15.0, 5.0, 1015.0), main.ClipPiece(tmp_path / "b.mp4", 0.0, 4.0, 1020.0)]
    out = tmp_path / "clips" / "out.mp4"
    assert main.copy_clip(parts, out) == [0.0, 0.0]
    assert 8.7 <= clip_seconds(out) <= 9.4


def test_clip_joins_footage_from_before_and_after_the_phone_was_turned(client, tmp_path):
    flat = tmp_path / "flat.mp4"
    turned = tmp_path / "turned.mp4"
    make_video(flat, 60)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-display_rotation", "90", "-i", str(flat), "-c", "copy", str(turned)],
        check=True,
    )
    upload(client, started_at=1000.0, payload=turned.read_bytes())
    upload(client, started_at=1060.0, payload=flat.read_bytes())
    event_id = add_event(client, 1050.0, 1070.0)
    out = tmp_path / "out.mp4"
    for query in ("", "?download=1"):
        response = client.get(f"/guards/guard-1/events/{event_id}/video{query}")
        assert response.status_code == 200
        out.write_bytes(response.content)
        seconds, (size, _) = main.describe_video(shutil.which("ffmpeg"), out)
        assert 21.7 <= seconds <= 22.5
        assert size == "480x640"
