from fastapi.testclient import TestClient

from app.main import create_app

TOKEN = "test-token"
ADMIN = "correct-horse-battery"


def heartbeat(client, token=TOKEN, guard="guard-1"):
    response = client.post(
        f"/guards/{guard}/heartbeat",
        json={"battery": 80, "queue_size": 0, "recording": True, "moving": False},
        headers={"X-Guard-Token": token},
    )
    assert response.status_code == 200
    return response.json()


def set_control(client, recording, resolution=None, guard="guard-1"):
    return client.put(
        f"/admin/guards/{guard}/control",
        json={"recording": recording, "resolution": resolution},
    )


def logged_in(app):
    client = TestClient(app)
    assert client.post("/admin/login", json={"password": ADMIN}).status_code == 200
    return client


def test_heartbeat_reply_defaults_to_recording_with_no_resolution_change(tmp_path):
    client = logged_in(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False))
    reply = heartbeat(client)
    assert reply["recording"] is True
    assert reply["resolution"] is None


def test_pause_and_resume_reach_the_phone_in_the_heartbeat_reply(tmp_path):
    client = logged_in(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False))
    assert set_control(client, recording=False).status_code == 200
    assert heartbeat(client)["recording"] is False
    assert set_control(client, recording=True).status_code == 200
    assert heartbeat(client)["recording"] is True


def test_resolution_is_sent_until_it_is_changed(tmp_path):
    client = logged_in(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False))
    set_control(client, recording=True, resolution="FULL_HD")
    assert heartbeat(client)["resolution"] == "FULL_HD"
    set_control(client, recording=True, resolution="SD")
    assert heartbeat(client)["resolution"] == "SD"


def test_control_rejects_unknown_resolution(tmp_path):
    client = logged_in(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False))
    assert set_control(client, recording=True, resolution="4K").status_code == 422


def test_control_for_unknown_guard_is_not_found(tmp_path):
    client = logged_in(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False))
    assert set_control(client, recording=False, guard="ghost").status_code == 404


def test_control_needs_the_admin_login(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False)
    anonymous = TestClient(app)
    response = anonymous.put("/admin/guards/guard-1/control", json={"recording": False, "resolution": None})
    assert response.status_code == 401


def test_layout_shows_the_requested_state(tmp_path):
    client = logged_in(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False))
    set_control(client, recording=False, resolution="HD")
    camera = next(c for c in client.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["desired_recording"] is False
    assert camera["desired_resolution"] == "HD"
