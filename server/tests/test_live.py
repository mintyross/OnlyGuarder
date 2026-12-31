"""
Smooth live video for phones outside, without a real line. A small program plays ffmpeg, so that the rules can be tried
everywhere. The last tests use the real ffmpeg.
"""
import base64
import io
import shutil
import subprocess
import sys
import threading
import time

import pytest
from PIL import Image

from app import live
from test_remote import admin, app, introducer, outside, query  # noqa: F401

pytestmark = pytest.mark.needs_package("cryptography", "websockets")

# What comes out names the length of the picture that went in
FALSE_FFMPEG = """
import sys
def tag(kind, body):
    sys.stdout.buffer.write(bytes([kind]) + len(body).to_bytes(3, "big") + bytes(7) + body + bytes(4))
    sys.stdout.buffer.flush()
sys.stdout.buffer.write(bytes(13))
tag(18, b"name")
tag(9, bytes([0x17, 0, 0, 0, 0]) + b"settings")
kind = 0x17
while line := sys.stdin.buffer.readline():
    if not line.startswith(b"Content-length"):
        continue
    size = int(line.split()[1])
    sys.stdin.buffer.readline()
    picture = sys.stdin.buffer.read(size)
    tag(9, bytes([kind, 1, 0, 0, 0]) + str(size).encode())
    kind = 0x27
"""


@pytest.fixture
def false_ffmpeg(app):
    app.state.live_videos.command_of = lambda: [sys.executable, "-I", "-c", FALSE_FFMPEG]


@pytest.fixture
def phone(outside, false_ffmpeg):
    outside.log_in()
    return outside


def jpeg(size=(640, 480), shade=100):
    file = io.BytesIO()
    Image.new("RGB", size, (shade, shade, 200)).save(file, "JPEG")
    return file.getvalue()


def camera_sends(admin, *pictures):
    for picture in pictures or [jpeg()]:
        reply = admin.post("/guards/guard-1/snapshot", content=picture, headers={"X-Guard-Token": "token-1"})
        assert reply.status_code == 200, reply.text
    return reply.json()


def begin(phone):
    reply = phone.client.post("/guards/guard-1/live")
    assert reply.status_code == 200, reply.text
    return reply.json()["id"]


def ask(phone, id, after=0):
    return phone.client.get("/guards/guard-1/live", params={"id": id, "after": after})


def parts_of(phone, id, after=0):
    reply = ask(phone, id, after)
    assert reply.status_code == 200, reply.text
    return [(number, kind, base64.b64decode(data)) for number, kind, data in reply.json()["parts"]]


def collect(phone, id, count, seconds=15, before=()):
    parts, ends = list(before), time.monotonic() + seconds
    while len(parts) < count and time.monotonic() < ends:
        parts += parts_of(phone, id, parts[-1][0] if parts else 0)
    assert [number for number, _, _ in parts] == list(range(1, len(parts) + 1))
    return parts


def wait_until(ready, seconds=15.0):
    ends = time.monotonic() + seconds
    while not (found := ready()) and time.monotonic() < ends:
        time.sleep(0.01)
    return found


def videos(app):
    return list(app.state.live_videos.open.values())


def test_a_phone_gets_the_settings_and_then_pictures(app, admin, phone):
    id = begin(phone)
    camera_sends(admin)
    parts = collect(phone, id, 2)
    assert [kind for _, kind, _ in parts] == [live.SETTINGS, live.FULL]
    assert parts[0][2] == b"settings" and int(parts[1][2]) > 1000
    camera_sends(admin)
    assert [(number, kind) for number, kind, _ in parts_of(phone, id, 2)] == [(3, live.CHANGE)]


def test_the_camera_sends_fast_while_a_phone_outside_watches(app, admin, phone):
    query(app, "INSERT OR IGNORE INTO devices (guard_id) VALUES ('guard-1')")
    query(app, "UPDATE devices SET desired_preview_fps = 12")
    assert camera_sends(admin)["preview_fps"] == 0.5
    begin(phone)
    assert camera_sends(admin)["preview_fps"] == 12


def test_a_picture_is_left_out_while_the_phone_is_behind(app, admin, phone, monkeypatch):
    monkeypatch.setattr(live, "BEHIND_S", 0.1)
    monkeypatch.setattr(live, "MOST_ROUND_S", 0.1)
    id = begin(phone)
    [video] = videos(app)
    camera_sends(admin)
    assert wait_until(lambda: video.last_number >= 2)
    time.sleep(0.4)
    made = video.last_number
    for shade in range(5):
        camera_sends(admin, jpeg(shade=shade * 40))
    time.sleep(0.4)
    assert video.last_number == made, "a picture was compressed although the phone has not received the earlier ones"
    # Taking them is not enough. The phone must say that they have arrived
    last = parts_of(phone, id)[-1][0]
    assert last == made
    assert video.last_number == made
    ask(phone, id, last)
    assert wait_until(lambda: video.last_number > made), "the newest picture did not follow"


def test_another_shape_of_the_picture_begins_a_new_encoder(app, admin, phone):
    id = begin(phone)
    camera_sends(admin)
    collect(phone, id, 2)
    camera_sends(admin, jpeg((480, 640)))
    parts = []
    assert wait_until(lambda: parts.extend(parts_of(phone, id, 2)) or [kind for _, kind, _ in parts][-2:] == [live.SETTINGS, live.FULL])


