import io

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

TOKEN = "test-token"


@pytest.fixture
def client(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN})
    return TestClient(app)


def upload(client, started_at=1000.0, ended_at=1060.0, token=TOKEN, guard="guard-1", payload=b"fake-mp4"):
    return client.post(
        f"/guards/{guard}/segments",
        data={"started_at": str(started_at), "ended_at": str(ended_at)},
        files={"file": ("segment.mp4", io.BytesIO(payload), "video/mp4")},
        headers={"X-Guard-Token": token},
    )


def test_upload_then_appears_in_timeline(client):
    assert upload(client).status_code == 200
    segments = client.get("/guards/guard-1/segments").json()
    assert len(segments) == 1
    assert segments[0]["started_at"] == 1000.0
    assert segments[0]["size_bytes"] == len(b"fake-mp4")


def test_video_is_served_back_byte_for_byte(client):
    segment_id = upload(client, payload=b"\x00\x01video").json()["id"]
    response = client.get(f"/guards/guard-1/segments/{segment_id}/video")
    assert response.status_code == 200
    assert response.content == b"\x00\x01video"


def test_timeline_is_ordered_by_start_time(client):
    upload(client, started_at=2000.0, ended_at=2060.0)
    upload(client, started_at=1000.0, ended_at=1060.0)
    starts = [s["started_at"] for s in client.get("/guards/guard-1/segments").json()]
    assert starts == [1000.0, 2000.0]


def test_retried_upload_is_not_stored_twice(client):
    first = upload(client).json()
    second = upload(client).json()
    assert second == {"id": first["id"], "duplicate": True}
    assert len(client.get("/guards/guard-1/segments").json()) == 1


def test_wrong_token_is_rejected(client):
    assert upload(client, token="wrong").status_code == 401


def test_unknown_guard_is_rejected(client):
    assert upload(client, guard="guard-9", token=TOKEN).status_code == 401


def test_invalid_guard_id_is_rejected(client):
    assert upload(client, guard="bad.id", token=TOKEN).status_code == 400


def test_end_before_start_is_rejected(client):
    assert upload(client, started_at=1000.0, ended_at=900.0).status_code == 422


def test_video_of_another_guard_is_not_found(client):
    segment_id = upload(client).json()["id"]
    assert client.get(f"/guards/guard-2/segments/{segment_id}/video").status_code == 404


def test_heartbeat_is_accepted(client):
    response = client.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 87, "queue_size": 3},
        headers={"X-Guard-Token": TOKEN},
    )
    assert response.status_code == 200


def test_heartbeat_rejects_impossible_battery(client):
    response = client.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 101, "queue_size": 0},
        headers={"X-Guard-Token": TOKEN},
    )
    assert response.status_code == 422


def post_event(client, started_at=1010.0, ended_at=1020.0, score=0.8, token=TOKEN, guard="guard-1"):
    return client.post(
        f"/guards/{guard}/events",
        json={"started_at": started_at, "ended_at": ended_at, "score": score},
        headers={"X-Guard-Token": token},
    )


def test_motion_event_marks_the_overlapping_segment(client):
    upload(client, started_at=1000.0, ended_at=1060.0)
    upload(client, started_at=2000.0, ended_at=2060.0)
    assert post_event(client, started_at=1010.0, ended_at=1020.0).status_code == 200
    counts = {s["started_at"]: s["motion_events"] for s in client.get("/guards/guard-1/segments").json()}
    assert counts == {1000.0: 1, 2000.0: 0}


def test_event_spanning_two_segments_counts_for_both(client):
    upload(client, started_at=1000.0, ended_at=1060.0)
    upload(client, started_at=1060.0, ended_at=1120.0)
    post_event(client, started_at=1050.0, ended_at=1070.0)
    counts = [s["motion_events"] for s in client.get("/guards/guard-1/segments").json()]
    assert counts == [1, 1]


def test_retried_event_is_not_stored_twice(client):
    first = post_event(client).json()
    second = post_event(client).json()
    assert second == {"id": first["id"], "duplicate": True}
    assert len(client.get("/guards/guard-1/events").json()) == 1


def test_event_with_score_above_one_is_rejected(client):
    assert post_event(client, score=1.5).status_code == 422


def test_event_end_before_start_is_rejected(client):
    assert post_event(client, started_at=1020.0, ended_at=1010.0).status_code == 422


def test_event_requires_device_token(client):
    assert post_event(client, token="wrong").status_code == 401
