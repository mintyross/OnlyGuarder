import pytest

import app.main as main

# Keeps the real ffmpeg stamp for the one test that checks it; every other test skips the ffmpeg call
main.REAL_STAMP_VIDEO = main.stamp_video


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch):
    monkeypatch.setattr(main, "stamp_video", lambda source, top_line, started_at: False)