def test_only_a_login_that_may_see_the_camera_gets_it(app, admin, outside, false_ffmpeg):
    assert outside.client.post("/guards/guard-1/live").status_code == 401
    outside.log_in()
    camera_sends(admin)
    query(app, "INSERT OR IGNORE INTO devices (guard_id) VALUES ('guard-1')")
    query(app, "INSERT INTO rooms (id, name) VALUES (7, 'Hall')")
    query(app, "INSERT INTO viewer_groups (id, name) VALUES (7, 'Family')")
    query(app, "INSERT INTO viewer_group_members (group_id, user_id) SELECT 7, id FROM users")
    query(app, "INSERT INTO viewer_group_rooms (group_id, room_id) VALUES (7, 7)")
    query(app, "UPDATE users SET is_admin = 0")
    assert outside.client.post("/guards/guard-1/live").status_code == 404
    assert videos(app) == []
    query(app, "UPDATE devices SET room_id = 7")
    id = begin(outside)
    camera_sends(admin)
    assert collect(outside, id, 2)
    # The right is checked at every request, and not only at the beginning
    query(app, "UPDATE devices SET room_id = NULL")
    assert ask(outside, id).status_code == 404
    query(app, "UPDATE devices SET room_id = 7")
    query(app, "DELETE FROM sessions WHERE channel = 'remote'")
    assert ask(outside, id).status_code == 401


def test_a_phone_cannot_take_the_video_of_another_one(app, admin, introducer, phone):
    id = begin(phone)
    other = type(phone)(app, admin, introducer, name="Other phone")
    other.log_in()
    assert ask(other, id).status_code == 410
    assert phone.client.get("/guards/guard-2/live", params={"id": id, "after": 0}).status_code == 410
    assert ask(phone, "wrong").status_code == 410
    assert ask(phone, id, -1).status_code == 422


def test_at_home_there_is_none(app, admin):
    assert admin.post("/guards/guard-1/live").status_code == 403
    assert admin.get("/guards/guard-1/live", params={"id": "x", "after": 0}).status_code == 410
    assert videos(app) == []


def test_the_encoder_ends_when_the_page_does_not_ask_any_more(app, admin, phone, monkeypatch):
    monkeypatch.setattr(live, "END_AFTER_S", 0.6)
    id = begin(phone)
    camera_sends(admin)
    [video] = videos(app)
    program = wait_until(lambda: video.encoder)
    # Pictures that go on do not keep it alive
    ends = time.monotonic() + 10
    while videos(app) and time.monotonic() < ends:
        camera_sends(admin)
    assert videos(app) == [] and program.poll() is not None
    video.thread.join(5)
    assert not video.thread.is_alive()
    assert ask(phone, id).status_code == 410


@pytest.mark.parametrize("how", ["line", "another", "crash"])
def test_the_encoder_ends_at_once(app, admin, phone, how):
    id = begin(phone)
    camera_sends(admin)
    [video] = videos(app)
    program = wait_until(lambda: video.encoder)
    if how == "line":
        access = app.state.remote_access
        access.lines[phone.line.number] = phone.line
        access.close(phone.line)
    elif how == "another":
        begin(phone)
    else:
        program.kill()
    program.wait(timeout=2)
    assert ask(phone, id).status_code == 410
    assert wait_until(lambda: video not in videos(app))
    assert len(videos(app)) == (1 if how == "another" else 0)


def test_a_request_that_the_phone_gave_up_takes_nothing(app, phone, monkeypatch):
    """The app repeats a request when its connection broke, and the first one may still wait here."""
    begin(phone)
    [video] = videos(app)
    answers = {}
    waiting = []
    for number in range(live.MOST_WAITING + 1):
        waiting.append(threading.Thread(target=lambda number=number: answers.update({number: video.take(0)})))
        waiting[-1].start()
        assert wait_until(lambda: video.last_turn == number + 1)
    assert wait_until(lambda: answers) == {0: []}
    video.end()
    for each in waiting:
        each.join(5)
    assert list(answers.values()).count(None) == live.MOST_WAITING


def test_a_server_without_ffmpeg_says_so(app, phone):
    app.state.live_videos.command_of = lambda: None
    assert phone.client.post("/guards/guard-1/live").status_code == 503


# With the real one


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
@pytest.mark.parametrize("size, shown", [((640, 480), (640, 480)), ((480, 640), (480, 640)), ((1281, 961), (640, 480))])
def test_ffmpeg_makes_pictures_that_can_be_read_again(app, admin, outside, tmp_path, size, shown):
    outside.log_in()
    id = begin(outside)
    camera_sends(admin, jpeg(size))
    # The only picture arrives although no other follows
    parts = collect(outside, id, 2)
    for shade in (20, 120, 220):
        # A slow computer may take its time for each
        camera_sends(admin, jpeg(size, shade))
        parts = collect(outside, id, len(parts) + 1, before=parts)
    kinds = [kind for _, kind, _ in parts]
    assert kinds[:2] == [live.SETTINGS, live.FULL] and set(kinds[2:]) == {live.CHANGE}
    assert parts[0][2][0] == 1, "not the settings of H.264"
    # The way back: the settings hold two texts, and every picture is a list of texts with their lengths
    record, start = parts[0][2], b"\0\0\0\1"
    first = int.from_bytes(record[6:8], "big")
    second = int.from_bytes(record[9 + first:11 + first], "big")
    stream = start + record[8:8 + first] + start + record[11 + first:11 + first + second]
    for _, _, data in parts[1:]:
        while data:
            length = int.from_bytes(data[:4], "big")
            stream, data = stream + start + data[4:4 + length], data[4 + length:]
    (tmp_path / "live.h264").write_bytes(stream)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(tmp_path / "live.h264"), str(tmp_path / "%d.png")], check=True)
    pictures = sorted(tmp_path.glob("*.png"), key=lambda path: int(path.stem))
    assert len(pictures) == 4
    with Image.open(pictures[-1]) as last:
        assert last.size == shown
        assert abs(last.convert("RGB").getpixel((shown[0] // 2, shown[1] // 2))[0] - 220) < 12
