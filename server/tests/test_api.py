import io
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

TOKEN = "test-token"
ADMIN = "correct-horse-battery"


def logged_in(app):
    client = TestClient(app)
    response = client.post("/admin/login", json={"password": ADMIN})
    assert response.status_code == 200
    return client


@pytest.fixture
def client(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False)
    return logged_in(app)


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


def test_heartbeat_appears_in_the_admin_guard_list(client):
    client.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 87, "queue_size": 3},
        headers={"X-Guard-Token": TOKEN},
    )
    guards = client.get("/admin/guards").json()
    assert guards[0]["guard_id"] == "guard-1"
    assert guards[0]["battery"] == 87
    assert guards[0]["queue_size"] == 3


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


# Admin panel: login, setup and settings

@pytest.fixture
def anonymous(tmp_path):
    return TestClient(create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False))


def test_footage_needs_a_login(tmp_path, anonymous, client):
    upload(client)
    assert anonymous.get("/guards/guard-1/segments").status_code == 401
    assert anonymous.get("/guards/guard-1/events").status_code == 401
    assert anonymous.get("/guards/guard-1/segments/1/video").status_code == 401


def test_admin_settings_need_a_login(anonymous):
    assert anonymous.get("/admin/settings").status_code == 401
    assert anonymous.get("/admin/guards").status_code == 401
    assert anonymous.post("/admin/pairing-codes", json={"guard_id": "guard-1"}).status_code == 401


def test_wrong_password_is_refused(anonymous):
    assert anonymous.post("/admin/login", json={"password": "nope"}).status_code == 401


def test_repeated_wrong_passwords_make_the_login_wait(anonymous):
    for _ in range(6):
        assert anonymous.post("/admin/login", json={"password": "nope"}).status_code == 401
    assert anonymous.post("/admin/login", json={"password": ADMIN}).status_code == 429


def test_logout_ends_the_session(client):
    assert client.post("/admin/logout").status_code == 200
    assert client.get("/guards/guard-1/segments").status_code == 401


def test_admin_page_is_served(anonymous):
    response = anonymous.get("/admin")
    assert response.status_code == 200
    assert "OnlyGuarder admin" in response.text


def test_password_is_stored_as_a_hash(tmp_path):
    logged_in(create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False))
    db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    stored = db.execute("SELECT password_hash FROM users WHERE username = 'admin'").fetchone()[0]
    db.close()
    assert stored.startswith("pbkdf2_sha256$")
    assert ADMIN not in stored


def test_first_start_asks_for_a_setup_code(tmp_path):
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)
    assert app.state.setup_code is not None
    status = client.get("/admin/status").json()
    assert status["configured"] is False
    assert status["logged_in"] is False


def test_setup_with_the_code_sets_the_password(tmp_path):
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)
    response = client.post(
        "/admin/setup",
        json={"setup_code": app.state.setup_code, "password": "new-password-123"},
    )
    assert response.status_code == 200
    status = client.get("/admin/status").json()
    assert status["configured"] is True
    assert status["logged_in"] is True
    assert status["username"] == "admin"
    assert status["is_admin"] is True
    assert app.state.setup_code is None


def test_setup_refuses_a_wrong_code(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    response = client.post("/admin/setup", json={"setup_code": "wrong", "password": "new-password-123"})
    assert response.status_code == 401


def test_setup_refuses_a_short_password(tmp_path):
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)
    response = client.post("/admin/setup", json={"setup_code": app.state.setup_code, "password": "short"})
    assert response.status_code == 422


def test_setup_cannot_run_twice(tmp_path):
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)
    code = app.state.setup_code
    client.post("/admin/setup", json={"setup_code": code, "password": "new-password-123"})
    assert client.post("/admin/setup", json={"setup_code": code, "password": "other-password-1"}).status_code == 409


def settings_body(quota_bytes, ntfy_url="", alert_min_score=0.5):
    return {"quota_bytes": quota_bytes, "ntfy_url": ntfy_url, "alert_min_score": alert_min_score}


@pytest.fixture
def admin_client(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False)
    return logged_in(app)


def put_settings(client, quota_bytes):
    return client.put("/admin/settings", json=settings_body(quota_bytes))


