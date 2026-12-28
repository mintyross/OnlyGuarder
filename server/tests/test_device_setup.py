import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ADMIN = "correct-horse-battery"
TOKEN = "setup-token"


@pytest.fixture
def client(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False)
    http = TestClient(app)
    http.post("/login", json={"password": ADMIN})
    return http


def device(client, method, body=None, token=TOKEN):
    return client.request(
        method, "/guards/guard-1/setup", json=body, headers={"X-Guard-Token": token}
    )


def make_room(client, name):
    return client.post("/admin/rooms", json={"name": name}).json()["id"]


def test_phone_reads_its_name_and_the_rooms(client):
    make_room(client, "Kitchen")
    make_room(client, "Garden")
    reply = device(client, "GET").json()
    assert reply["label"] == ""
    assert reply["room_id"] is None
    assert [room["name"] for room in reply["rooms"]] == ["Garden", "Kitchen"]


def test_phone_sets_name_and_room(client):
    kitchen = make_room(client, "Kitchen")
    response = device(client, "PUT", {"label": "  Sink  ", "room_id": kitchen})
    assert response.status_code == 200
    assert response.json() == {"label": "Sink", "room_id": kitchen}
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["label"] == "Sink"
    assert camera["room_id"] == kitchen


def test_name_is_kept_when_the_phone_sends_none(client):
    kitchen = make_room(client, "Kitchen")
    device(client, "PUT", {"label": "Sink", "room_id": kitchen})
    assert device(client, "PUT", {"room_id": None}).json()["label"] == "Sink"


def test_changing_the_room_clears_the_general_view(client):
    kitchen = make_room(client, "Kitchen")
    garden = make_room(client, "Garden")
    client.put("/admin/guards/guard-1/setup", json={"label": "Sink", "room_id": kitchen, "general_view": True})
    device(client, "PUT", {"label": "Sink", "room_id": garden})
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["general_view"] is False


def test_keeping_the_room_keeps_the_general_view(client):
    kitchen = make_room(client, "Kitchen")
    client.put("/admin/guards/guard-1/setup", json={"label": "Sink", "room_id": kitchen, "general_view": True})
    device(client, "PUT", {"label": "Sink", "room_id": kitchen})
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["general_view"] is True


def test_unknown_room_is_refused(client):
    assert device(client, "PUT", {"label": "Sink", "room_id": 999}).status_code == 422


def test_setup_needs_the_device_token(client):
    assert device(client, "GET", token="wrong").status_code == 401
    assert device(client, "PUT", {"label": "x"}, token="wrong").status_code == 401


def test_name_is_limited_in_length(client):
    assert device(client, "PUT", {"label": "x" * 41}).status_code == 422


def test_room_left_out_keeps_the_saved_room(client):
    kitchen = make_room(client, "Kitchen")
    device(client, "PUT", {"room_id": kitchen})
    response = device(client, "PUT", {"label": "Sink"})
    assert response.status_code == 200
    assert response.json()["room_id"] == kitchen
    assert device(client, "GET").json()["room_id"] == kitchen


def test_explicit_null_room_clears_the_room(client):
    kitchen = make_room(client, "Kitchen")
    device(client, "PUT", {"room_id": kitchen})
    response = device(client, "PUT", {"room_id": None})
    assert response.status_code == 200
    assert response.json()["room_id"] is None
    assert device(client, "GET").json()["room_id"] is None
