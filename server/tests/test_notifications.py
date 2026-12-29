import sqlite3
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.main import ONLINE_WINDOW_S, create_app

ADMIN = "correct-horse-battery"
TOKEN_1 = "token-guard-1"
TOKEN_2 = "token-guard-2"
VIEWER_PW = "viewer-password-1"


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "send_telegram", lambda token, chat, text: calls.append((token, chat, text)))
    return calls


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "OFFLINE_CHECK_S", 3600)
    created = []

    def build(**kwargs):
        options = {
            "data_dir": tmp_path,
            "guard_tokens": {"guard-1": TOKEN_1, "guard-2": TOKEN_2},
            "admin_password": ADMIN, "admins_need_second_factor": False,
            "notify": kwargs.pop("notify", None),
        }
        options.update(kwargs)
        app = create_app(**options)
        app.state.database = options["data_dir"] / "onlyguarder.sqlite3"
        created.append(app)
        return app

    yield build
    for app in created:
        app.state.check_online_transitions = lambda: None


@pytest.fixture
def app(make_client):
    return make_client(startup_grace_s=0)


@pytest.fixture
def admin(app):
    client = TestClient(app)
    assert client.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200
    return client


def configure_alerts(client):
    with closing(sqlite3.connect(client.app.state.database)) as db, db:
        rows = [("telegram_bot_token", "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdef"), ("telegram_chat_id", "42")]
        db.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", rows)


def camera_messages(client):
    """Without the messages about changes that an admin made, which belong to no camera."""
    return [item for item in client.get("/notifications").json()["items"] if item["guard_id"]]


def setup_viewer(app, admin, allowed_rooms):
    user_id = admin.post(
        "/admin/users",
        json={"username": "viewer", "password": VIEWER_PW, "is_admin": False},
    ).json()["id"]
    group_id = admin.post("/admin/groups", json={"name": "Family"}).json()["id"]
    admin.put(
        f"/admin/groups/{group_id}",
        json={"name": "Family", "room_ids": allowed_rooms, "user_ids": [user_id]},
    )
    viewer = TestClient(app)
    assert viewer.post("/login", json={"username": "viewer", "password": VIEWER_PW}).status_code == 200
    return viewer


def test_motion_above_alert_score_records_notification_and_pushes(admin, sent):
    configure_alerts(admin)
    low = admin.post(
        "/guards/guard-1/events",
        json={"started_at": 1000.0, "ended_at": 1002.0, "score": 0.2},
        headers={"X-Guard-Token": TOKEN_1},
    )
    strong = admin.post(
        "/guards/guard-1/events",
        json={"started_at": 1010.0, "ended_at": 1012.0, "score": 0.9},
        headers={"X-Guard-Token": TOKEN_1},
    )
    assert low.status_code == 200
    assert strong.status_code == 200
    assert len(sent) == 1
    assert "Motion: guard-1" in sent[0][2]

    result = admin.get("/notifications").json()
    assert result["unread"] == 1
    [item] = camera_messages(admin)
    assert item["kind"] == "motion"
    assert item["guard_id"] == "guard-1"
    assert item["ref_id"] == strong.json()["id"]
    assert item["muted"] is False
    assert item["title"] == "Motion: guard-1"


def test_movement_records_only_the_first_report_of_a_burst(admin, sent):
    configure_alerts(admin)
    first = admin.post(
        "/guards/guard-1/movements",
        json={"started_at": 1000.0, "ended_at": 1001.0},
        headers={"X-Guard-Token": TOKEN_1},
    )
    second = admin.post(
        "/guards/guard-1/movements",
        json={"started_at": 1010.0, "ended_at": 1011.0},
        headers={"X-Guard-Token": TOKEN_1},
    )
    assert first.status_code == 200
    assert second.status_code == 200
    items = camera_messages(admin)
    assert len(items) == 1
    assert len(sent) == 1
    assert items[0]["kind"] == "movement"
    assert items[0]["ref_id"] == first.json()["id"]


