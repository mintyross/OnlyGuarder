import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import SNAPSHOT_MAX_BYTES, create_app

TOKEN = "test-token"
ADMIN = "correct-horse-battery"


def jpeg(width=640, height=480, color=(40, 40, 40)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "JPEG")
    return buffer.getvalue()


def logged_in(app):
    client = TestClient(app)
    assert client.post("/admin/login", json={"password": ADMIN}).status_code == 200
    return client


@pytest.fixture
def app(tmp_path):
    return create_app(
        data_dir=tmp_path,
        guard_tokens={"guard-1": TOKEN, "guard-2": "token-2"},
        admin_password=ADMIN, admins_need_second_factor=False,
    )


@pytest.fixture
def client(app):
    return logged_in(app)


def make_room(client, name="Kitchen"):
    response = client.post("/admin/rooms", json={"name": name})
    assert response.status_code == 200
    return response.json()["id"]


def place(client, guard_id="guard-1", room_id=None, label="", general_view=False):
    return client.put(
        f"/admin/guards/{guard_id}/setup",
        json={"label": label, "room_id": room_id, "general_view": general_view},
    )


def post_snapshot(client, data, token=TOKEN, guard="guard-1"):
    return client.post(
        f"/guards/{guard}/snapshot",
        content=data,
        headers={"X-Guard-Token": token, "Content-Type": "image/jpeg"},
    )


def test_admin_creates_and_lists_rooms(client):
    make_room(client, "Kitchen")
    make_room(client, "Hallway")
    names = [room["name"] for room in client.get("/admin/rooms").json()]
    assert names == ["Hallway", "Kitchen"]


def test_room_names_are_unique_regardless_of_case(client):
    make_room(client, "Kitchen")
    assert client.post("/admin/rooms", json={"name": "kitchen"}).status_code == 409


def test_blank_room_name_is_rejected(client):
    assert client.post("/admin/rooms", json={"name": "   "}).status_code == 422


def test_camera_is_placed_in_room_with_label(client):
    room_id = make_room(client, "Garage")
    assert place(client, room_id=room_id, label="Gate camera").status_code == 200
    guard = next(g for g in client.get("/admin/guards").json() if g["guard_id"] == "guard-1")
    assert guard["label"] == "Gate camera"
    assert guard["room_id"] == room_id
    assert guard["room_name"] == "Garage"
    assert guard["general_view"] is False


def test_only_one_general_view_per_room(client):
    room_id = make_room(client)
    place(client, "guard-1", room_id=room_id, general_view=True)
    place(client, "guard-2", room_id=room_id, general_view=True)
    views = {g["guard_id"]: g["general_view"] for g in client.get("/admin/guards").json()}
    assert views == {"guard-1": False, "guard-2": True}


def test_general_view_needs_a_room(client):
    assert place(client, room_id=None, general_view=True).status_code == 422


def test_unknown_room_is_rejected(client):
    assert place(client, room_id=999).status_code == 422


def test_unknown_camera_setup_is_not_found(client):
    room_id = make_room(client)
    assert place(client, guard_id="ghost", room_id=room_id).status_code == 404


def test_deleting_a_room_unassigns_its_cameras(client):
    room_id = make_room(client)
    place(client, room_id=room_id, general_view=True)
    assert client.delete(f"/admin/rooms/{room_id}").status_code == 200
    guard = client.get("/admin/guards").json()[0]
    assert guard["room_id"] is None
    assert guard["general_view"] is False


def test_deleting_an_unknown_room_is_not_found(client):
    assert client.delete("/admin/rooms/999").status_code == 404


def test_layout_groups_cameras_under_rooms(client):
    room_id = make_room(client, "Kitchen")
    place(client, room_id=room_id, label="Sink", general_view=True)
    layout = client.get("/layout").json()
    assert layout["rooms"] == [{"id": room_id, "name": "Kitchen"}]
    camera = next(c for c in layout["cameras"] if c["guard_id"] == "guard-1")
    assert camera["room_id"] == room_id
    assert camera["general_view"] is True
    assert camera["snapshot_at"] is None