def test_storage_is_unlimited_until_a_quota_is_set(admin_client):
    upload(admin_client, payload=b"x" * 100)
    settings = admin_client.get("/admin/settings").json()
    assert settings["quota_bytes"] is None
    assert settings["used_bytes"] == 100


def test_setting_a_quota_deletes_the_oldest_footage(admin_client):
    upload(admin_client, started_at=1000.0, ended_at=1060.0, payload=b"x" * 100)
    upload(admin_client, started_at=2000.0, ended_at=2060.0, payload=b"x" * 100)
    upload(admin_client, started_at=3000.0, ended_at=3060.0, payload=b"x" * 100)
    response = put_settings(admin_client, 250)
    assert response.json()["quota_bytes"] == 250
    assert response.json()["used_bytes"] == 200
    starts = [s["started_at"] for s in admin_client.get("/guards/guard-1/segments").json()]
    assert starts == [2000.0, 3000.0]


def test_upload_over_quota_removes_oldest_file_from_disk(admin_client, tmp_path):
    put_settings(admin_client, 250)
    upload(admin_client, started_at=1000.0, ended_at=1060.0, payload=b"x" * 100)
    upload(admin_client, started_at=2000.0, ended_at=2060.0, payload=b"x" * 100)
    upload(admin_client, started_at=3000.0, ended_at=3060.0, payload=b"x" * 100)
    assert not (tmp_path / "guards" / "guard-1" / "1000.000.mp4").exists()
    assert (tmp_path / "guards" / "guard-1" / "3000.000.mp4").exists()


def test_settings_change_needs_a_login(tmp_path):
    app = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)
    assert put_settings(TestClient(app), 250).status_code == 401


def test_negative_quota_is_rejected(admin_client):
    assert put_settings(admin_client, -1).status_code == 422


def test_ntfy_address_must_be_http(admin_client):
    response = admin_client.put("/admin/settings", json=settings_body(None, ntfy_url="ftp://example.net/x"))
    assert response.status_code == 422


def test_alert_settings_are_saved_and_returned(admin_client):
    admin_client.put(
        "/admin/settings",
        json=settings_body(None, ntfy_url="https://ntfy.example.net/onlyguarder", alert_min_score=0.7),
    )
    saved = admin_client.get("/admin/settings").json()
    assert saved["ntfy_url"] == "https://ntfy.example.net/onlyguarder"
    assert saved["alert_min_score"] == 0.7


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
        admin_password=ADMIN, admins_need_second_factor=False,
        notify=notifier,
    )
    return logged_in(app)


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


# Device pairing with codes created in the admin panel

def pairing_client(tmp_path, ttl=600):
    app = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False, pairing_ttl_s=ttl)
    return logged_in(app)


def create_code(client, guard="guard-1"):
    return client.post("/admin/pairing-codes", json={"guard_id": guard})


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


def test_creating_a_code_requires_a_login(tmp_path):
    anonymous = TestClient(create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False))
    assert create_code(anonymous).status_code == 401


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


def test_new_phone_starts_at_medium_sensitivity(admin_client):
    response = admin_client.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 80, "queue_size": 0},
        headers={"X-Guard-Token": TOKEN},
    )
    assert response.json()["motion_sensitivity"] == "medium"
    assert admin_client.get("/admin/guards").json()[0]["motion_sensitivity"] == "medium"


def test_admin_sets_sensitivity_for_one_phone(admin_client):
    admin_client.put("/admin/guards/guard-1/sensitivity", json={"motion_sensitivity": "high"})
    response = admin_client.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 80, "queue_size": 0},
        headers={"X-Guard-Token": TOKEN},
    )
    assert response.json()["motion_sensitivity"] == "high"


def test_phone_sets_its_own_sensitivity(admin_client):
    response = admin_client.put(
        "/guards/guard-1/sensitivity",
        json={"motion_sensitivity": "low"},
        headers={"X-Guard-Token": TOKEN},
    )
    assert response.status_code == 200
    assert admin_client.get("/admin/guards").json()[0]["motion_sensitivity"] == "low"


def test_phone_cannot_set_sensitivity_without_its_token(admin_client):
    response = admin_client.put(
        "/guards/guard-1/sensitivity",
        json={"motion_sensitivity": "low"},
        headers={"X-Guard-Token": "wrong"},
    )
    assert response.status_code == 401