def test_offline_and_online_transitions_are_recorded_once(app, admin, sent, tmp_path):
    configure_alerts(admin)
    admin.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 80, "queue_size": 0},
        headers={"X-Guard-Token": TOKEN_1},
    )
    # The first check only records the starting state
    app.state.check_online_transitions()
    assert camera_messages(admin) == []

    db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    db.execute("UPDATE heartbeats SET last_seen = ?", (time.time() - ONLINE_WINDOW_S - 5,))
    db.commit()
    db.close()

    app.state.check_online_transitions()
    app.state.check_online_transitions()
    items = camera_messages(admin)
    assert len(items) == 1
    assert items[0]["kind"] == "offline"
    assert len(sent) == 1
    assert "Camera offline" in sent[0][2]

    admin.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 80, "queue_size": 0},
        headers={"X-Guard-Token": TOKEN_1},
    )
    app.state.check_online_transitions()
    items = camera_messages(admin)
    assert [item["kind"] for item in items] == ["online", "offline"]
    assert len(sent) == 2


def test_startup_grace_suppresses_initial_offline_reports(make_client, tmp_path, sent):
    app = make_client()
    client = TestClient(app)
    assert client.post("/login", json={"password": ADMIN}).status_code == 200
    configure_alerts(client)
    db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    db.execute("UPDATE heartbeats SET last_seen = ?", (time.time() - ONLINE_WINDOW_S - 5,))
    db.commit()
    db.close()
    app.state.check_online_transitions()
    assert camera_messages(client) == []
    assert sent == []


def test_home_mode_mutes_notifications_and_pushes(make_client, admin, sent):
    configure_alerts(admin)
    assert admin.get("/admin/settings").json()["alerts_mode"] == "away"
    assert admin.put("/admin/alerts-mode", json={"mode": "home"}).status_code == 200
    assert admin.get("/admin/settings").json()["alerts_mode"] == "home"

    admin.post(
        "/guards/guard-1/events",
        json={"started_at": 1000.0, "ended_at": 1002.0, "score": 0.9},
        headers={"X-Guard-Token": TOKEN_1},
    )
    items = camera_messages(admin)
    assert len(items) == 1
    assert items[0]["muted"] is True
    assert sent == []

    assert admin.put("/admin/alerts-mode", json={"mode": "away"}).json()["alerts_mode"] == "away"
    admin.post(
        "/guards/guard-1/events",
        json={"started_at": 1010.0, "ended_at": 1012.0, "score": 0.9},
        headers={"X-Guard-Token": TOKEN_1},
    )
    assert len(camera_messages(admin)) == 2
    assert len(sent) == 1


def test_notifications_and_alerts_mode_enforce_login_and_admin(app, admin):
    anonymous = TestClient(app)
    assert anonymous.get("/notifications").status_code == 401
    assert anonymous.post("/notifications/seen", json={"up_to_id": 1}).status_code == 401
    assert anonymous.put("/admin/alerts-mode", json={"mode": "home"}).status_code == 401

    kitchen = admin.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    admin.put(
        "/admin/guards/guard-1/setup",
        json={"label": "Gate", "room_id": kitchen, "general_view": False},
    )
    viewer = setup_viewer(app, admin, [kitchen])
    assert viewer.put("/admin/alerts-mode", json={"mode": "home"}).status_code == 403
    assert viewer.get("/notifications").status_code == 200


def test_notifications_filter_by_groups_and_seen_is_per_account(app, admin):
    kitchen = admin.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    garden = admin.post("/admin/rooms", json={"name": "Garden"}).json()["id"]
    admin.put("/admin/guards/guard-1/setup", json={"label": "Gate", "room_id": kitchen, "general_view": False})
    admin.put("/admin/guards/guard-2/setup", json={"label": "Back", "room_id": garden, "general_view": False})

    admin.post("/guards/guard-1/events", json={"started_at": 1000.0, "ended_at": 1002.0, "score": 0.9}, headers={"X-Guard-Token": TOKEN_1})
    admin.post("/guards/guard-2/events", json={"started_at": 1010.0, "ended_at": 1012.0, "score": 0.9}, headers={"X-Guard-Token": TOKEN_2})

    viewer = setup_viewer(app, admin, [kitchen])
    viewer_items = viewer.get("/notifications").json()
    assert len(viewer_items["items"]) == 1
    assert viewer_items["items"][0]["guard_id"] == "guard-1"
    assert viewer_items["unread"] == 1
    # The two cameras, and the changed group
    assert admin.get("/notifications").json()["unread"] == 3

    up_to_id = viewer_items["items"][0]["id"]
    assert viewer.post("/notifications/seen", json={"up_to_id": up_to_id}).status_code == 200
    assert viewer.get("/notifications").json()["unread"] == 0
    # Marking seen is per account, so the admin still has all of them unread
    assert admin.get("/notifications").json()["unread"] == 3
