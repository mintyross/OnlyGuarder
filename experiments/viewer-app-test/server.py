"""
Starts a throwaway home server with test footage for the viewer test app. It listens only on this computer.
    ../../server/.venv/Scripts/python server.py 720p.mp4 480p.mp4
Each file, from ../webrtc-test/data, becomes one recording. Log in as admin with the password below.
"""
import sqlite3
import struct
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "server"))

import uvicorn
from fastapi.testclient import TestClient

from app.main import create_app

PASSWORD = "only-for-this-test-server"
PORT = 8797


def seconds(video: bytes) -> float:
    """The length from the movie header (mvhd) of an MP4 file."""
    at = video.rindex(b"mvhd") + 4
    if video[at] == 1:
        scale, length = struct.unpack(">IQ", video[at + 20:at + 32])
    else:
        scale, length = struct.unpack(">II", video[at + 12:at + 20])
    return length / scale


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    app = create_app(
        data_dir=Path(folder), guard_tokens={"guard-1": "test"}, admin_password=PASSWORD, admins_need_second_factor=False
    )
    videos = [(HERE.parent / "webrtc-test" / "data" / name).read_bytes() for name in sys.argv[1:]]
    start = time.time() - 60 - sum(map(seconds, videos))
    client = TestClient(app)
    for video in videos:
        end = start + seconds(video)
        answer = client.post(
            "/guards/guard-1/segments",
            data={"started_at": start, "ended_at": end},
            files={"file": ("segment.mp4", video, "video/mp4")},
            headers={"X-Guard-Token": "test"},
        )
        answer.raise_for_status()
        print(f"recording {answer.json()['id']}: {end - start:.1f} s, {len(video)} bytes", flush=True)
        start = end
    # The last one counts as already labelled: it has no captions, and its download needs no ffmpeg
    database = sqlite3.connect(Path(folder) / "onlyguarder.sqlite3")
    database.execute("UPDATE segments SET watermarked = 1 WHERE id = (SELECT MAX(id) FROM segments)")
    database.commit()
    database.close()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