def test_unknown_motion_sensitivity_is_rejected(admin_client):
    response = admin_client.put(
        "/admin/guards/guard-1/sensitivity", json={"motion_sensitivity": "extreme"}
    )
    assert response.status_code == 422


def test_sensitivity_of_an_unknown_guard_is_not_found(admin_client):
    response = admin_client.put(
        "/admin/guards/guard-9/sensitivity", json={"motion_sensitivity": "high"}
    )
    assert response.status_code == 404


def test_admin_removes_a_guard_and_revokes_its_token(admin_client):
    response = admin_client.delete("/admin/guards/guard-1")
    assert response.status_code == 200
    assert admin_client.get("/admin/guards").json() == []
    refused = admin_client.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 80, "queue_size": 0},
        headers={"X-Guard-Token": TOKEN},
    )
    assert refused.status_code == 401
    # The phone reads this detail and goes back to its pairing screen
    assert refused.json()["detail"] == "guard removed"


def test_removing_an_unknown_guard_is_not_found(admin_client):
    assert admin_client.delete("/admin/guards/guard-9").status_code == 404


def test_global_sensitivity_is_no_longer_a_setting(admin_client):
    saved = admin_client.get("/admin/settings").json()
    assert "motion_sensitivity" not in saved


def movement(client, started_at=2000.0, ended_at=2001.0, token=TOKEN):
    return client.post(
        "/guards/guard-1/movements",
        json={"started_at": started_at, "ended_at": ended_at},
        headers={"X-Guard-Token": token},
    )


def test_movement_is_stored_and_listed_in_the_admin_panel(admin_client):
    assert movement(admin_client, 2000.0, 2001.0).json()["duplicate"] is False
    assert admin_client.get("/admin/guards").json()[0]["last_movement"] == 2000.0


def test_movement_report_closes_the_same_movement(admin_client):
    movement(admin_client, 2000.0, 2001.0)
    response = movement(admin_client, 2000.0, 2030.0)
    assert response.json()["duplicate"] is True


def test_movement_needs_a_device_token(admin_client):
    assert movement(admin_client, token="wrong").status_code == 401


def test_movement_end_must_be_after_start(admin_client):
    assert movement(admin_client, 2000.0, 2000.0).status_code == 422


def test_movement_sends_one_alert_per_minute(tmp_path):
    notifier = RecordingNotifier()
    app = create_app(
        data_dir=tmp_path,
        guard_tokens={"guard-1": TOKEN},
        admin_password=ADMIN, admins_need_second_factor=False,
        notify=notifier,
    )
    client = logged_in(app)
    movement(client, 2000.0, 2001.0)
    movement(client, 2100.0, 2101.0)
    assert len(notifier.alerts) == 1
    assert notifier.alerts[0][0] == "Camera moved: guard-1"


def test_failed_movement_alert_does_not_reject_the_movement(tmp_path):
    client = notifying_client(tmp_path, None, failing=True)
    assert movement(client, 2000.0, 2001.0).status_code == 200


def test_paused_phone_is_shown_as_paused(admin_client):
    admin_client.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 15, "queue_size": 0, "recording": False},
        headers={"X-Guard-Token": TOKEN},
    )
    assert admin_client.get("/admin/guards").json()[0]["recording"] is False


def test_heartbeat_without_recording_flag_counts_as_recording(admin_client):
    admin_client.post(
        "/guards/guard-1/heartbeat",
        json={"battery": 60, "queue_size": 1},
        headers={"X-Guard-Token": TOKEN},
    )
    assert admin_client.get("/admin/guards").json()[0]["recording"] is True


def test_old_database_gets_the_recording_column(tmp_path):
    import sqlite3

    old = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
    old.executescript(
        "CREATE TABLE heartbeats (guard_id TEXT PRIMARY KEY, last_seen REAL NOT NULL, "
        "battery INTEGER NOT NULL, queue_size INTEGER NOT NULL);"
        "INSERT INTO heartbeats VALUES ('guard-1', 1.0, 50, 2);"
    )
    old.close()

    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False)
    guards = logged_in(app).get("/admin/guards").json()
    assert guards[0]["recording"] is True
    assert guards[0]["battery"] == 50
