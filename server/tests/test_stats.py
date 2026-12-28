import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ADMIN = "correct-horse-battery"
TOKEN_1 = "token-guard-1"
TOKEN_2 = "token-guard-2"
VIEWER_PW = "viewer-password-1"


def day_start_now():
    lt = time.localtime()
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def make_app(tmp_path):
    return create_app(
        data_dir=tmp_path,
        guard_tokens={"guard-1": TOKEN_1, "guard-2": TOKEN_2},
        admin_password=ADMIN, admins_need_second_factor=False,
    )


def login(app, username="admin", password=ADMIN):
    client = TestClient(app)
    assert client.post("/login", json={"username": username, "password": password}).status_code == 200
    return client


def upload_segment(client, guard_id, started_at, size, token):
    assert client.post(
        f"/guards/{guard_id}/segments",
        data={"started_at": started_at, "ended_at": started_at + 60},
        files={"file": ("clip.mp4", b"x" * size, "video/mp4")},
        headers={"X-Guard-Token": token},
    ).status_code == 200


def test_stats_count_incidents_hourly_activity_and_online_cameras(tmp_path):
    app = make_app(tmp_path)
    admin = login(app)
    day = day_start_now()
    kitchen = admin.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    garden = admin.post("/admin/rooms", json={"name": "Garden"}).json()["id"]
    admin.put("/admin/guards/guard-1/setup", json={"label": "Gate", "room_id": kitchen, "general_view": False})
    admin.put("/admin/guards/guard-2/setup", json={"label": "Back", "room_id": garden, "general_view": False})

    admin.post("/guards/guard-1/heartbeat", json={"battery": 80, "queue_size": 0}, headers={"X-Guard-Token": TOKEN_1})
    # Two close events group into one incident in hour 1
    admin.post("/guards/guard-1/events", json={"started_at": day + 3600, "ended_at": day + 3605, "score": 0.8}, headers={"X-Guard-Token": TOKEN_1})
    admin.post("/guards/guard-1/events", json={"started_at": day + 3606, "ended_at": day + 3611, "score": 0.9}, headers={"X-Guard-Token": TOKEN_1})
    # One event yesterday in hour 23
    admin.post("/guards/guard-2/events", json={"started_at": day - 600, "ended_at": day - 595, "score": 0.7}, headers={"X-Guard-Token": TOKEN_2})
    # Phone movement is not motion, so it does not affect last_motion
    admin.post("/guards/guard-2/movements", json={"started_at": day + 7200, "ended_at": day + 7205}, headers={"X-Guard-Token": TOKEN_2})

    stats = admin.get(f"/stats?day_start={day}").json()
    assert stats["cameras_online"] == 1
    assert stats["cameras_total"] == 2
    assert stats["incidents_today"] == 1
    assert stats["incidents_yesterday"] == 1
    assert stats["hourly_today"][1] == 1
    assert sum(stats["hourly_today"]) == 1
    assert stats["hourly_yesterday"][23] == 1
    assert sum(stats["hourly_yesterday"]) == 1

    last_motion = {row["guard_id"]: row["last_event_at"] for row in stats["last_motion"]}
    assert last_motion == {"guard-1": day + 3606.0, "guard-2": day - 600.0}

    activity = {row["guard_id"]: row["buckets"] for row in stats["activity"]}
    assert activity["guard-1"][1] == 2
    assert sum(activity["guard-2"]) == 0


def test_storage_is_admin_only_and_reports_quota_and_forecast(tmp_path):
    app = make_app(tmp_path)
    admin = login(app)
    day = day_start_now()
    kitchen = admin.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    admin.put("/admin/guards/guard-1/setup", json={"label": "Gate", "room_id": kitchen, "general_view": False})

    upload_segment(admin, "guard-1", time.time() - 120, 700, TOKEN_1)
    assert admin.put("/admin/guards/guard-1/protect", json={
        "from": time.time() - 130, "to": time.time() - 110, "protected": True,
    }).status_code == 200
    settings = admin.get("/admin/settings").json()
    assert admin.put("/admin/settings", json={**settings, "quota_bytes": 1000}).status_code == 200

    storage = admin.get(f"/stats?day_start={day}").json()["storage"]
    assert storage["used_bytes"] == 700
    assert storage["protected_bytes"] == 700
    assert storage["quota_bytes"] == 1000
    assert storage["rate_bytes_per_day"] == pytest.approx(100.0)
    assert storage["forecast_kind"] == "full"
    assert storage["forecast_days"] == 3
    assert storage["over_quota_protected"] is False

    user_id = admin.post("/admin/users", json={"username": "viewer", "password": VIEWER_PW, "is_admin": False}).json()["id"]
    group_id = admin.post("/admin/groups", json={"name": "Family"}).json()["id"]
    admin.put(f"/admin/groups/{group_id}", json={"name": "Family", "room_ids": [kitchen], "user_ids": [user_id]})
    viewer = login(app, "viewer", VIEWER_PW)
    assert "storage" not in viewer.get(f"/stats?day_start={day}").json()


def test_stats_filter_by_viewer_groups_and_require_login(tmp_path):
    app = make_app(tmp_path)
    admin = login(app)
    day = day_start_now()
    kitchen = admin.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    garden = admin.post("/admin/rooms", json={"name": "Garden"}).json()["id"]
    admin.put("/admin/guards/guard-1/setup", json={"label": "Gate", "room_id": kitchen, "general_view": False})
    admin.put("/admin/guards/guard-2/setup", json={"label": "Back", "room_id": garden, "general_view": False})
    admin.post("/guards/guard-1/heartbeat", json={"battery": 80, "queue_size": 0}, headers={"X-Guard-Token": TOKEN_1})
    admin.post("/guards/guard-2/heartbeat", json={"battery": 80, "queue_size": 0}, headers={"X-Guard-Token": TOKEN_2})
    admin.post("/guards/guard-1/events", json={"started_at": day + 100, "ended_at": day + 105, "score": 0.8}, headers={"X-Guard-Token": TOKEN_1})
    admin.post("/guards/guard-2/events", json={"started_at": day + 200, "ended_at": day + 205, "score": 0.8}, headers={"X-Guard-Token": TOKEN_2})

    assert TestClient(app).get(f"/stats?day_start={day}").status_code == 401
    user_id = admin.post("/admin/users", json={"username": "viewer", "password": VIEWER_PW, "is_admin": False}).json()["id"]
    group_id = admin.post("/admin/groups", json={"name": "Family"}).json()["id"]
    admin.put(f"/admin/groups/{group_id}", json={"name": "Family", "room_ids": [kitchen], "user_ids": [user_id]})
    viewer = login(app, "viewer", VIEWER_PW)

    stats = viewer.get(f"/stats?day_start={day}").json()
    assert stats["cameras_total"] == 1
    assert stats["cameras_online"] == 1
    assert stats["incidents_today"] == 1
    assert [row["guard_id"] for row in stats["last_motion"]] == ["guard-1"]
    assert [row["guard_id"] for row in stats["activity"]] == ["guard-1"]
