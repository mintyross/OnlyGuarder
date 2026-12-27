import time

from fastapi.testclient import TestClient

from app.main import create_app
from app.soak_report import find_gaps, report

TOKEN = "soak-token"


def test_short_pauses_between_files_are_not_gaps():
    assert find_gaps([(0, 60), (62, 120)], 0, 120) == []


def test_gaps_at_the_start_middle_and_end_are_found():
    assert find_gaps([(100, 160), (300, 360)], 0, 500) == [(0, 100), (160, 300), (360, 500)]


def test_report_shows_gaps_and_late_uploads(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}))
    now = time.time()
    # One hour is checked. The footage stops for ten minutes in the middle and is sent only now.
    start = now - 3600
    for index in range(60):
        if 20 <= index < 30:
            continue
        begin = start + index * 60
        assert client.post(
            "/guards/guard-1/segments",
            data={"started_at": begin, "ended_at": begin + 60},
            files={"file": ("clip.mp4", b"x", "video/mp4")},
            headers={"X-Guard-Token": TOKEN},
        ).status_code == 200
    text = report(tmp_path, 1, now)
    assert "gaps longer than 5 s: 1" in text
    assert "(600 s)" in text
    assert "files missing on disk: 0" in text
    assert "longest wait 59 min" in text or "longest wait 58 min" in text
