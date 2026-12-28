import time

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.main import create_app

ADMIN = "correct-horse-battery"
TOKEN = "protect-token"
VIEWER_PW = "viewer-password-1"


@pytest.fixture
def app(tmp_path):
    return create_app(
        data_dir=tmp_path,
        guard_tokens={"guard-1": TOKEN},
        admin_password=ADMIN, admins_need_second_factor=False,
    )


@pytest.fixture
def admin(app):
    client = TestClient(app)
    assert client.post("/login", json={"password": ADMIN}).status_code == 200
    return client


def upload(client, started_at, size=100):
    res = client.post(
        "/guards/guard-1/segments",
        data={"started_at": started_at, "ended_at": started_at + 60},
        files={"file": ("clip.mp4", b"x" * size, "video/mp4")},
        headers={"X-Guard-Token": TOKEN},
    )
    assert res.status_code == 200
    return res.json()["id"]


def test_protect_marks_overlapping_segments_and_is_admin_only(app, admin):
    upload(admin, 1000.0)
    upload(admin, 1060.0)
    upload(admin, 2000.0)
    res = admin.put("/admin/guards/guard-1/protect", json={"from": 1020, "to": 1120, "protected": True})
    assert res.status_code == 200
    assert res.json() == {"updated": 2, "protected": True}

    user_id = admin.post("/admin/users", json={"username": "viewer", "password": VIEWER_PW, "is_admin": False}).json()["id"]
    kitchen = admin.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    group_id = admin.post("/admin/groups", json={"name": "Family"}).json()["id"]
    admin.put(f"/admin/groups/{group_id}", json={"name": "Family", "room_ids": [kitchen], "user_ids": [user_id]})
    admin.put("/admin/guards/guard-1/setup", json={"label": "Gate", "room_id": kitchen, "general_view": False})
    viewer = TestClient(app)
    assert viewer.post("/login", json={"username": "viewer", "password": VIEWER_PW}).status_code == 200
    assert viewer.put("/admin/guards/guard-1/protect", json={"from": 1000, "to": 1100, "protected": False}).status_code == 403

    assert admin.put("/admin/guards/guard-1/protect", json={"from": 1000, "to": 1200, "protected": False}).json()["updated"] == 2
    assert admin.put("/admin/guards/guard-1/protect", json={"from": 1200, "to": 1000, "protected": True}).status_code == 422


def test_quota_deletes_unprotected_segments_only_but_counts_protected_size(admin):
    first = upload(admin, 1000.0)
    second = upload(admin, 1060.0)
    third = upload(admin, 2000.0)
    assert admin.put("/admin/guards/guard-1/protect", json={"from": 1000, "to": 1060, "protected": True}).json()["updated"] == 1

    settings = admin.get("/admin/settings").json()
    assert admin.put("/admin/settings", json={**settings, "quota_bytes": 200}).status_code == 200
    starts = [s["started_at"] for s in admin.get("/guards/guard-1/segments").json()]
    assert starts == [1000.0, 2000.0]
    assert admin.get("/admin/settings").json()["used_bytes"] == 200

    # A protected segment beyond the quota is kept and reported on the dashboard
    assert admin.put("/admin/settings", json={**settings, "quota_bytes": 50}).status_code == 200
    starts = [s["started_at"] for s in admin.get("/guards/guard-1/segments").json()]
    assert starts == [1000.0]
    lt = time.localtime()
    day = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    storage = admin.get(f"/stats?day_start={day}").json()["storage"]
    assert storage["used_bytes"] == 100
    assert storage["protected_bytes"] == 100
    assert storage["over_quota_protected"] is True
    assert storage["forecast_kind"] == "keeps"


def test_video_download_header_and_access(app, admin, monkeypatch):
    segment_id = upload(admin, 1000.0)
    kitchen = admin.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    user_id = admin.post("/admin/users", json={"username": "viewer", "password": VIEWER_PW, "is_admin": False}).json()["id"]
    group_id = admin.post("/admin/groups", json={"name": "Family"}).json()["id"]
    admin.put(f"/admin/groups/{group_id}", json={"name": "Family", "room_ids": [kitchen], "user_ids": [user_id]})
    admin.put("/admin/guards/guard-1/setup", json={"label": "Gate", "room_id": kitchen, "general_view": False})
    viewer = TestClient(app)
    assert viewer.post("/login", json={"username": "viewer", "password": VIEWER_PW}).status_code == 200
    monkeypatch.setattr(main, "export_clip", lambda pieces, output, label, progress: bool(output.parent.mkdir(parents=True, exist_ok=True) or output.write_bytes(b"saved")))

    inline = viewer.get(f"/guards/guard-1/segments/{segment_id}/video")
    assert inline.status_code == 200
    assert "content-disposition" not in inline.headers
    attached = viewer.get(f"/guards/guard-1/segments/{segment_id}/video?download=1")
    assert attached.status_code == 200
    assert attached.headers["content-disposition"].startswith("attachment;")
    assert ".mp4" in attached.headers["content-disposition"]
    assert TestClient(app).get(f"/guards/guard-1/segments/{segment_id}/video?download=1").status_code == 401
