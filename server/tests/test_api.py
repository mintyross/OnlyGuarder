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


OWNER = "owner-token"


@pytest.fixture
def owner_client(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, owner_token=OWNER)
    return TestClient(app)


def put_quota(client, quota_bytes, token=OWNER):
    return client.put("/settings/storage", json={"quota_bytes": quota_bytes}, headers={"X-Owner-Token": token})


def test_storage_is_unlimited_until_a_quota_is_set(owner_client):
    upload(owner_client, payload=b"x" * 100)
    settings = owner_client.get("/settings/storage").json()
    assert settings == {"quota_bytes": None, "used_bytes": 100}


def test_setting_a_quota_deletes_the_oldest_footage(owner_client):
    upload(owner_client, started_at=1000.0, ended_at=1060.0, payload=b"x" * 100)
    upload(owner_client, started_at=2000.0, ended_at=2060.0, payload=b"x" * 100)
    upload(owner_client, started_at=3000.0, ended_at=3060.0, payload=b"x" * 100)
    response = put_quota(owner_client, 250)
    assert response.json() == {"quota_bytes": 250, "used_bytes": 200}
    starts = [s["started_at"] for s in owner_client.get("/guards/guard-1/segments").json()]
    assert starts == [2000.0, 3000.0]


def test_upload_over_quota_removes_oldest_file_from_disk(owner_client, tmp_path):
    put_quota(owner_client, 250)
    upload(owner_client, started_at=1000.0, ended_at=1060.0, payload=b"x" * 100)
    upload(owner_client, started_at=2000.0, ended_at=2060.0, payload=b"x" * 100)
    upload(owner_client, started_at=3000.0, ended_at=3060.0, payload=b"x" * 100)
    assert not (tmp_path / "guards" / "guard-1" / "1000.000.mp4").exists()
    assert (tmp_path / "guards" / "guard-1" / "3000.000.mp4").exists()


def test_quota_change_requires_owner_token(owner_client):
    assert put_quota(owner_client, 250, token="wrong").status_code == 401


def test_quota_is_refused_when_no_owner_token_is_configured(client):
    assert put_quota(client, 250, token=OWNER).status_code == 401


def test_negative_quota_is_rejected(owner_client):
    assert put_quota(owner_client, -1).status_code == 422


class RecordingNotifier:
    def __init__(self):
        self.alerts = []

    def __call__(self, title, message):
        self.alerts.append((title, message))


def notifying_client(tmp_path, notifier, failing=False):
    if failing:
        def notifier(title, message):
            raise OSError("ntfy is down")
    app = create_app(
        data_dir=tmp_path,
        guard_tokens={"guard-1": TOKEN},
        notify=notifier,
        alert_min_score=0.5,
    )
    return TestClient(app)


def test_strong_motion_sends_an_alert(tmp_path):
    notifier = RecordingNotifier()
    client = notifying_client(tmp_path, notifier)
    post_event(client, score=0.8)
    assert len(notifier.alerts) == 1
    assert notifier.alerts[0][0] == "Motion: guard-1"


def test_weak_motion_does_not_send_an_alert(tmp_path):
    notifier = RecordingNotifier()
    client = notifying_client(tmp_path, notifier)
    post_event(client, score=0.2)
    assert notifier.alerts == []


def test_retried_event_does_not_alert_twice(tmp_path):
    notifier = RecordingNotifier()
    client = notifying_client(tmp_path, notifier)
    post_event(client, score=0.8)
    post_event(client, score=0.8)
    assert len(notifier.alerts) == 1


def test_failed_alert_does_not_reject_the_event(tmp_path):
    client = notifying_client(tmp_path, None, failing=True)
    response = post_event(client, score=0.8)
    assert response.status_code == 200
    assert len(client.get("/guards/guard-1/events").json()) == 1


def pairing_client(tmp_path, ttl=600):
    app = create_app(data_dir=tmp_path, owner_token=OWNER, pairing_ttl_s=ttl)
    return TestClient(app)


def create_code(client, guard="guard-1", token=OWNER):
    return client.post("/pairing/codes", json={"guard_id": guard}, headers={"X-Owner-Token": token})


def complete(client, code, guard="guard-1"):
    return client.post("/pairing/complete", json={"guard_id": guard, "code": code})


def test_paired_device_can_upload_with_its_new_token(tmp_path):
    client = pairing_client(tmp_path)
    code = create_code(client).json()["code"]
    token = complete(client, code).json()["device_token"]
    response = upload(client, token=token)
    assert response.status_code == 200


def test_pairing_code_is_six_digits(tmp_path):
    client = pairing_client(tmp_path)
    code = create_code(client).json()["code"]
    assert len(code) == 6 and code.isdigit()


def test_pairing_code_works_only_once(tmp_path):
    client = pairing_client(tmp_path)
    code = create_code(client).json()["code"]
    assert complete(client, code).status_code == 200
    assert complete(client, code).status_code == 401


def test_expired_pairing_code_is_refused(tmp_path):
    client = pairing_client(tmp_path, ttl=0)
    code = create_code(client).json()["code"]
    assert complete(client, code).status_code == 401


def test_creating_a_code_requires_owner_token(tmp_path):
    client = pairing_client(tmp_path)
    assert create_code(client, token="wrong").status_code == 401


def test_wrong_code_is_refused(tmp_path):
    client = pairing_client(tmp_path)
    code = create_code(client).json()["code"]
    wrong = "000000" if code != "000000" else "111111"
    assert complete(client, wrong).status_code == 401


def test_repeated_wrong_codes_lock_pairing(tmp_path):
    client = pairing_client(tmp_path)
    code = create_code(client).json()["code"]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert complete(client, wrong).status_code == 401
    assert complete(client, code).status_code == 429


def test_pairing_does_not_reveal_a_stored_token(tmp_path):
    client = pairing_client(tmp_path)
    code = create_code(client).json()["code"]
    token = complete(client, code).json()["device_token"]
    assert upload(client, token="not-the-token").status_code == 401
    assert upload(client, token=token).status_code == 200
