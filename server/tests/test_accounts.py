import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import SESSION_TTL_S, create_app

ADMIN = "correct-horse-battery"
VIEWER_PASSWORD = "viewer-password-1"


@pytest.fixture
def app(tmp_path):
    return create_app(data_dir=tmp_path, guard_tokens={"guard-1": "token-1", "guard-2": "token-2"}, admin_password=ADMIN, admins_need_second_factor=False)


@pytest.fixture
def admin(app):
    client = TestClient(app)
    assert client.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200
    return client


@pytest.fixture
def anonymous(app):
    return TestClient(app)


def make_room(client, name):
    return client.post("/admin/rooms", json={"name": name}).json()["id"]


def place(client, guard_id, room_id, general_view=False):
    return client.put(
        f"/admin/guards/{guard_id}/setup",
        json={"label": guard_id, "room_id": room_id, "general_view": general_view},
    )


def make_viewer(client, username="viewer", password=VIEWER_PASSWORD, is_admin=False):
    response = client.post(
        "/admin/users", json={"username": username, "password": password, "is_admin": is_admin}
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def viewer_client(app, username="viewer", password=VIEWER_PASSWORD):
    client = TestClient(app)
    assert client.post("/login", json={"username": username, "password": password}).status_code == 200
    return client


def test_session_lasts_four_hours(admin):
    expires_at = admin.get("/admin/status").json()["expires_at"]
    remaining = expires_at - time.time()
    assert SESSION_TTL_S == 4 * 3600
    assert 4 * 3600 - 60 < remaining <= 4 * 3600


def test_extend_moves_the_expiry_forward(admin):
    before = admin.get("/admin/status").json()["expires_at"]
    response = admin.post("/session/extend")
    assert response.status_code == 200
    assert response.json()["expires_at"] >= before
    assert response.json()["session_seconds"] == SESSION_TTL_S


def test_extend_needs_a_login(anonymous):
    assert anonymous.post("/session/extend").status_code == 401


def test_expired_session_is_refused(admin, tmp_path):
    db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    db.execute("UPDATE sessions SET expires_at = ?", (time.time() - 1,))
    db.commit()
    db.close()
    assert admin.get("/layout").status_code == 401


def test_viewer_logs_in_with_name_and_password(app, admin):
    make_viewer(admin)
    response = TestClient(app).post("/login", json={"username": "VIEWER", "password": VIEWER_PASSWORD})
    assert response.status_code == 200
    assert response.json()["username"] == "viewer"
    assert response.json()["is_admin"] is False


def test_wrong_username_is_refused(app, admin):
    make_viewer(admin)
    assert TestClient(app).post("/login", json={"username": "nobody", "password": VIEWER_PASSWORD}).status_code == 401


def test_old_login_without_a_name_still_signs_in_the_owner(app):
    assert TestClient(app).post("/admin/login", json={"password": ADMIN}).status_code == 200


def test_viewer_cannot_use_admin_endpoints(app, admin):
    make_viewer(admin)
    viewer = viewer_client(app)
    assert viewer.get("/admin/users").status_code == 403
    assert viewer.get("/admin/settings").status_code == 403
    assert viewer.post("/admin/rooms", json={"name": "Hall"}).status_code == 403


def test_viewer_sees_only_the_rooms_of_their_groups(app, admin):
    kitchen = make_room(admin, "Kitchen")
    garden = make_room(admin, "Garden")
    place(admin, "guard-1", kitchen)
    place(admin, "guard-2", garden)
    viewer_id = make_viewer(admin)
    group = admin.post("/admin/groups", json={"name": "Family"}).json()
    admin.put(
        f"/admin/groups/{group['id']}",
        json={"name": "Family", "room_ids": [kitchen], "user_ids": [viewer_id]},
    )

    layout = viewer_client(app).get("/layout").json()
    assert [room["name"] for room in layout["rooms"]] == ["Kitchen"]
    assert [camera["guard_id"] for camera in layout["cameras"]] == ["guard-1"]
    assert layout["user"] == {"username": "viewer", "is_admin": False, "second_factor": False, "can_change": False}
    assert "alerts_mode" not in layout


def test_admin_sees_every_room_and_camera(admin):
    kitchen = make_room(admin, "Kitchen")
    place(admin, "guard-1", kitchen)
    layout = admin.get("/layout").json()
    assert [room["name"] for room in layout["rooms"]] == ["Kitchen"]
    assert {camera["guard_id"] for camera in layout["cameras"]} == {"guard-1", "guard-2"}


def test_viewer_gets_not_found_for_a_camera_outside_their_groups(app, admin):
    kitchen = make_room(admin, "Kitchen")
    place(admin, "guard-1", kitchen)
    make_viewer(admin)
    viewer = viewer_client(app)
    assert viewer.get("/guards/guard-1/events").status_code == 404
    assert viewer.get("/guards/guard-1/segments").status_code == 404
    assert viewer.get("/guards/guard-1/snapshot").status_code == 404


def test_viewer_cannot_see_a_camera_without_a_room(app, admin):
    make_viewer(admin)
    viewer = viewer_client(app)
    assert viewer.get("/guards/guard-2/events").status_code == 404
    assert viewer.get("/layout").json()["cameras"] == []


def test_removing_a_room_removes_it_from_groups(app, admin):
    kitchen = make_room(admin, "Kitchen")
    group = admin.post("/admin/groups", json={"name": "Family"}).json()
    admin.put(f"/admin/groups/{group['id']}", json={"name": "Family", "room_ids": [kitchen], "user_ids": []})
    admin.delete(f"/admin/rooms/{kitchen}")
    assert admin.get("/admin/groups").json()[0]["room_ids"] == []


def test_group_update_replaces_rooms_and_members(admin):
    kitchen = make_room(admin, "Kitchen")
    garden = make_room(admin, "Garden")
    viewer_id = make_viewer(admin)
    group = admin.post("/admin/groups", json={"name": "Family"}).json()
    response = admin.put(
        f"/admin/groups/{group['id']}",
        json={"name": "Family", "room_ids": [kitchen, garden], "user_ids": [viewer_id]},
    )
    assert response.json()["room_ids"] == [kitchen, garden]
    assert response.json()["user_ids"] == [viewer_id]
    response = admin.put(
        f"/admin/groups/{group['id']}", json={"name": "Family", "room_ids": [garden], "user_ids": []}
    )
    assert response.json()["room_ids"] == [garden]
    assert response.json()["user_ids"] == []


def test_group_refuses_unknown_room_and_user(admin):
    group = admin.post("/admin/groups", json={"name": "Family"}).json()
    assert admin.put(
        f"/admin/groups/{group['id']}", json={"name": "Family", "room_ids": [999], "user_ids": []}
    ).status_code == 422
    assert admin.put(
        f"/admin/groups/{group['id']}", json={"name": "Family", "room_ids": [], "user_ids": [999]}
    ).status_code == 422


def test_group_names_are_unique(admin):
    admin.post("/admin/groups", json={"name": "Family"})
    assert admin.post("/admin/groups", json={"name": "family"}).status_code == 409


def test_deleting_a_group_removes_its_access(app, admin):
    kitchen = make_room(admin, "Kitchen")
    place(admin, "guard-1", kitchen)
    viewer_id = make_viewer(admin)
    group = admin.post("/admin/groups", json={"name": "Family"}).json()
    admin.put(f"/admin/groups/{group['id']}", json={"name": "Family", "room_ids": [kitchen], "user_ids": [viewer_id]})
    admin.delete(f"/admin/groups/{group['id']}")
    assert viewer_client(app).get("/layout").json()["cameras"] == []


def test_usernames_are_unique_and_safe(admin):
    make_viewer(admin)
    assert admin.post("/admin/users", json={"username": "Viewer", "password": VIEWER_PASSWORD}).status_code == 409
    assert admin.post("/admin/users", json={"username": "bad name", "password": VIEWER_PASSWORD}).status_code == 422


def test_short_viewer_password_is_refused(admin):
    assert admin.post("/admin/users", json={"username": "viewer", "password": "short"}).status_code == 422


def test_password_change_signs_the_viewer_out(app, admin):
    user_id = make_viewer(admin)
    viewer = viewer_client(app)
    assert viewer.get("/layout").status_code == 200
    assert admin.put(f"/admin/users/{user_id}", json={"password": "new-password-42"}).status_code == 200
    assert viewer.get("/layout").status_code == 401
    assert TestClient(app).post("/login", json={"username": "viewer", "password": "new-password-42"}).status_code == 200


def test_viewer_can_be_made_admin_and_back(app, admin):
    user_id = make_viewer(admin)
    assert admin.put(f"/admin/users/{user_id}", json={"is_admin": True}).json()["is_admin"] is True
    assert viewer_client(app).get("/admin/users").status_code == 200
    assert admin.put(f"/admin/users/{user_id}", json={"is_admin": False}).json()["is_admin"] is False


def test_last_admin_cannot_be_demoted_or_deleted(admin):
    owner_id = admin.get("/admin/users").json()[0]["id"]
    assert admin.put(f"/admin/users/{owner_id}", json={"is_admin": False}).status_code == 409
    assert admin.delete(f"/admin/users/{owner_id}").status_code == 409


def test_deleting_a_viewer_signs_them_out(app, admin):
    user_id = make_viewer(admin)
    viewer = viewer_client(app)
    assert admin.delete(f"/admin/users/{user_id}").status_code == 200
    assert viewer.get("/layout").status_code == 401


def test_user_list_shows_groups(admin):
    user_id = make_viewer(admin)
    group = admin.post("/admin/groups", json={"name": "Family"}).json()
    admin.put(f"/admin/groups/{group['id']}", json={"name": "Family", "room_ids": [], "user_ids": [user_id]})
    listed = {user["username"]: user for user in admin.get("/admin/users").json()}
    assert listed["viewer"]["groups"] == [{"id": group["id"], "name": "Family"}]


def test_old_password_setting_becomes_the_owner_account(tmp_path):
    main_app = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)
    assert main_app is not None
    db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    stored = db.execute("SELECT password_hash FROM users WHERE username = 'admin'").fetchone()[0]
    db.execute("DELETE FROM users")
    db.execute("INSERT INTO settings (key, value) VALUES ('admin_password_hash', ?)", (stored,))
    db.commit()
    db.close()
    migrated = TestClient(create_app(data_dir=tmp_path))
    assert migrated.post("/login", json={"password": ADMIN}).status_code == 200