def test_snapshot_is_stored_and_served_back(client):
    response = post_snapshot(client, jpeg(640, 480))
    assert response.status_code == 200
    served = client.get("/guards/guard-1/snapshot")
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/jpeg"
    assert served.headers["cache-control"] == "no-store"
    image = Image.open(io.BytesIO(served.content))
    assert image.size == (640, 480)


def test_snapshot_time_appears_in_layout(client):
    post_snapshot(client, jpeg())
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert isinstance(camera["snapshot_at"], int)


def test_snapshot_carries_label_location_and_time_watermark(client):
    room_id = make_room(client, "Kitchen")
    place(client, room_id=room_id, label="Sink")
    post_snapshot(client, jpeg(640, 480, color=(40, 40, 40)))
    image = Image.open(io.BytesIO(client.get("/guards/guard-1/snapshot").content)).convert("L")
    width, height = image.size
    top_strip = image.crop((0, 0, width, height // 6))
    bottom_strip = image.crop((0, height - height // 6, width, height))
    # The plain image is uniformly dark, so bright pixels can only be the white watermark text
    assert top_strip.getextrema()[1] > 200
    assert bottom_strip.getextrema()[1] > 200


def test_snapshot_rejects_a_non_jpeg_image(client):
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (0, 0, 0)).save(buffer, "PNG")
    assert post_snapshot(client, buffer.getvalue()).status_code == 422


def test_snapshot_rejects_bytes_that_are_not_an_image(client):
    assert post_snapshot(client, b"not an image at all").status_code == 422


def test_snapshot_rejects_too_many_pixels(client):
    assert post_snapshot(client, jpeg(width=2600, height=200)).status_code == 422


def test_snapshot_rejects_oversized_upload(client):
    assert post_snapshot(client, b"\xff" * (SNAPSHOT_MAX_BYTES + 1)).status_code == 413


def test_snapshot_needs_the_device_token(client):
    assert post_snapshot(client, jpeg(), token="wrong").status_code == 401


def test_snapshot_view_needs_the_admin_login(app):
    anonymous = TestClient(app)
    assert anonymous.get("/guards/guard-1/snapshot").status_code == 401
    assert anonymous.get("/layout").status_code == 401


def test_snapshot_view_before_any_upload_is_not_found(client):
    assert client.get("/guards/guard-2/snapshot").status_code == 404


def test_removing_a_guard_removes_its_snapshot(client):
    post_snapshot(client, jpeg())
    assert client.delete("/admin/guards/guard-1").status_code == 200
    assert client.get("/guards/guard-1/snapshot").status_code == 404


def test_phone_sends_at_the_full_rate_only_while_the_live_view_is_open(client):
    control = {"recording": True, "resolution": None, "preview_fps": 15}
    assert client.put("/admin/guards/guard-1/control", json=control).status_code == 200
    assert post_snapshot(client, jpeg()).json()["preview_fps"] == 0.5
    # A tile on another page shows the picture without raising the rate
    client.get("/guards/guard-1/snapshot")
    assert post_snapshot(client, jpeg()).json()["preview_fps"] == 0.5
    client.get("/guards/guard-1/snapshot?live=1")
    assert post_snapshot(client, jpeg()).json()["preview_fps"] == 15
    assert client.put("/admin/guards/guard-1/control", json={**control, "preview_fps": 16}).status_code == 422


def test_layout_tells_battery_and_upload_queue(client):
    answer = client.post("/guards/guard-1/heartbeat", json={"battery": 41, "queue_size": 7}, headers={"X-Guard-Token": TOKEN})
    assert answer.status_code == 200
    told = {c["guard_id"]: (c["battery"], c["queue_size"]) for c in client.get("/layout").json()["cameras"]}
    # A phone that never reported has neither
    assert told == {"guard-1": (41, 7), "guard-2": (None, None)}
