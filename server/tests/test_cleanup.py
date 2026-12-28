import pytest
from fastapi.testclient import TestClient

from app.main import CLEANUP_USED_RATIO, create_app

TOKEN = "cleanup-token"
ADMIN = "correct-horse-battery"


@pytest.fixture
def client(tmp_path):
    http = TestClient(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False))
    assert http.post("/login", json={"password": ADMIN}).status_code == 200
    # Uploaded out of order: quiet, strong, weak, quiet and older
    for started_at in (1060.0, 1120.0, 1180.0, 1000.0):
        http.post(
            "/guards/guard-1/segments",
            data={"started_at": started_at, "ended_at": started_at + 60},
            files={"file": ("clip.mp4", b"x" * 100, "video/mp4")},
            headers={"X-Guard-Token": TOKEN},
        )
    for started_at, score in ((1130.0, 0.9), (1190.0, 0.2)):
        http.post(
            "/guards/guard-1/events",
            json={"started_at": started_at, "ended_at": started_at + 5, "score": score},
            headers={"X-Guard-Token": TOKEN},
        )
    return http


def test_lowest_score_goes_first_and_then_the_oldest(client):
    plan = client.get("/admin/cleanup?free_bytes=10000").json()
    assert [(s["started_at"], s["score"]) for s in plan["segments"]] == [
        (1000.0, 0.0), (1060.0, 0.0), (1180.0, 0.2), (1120.0, 0.9),
    ]
    assert plan["available_bytes"] == 400


def test_plan_stops_at_the_wanted_size_and_deletes_nothing(client):
    plan = client.get("/admin/cleanup?free_bytes=150").json()
    assert [s["started_at"] for s in plan["segments"]] == [1000.0, 1060.0]
    assert plan["bytes"] == 200
    assert len(client.get("/guards/guard-1/segments").json()) == 4


def test_only_the_confirmed_recordings_are_deleted(client, tmp_path):
    plan = client.get("/admin/cleanup?free_bytes=150").json()
    result = client.post("/admin/cleanup", json={"segment_ids": [s["id"] for s in plan["segments"]]})
    assert result.json() == {"removed": 2, "freed_bytes": 200}
    assert [s["started_at"] for s in client.get("/guards/guard-1/segments").json()] == [1120.0, 1180.0]
    assert len(list((tmp_path / "guards" / "guard-1").glob("*.mp4"))) == 2


def test_footage_kept_after_the_list_was_shown_stays(client):
    plan = client.get("/admin/cleanup?free_bytes=150").json()
    client.put("/admin/guards/guard-1/protect", json={"from": 1000.0, "to": 1050.0, "protected": True})
    result = client.post("/admin/cleanup", json={"segment_ids": [s["id"] for s in plan["segments"]]})
    assert result.json()["removed"] == 1
    assert client.get("/admin/cleanup?free_bytes=150").json()["segments"][0]["started_at"] == 1180.0


def test_cleanup_is_admin_only(client):
    client.post("/admin/users", json={"username": "viewer", "password": "viewer-pass-1", "is_admin": False})
    viewer = TestClient(client.app)
    viewer.post("/login", json={"username": "viewer", "password": "viewer-pass-1"})
    assert viewer.get("/admin/cleanup?free_bytes=1").status_code == 403
    assert viewer.post("/admin/cleanup", json={"segment_ids": [1]}).status_code == 403


def test_cleanup_is_suggested_close_to_the_limit(client):
    settings = client.get("/admin/settings").json()
    client.put("/admin/settings", json={**settings, "quota_bytes": int(400 / CLEANUP_USED_RATIO)})
    assert client.get("/stats?day_start=1000").json()["storage"]["cleanup_suggested"] is True