def test_footage_can_be_deleted_by_admin_only(app, admin, tmp_path):
    kitchen = make_room(admin, "Kitchen")
    place(admin, "guard-1", kitchen)
    make_viewer(admin)
    headers = {"X-Guard-Token": "token-1"}
    response = TestClient(app).post(
        "/guards/guard-1/segments",
        data={"started_at": 1000.0, "ended_at": 1060.0},
        files={"file": ("clip.mp4", b"fake", "video/mp4")},
        headers=headers,
    )
    segment_id = response.json()["id"]
    viewer = viewer_client(app)
    assert viewer.delete(f"/admin/guards/guard-1/segments/{segment_id}").status_code in (403, 404, 405)
    assert admin.delete(f"/admin/guards/guard-1/segments/{segment_id}").status_code == 200
    assert admin.delete(f"/admin/guards/guard-1/segments/{segment_id}").status_code == 404
    assert admin.get("/guards/guard-1/segments").json() == []
    assert not (tmp_path / "guards" / "guard-1" / "1000.000.mp4").exists()


def test_layout_reports_the_newest_motion_per_camera(admin):
    kitchen = make_room(admin, "Kitchen")
    place(admin, "guard-1", kitchen)
    admin.post("/guards/guard-1/movements", json={"started_at": 500.0, "ended_at": 520.0}, headers={"X-Guard-Token": "token-1"})
    admin.post("/guards/guard-1/movements", json={"started_at": 900.0, "ended_at": 910.0}, headers={"X-Guard-Token": "token-1"})
    camera = next(c for c in admin.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert camera["last_motion_at"] == 900.0
    other = next(c for c in admin.get("/layout").json()["cameras"] if c["guard_id"] == "guard-2")
    assert other["last_motion_at"] is None
