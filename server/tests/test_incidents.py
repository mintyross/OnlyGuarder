import io
import sqlite3

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app.main as main
from app.main import create_app

ADMIN = "correct-horse-battery"
TOKEN_1 = "token-guard-1"
TOKEN_2 = "token-guard-2"
VIEWER_PW = "viewer-password-1"


def jpeg(width=320, height=240, color=(20, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, "JPEG")
    return buf.getvalue()


def assert_watermarked_picture(payload: bytes) -> None:
    image = Image.open(io.BytesIO(payload)).convert("L")
    width, height = image.size
    assert image.crop((0, 0, width, height // 6)).getextrema()[1] > 200
    assert image.crop((0, height - height // 6, width, height)).getextrema()[1] > 200


@pytest.fixture
def app(tmp_path):
    return create_app(
        data_dir=tmp_path,
        guard_tokens={"guard-1": TOKEN_1, "guard-2": TOKEN_2},
        admin_password=ADMIN, admins_need_second_factor=False,
    )


@pytest.fixture
def admin(app):
    client = TestClient(app)
    assert client.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200
    return client


def make_room(client, name):
    return client.post("/admin/rooms", json={"name": name}).json()["id"]


def place(client, guard_id, room_id):
    return client.put(
        f"/admin/guards/{guard_id}/setup",
        json={"label": guard_id, "room_id": room_id, "general_view": False},
    )


def post_event(client, guard_id, started_at, ended_at, score=0.7, token=TOKEN_1):
    res = client.post(
        f"/guards/{guard_id}/events",
        json={"started_at": started_at, "ended_at": ended_at, "score": score},
        headers={"X-Guard-Token": token},
    )
    assert res.status_code == 200
    return res.json()["id"]


def upload_segment(client, guard_id="guard-1", started_at=1000.0, ended_at=1060.0, payload=b"mp4", token=TOKEN_1):
    res = client.post(
        f"/guards/{guard_id}/segments",
        data={"started_at": started_at, "ended_at": ended_at},
        files={"file": ("clip.mp4", payload, "video/mp4")},
        headers={"X-Guard-Token": token},
    )
    assert res.status_code == 200
    return res.json()["id"]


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


def test_events_within_gap_group_into_one_incident_with_strongest_picture(admin):
    e1 = post_event(admin, "guard-1", 1000.0, 1005.0, score=0.4)
    e2 = post_event(admin, "guard-1", 1007.0, 1045.0, score=0.9)
    e3 = post_event(admin, "guard-1", 1200.0, 1204.0, score=0.6)

    incidents = admin.get("/incidents").json()
    assert len(incidents) == 2
    # Newest first
    assert incidents[0] == {
        "id": e3,
        "guard_id": "guard-1",
        "started_at": 1200.0,
        "ended_at": 1204.0,
        "event_count": 1,
        "max_score": 0.6,
        "picture_event_id": e3,
        "clip_seconds": 6.0,
        "footage_ready": False,
        "footage_missing": False,
        "segment": None,
    }
    assert incidents[1] == {
        "id": e1,
        "guard_id": "guard-1",
        "started_at": 1000.0,
        "ended_at": 1045.0,
        "event_count": 2,
        "max_score": 0.9,
        "picture_event_id": e2,
        "clip_seconds": 47.0,
        "footage_ready": False,
        "footage_missing": False,
        "segment": None,
    }


def test_incident_gap_setting_changes_grouping_and_is_admin_only(app, admin):
    kitchen = make_room(admin, "Kitchen")
    place(admin, "guard-1", kitchen)
    post_event(admin, "guard-1", 1000.0, 1005.0, score=0.5)
    post_event(admin, "guard-1", 1040.0, 1045.0, score=0.6)

    settings = admin.get("/admin/settings").json()
    assert settings["incident_gap_seconds"] == 2
    assert len(admin.get("/incidents").json()) == 2

    # Raising the gap joins the two events into one incident
    updated = admin.put(
        "/admin/settings",
        json={
            "quota_bytes": settings["quota_bytes"],
            "alert_min_score": settings["alert_min_score"],
            "incident_gap_seconds": 60,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["incident_gap_seconds"] == 60
    assert len(admin.get("/incidents").json()) == 1

    viewer = setup_viewer(app, admin, [kitchen])
    assert viewer.put("/admin/settings", json={"incident_gap_seconds": 120}).status_code == 403


def test_incidents_support_filters_and_pagination(admin):
    kitchen = make_room(admin, "Kitchen")
    garden = make_room(admin, "Garden")
    place(admin, "guard-1", kitchen)
    place(admin, "guard-2", garden)

    post_event(admin, "guard-1", 1000.0, 1005.0, score=0.3, token=TOKEN_1)
    post_event(admin, "guard-1", 2000.0, 2005.0, score=0.8, token=TOKEN_1)
    post_event(admin, "guard-2", 1500.0, 1505.0, score=0.9, token=TOKEN_2)

    assert len(admin.get(f"/incidents?room_id={kitchen}").json()) == 2
    assert [i["guard_id"] for i in admin.get(f"/incidents?room_id={garden}").json()] == ["guard-2"]
    assert [i["started_at"] for i in admin.get("/incidents?min_score=0.7").json()] == [2000.0, 1500.0]
    assert [i["started_at"] for i in admin.get("/incidents?from=1400&to=1600").json()] == [1500.0]
    assert [i["started_at"] for i in admin.get("/incidents?before=1800").json()] == [1500.0, 1000.0]
    assert len(admin.get("/incidents?limit=2").json()) == 2


def test_incidents_and_pictures_filter_by_viewer_groups(app, admin, monkeypatch):
    kitchen = make_room(admin, "Kitchen")
    garden = make_room(admin, "Garden")
    place(admin, "guard-1", kitchen)
    place(admin, "guard-2", garden)

    upload_segment(admin, "guard-1", 1000.0, 1060.0, token=TOKEN_1)
    upload_segment(admin, "guard-2", 1000.0, 1060.0, token=TOKEN_2)
    e1 = post_event(admin, "guard-1", 1010.0, 1015.0, token=TOKEN_1)
    e2 = post_event(admin, "guard-2", 1020.0, 1025.0, token=TOKEN_2)

    monkeypatch.setattr(
        main,
        "extract_event_picture",
        lambda src, offset, out: (out.parent.mkdir(parents=True, exist_ok=True), out.write_bytes(jpeg()))[1] is not None,
    )

    viewer = setup_viewer(app, admin, [kitchen])
    assert [i["guard_id"] for i in viewer.get("/incidents").json()] == ["guard-1"]
    assert viewer.get(f"/incidents?room_id={garden}").json() == []
    assert viewer.get("/incidents?guard_id=guard-2").status_code == 404
    assert viewer.get(f"/guards/guard-1/events/{e1}/picture").status_code == 200
    assert viewer.get(f"/guards/guard-2/events/{e2}/picture").status_code == 404
    assert viewer.get(f"/guards/guard-2/events/{e2}/video").status_code == 404
    assert TestClient(app).get("/incidents").status_code == 401


def test_phone_event_picture_upload_is_idempotent_and_preferred_over_fallback(admin, monkeypatch):
    event_id = post_event(admin, "guard-1", 1010.0, 1014.0, score=0.8)
    upload_segment(admin, "guard-1", 1000.0, 1060.0)

    fallback_calls = []
    monkeypatch.setattr(
        main,
        "extract_event_picture",
        lambda src, offset, out: fallback_calls.append(offset) or False,
    )

    phone_bytes = jpeg(color=(220, 40, 40))
    first = admin.post(
        "/guards/guard-1/events/1010.0/picture",
        content=phone_bytes,
        headers={"X-Guard-Token": TOKEN_1, "Content-Type": "image/jpeg"},
    )
    second = admin.post(
        "/guards/guard-1/events/1010.0/picture",
        content=phone_bytes,
        headers={"X-Guard-Token": TOKEN_1, "Content-Type": "image/jpeg"},
    )
    assert first.status_code == 200
    assert second.status_code == 200

    served = admin.get(f"/guards/guard-1/events/{event_id}/picture")
    assert served.status_code == 200
    assert served.content != phone_bytes
    assert_watermarked_picture(served.content)
    assert fallback_calls == []


def test_phone_event_picture_validation_and_auth(admin):
    assert admin.post(
        "/guards/guard-1/events/1010.0/picture",
        content=jpeg(),
        headers={"X-Guard-Token": "wrong"},
    ).status_code == 401
    assert admin.post(
        "/guards/guard-1/events/1010.0/picture",
        content=b"not-a-jpeg",
        headers={"X-Guard-Token": TOKEN_1},
    ).status_code == 422


def test_event_picture_falls_back_to_ffmpeg_midpoint_and_caches(admin, monkeypatch):
    upload_segment(admin, "guard-1", 1000.0, 1060.0)
    event_id = post_event(admin, "guard-1", 1010.0, 1016.0, score=0.8)

    calls = []
    fallback_bytes = jpeg(color=(10, 200, 10))

    def fake_extract(source, offset_s, output):
        calls.append(offset_s)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(fallback_bytes)
        return True

    monkeypatch.setattr(main, "extract_event_picture", fake_extract)

    first = admin.get(f"/guards/guard-1/events/{event_id}/picture")
    assert first.status_code == 200
    assert first.content != fallback_bytes
    assert_watermarked_picture(first.content)
    assert calls == [pytest.approx(13.0)]

    second = admin.get(f"/guards/guard-1/events/{event_id}/picture")
    assert second.status_code == 200
    assert len(calls) == 1


def test_event_picture_returns_404_when_no_footage_covers_event(admin):
    event_id = post_event(admin, "guard-1", 1010.0, 1016.0)
    assert admin.get(f"/guards/guard-1/events/{event_id}/picture").status_code == 404


def test_layout_reports_last_event_at(admin):
    post_event(admin, "guard-1", 1010.0, 1016.0)
    post_event(admin, "guard-1", 2010.0, 2016.0)
    cam = next(c for c in admin.get("/layout").json()["cameras"] if c["guard_id"] == "guard-1")
    assert cam["last_event_at"] == 2010.0
    other = next(c for c in admin.get("/layout").json()["cameras"] if c["guard_id"] == "guard-2")
    assert other["last_event_at"] is None


def test_timeline_returns_window_segments_and_incidents_and_filters_by_group(app, admin):
    kitchen = make_room(admin, "Kitchen")
    garden = make_room(admin, "Garden")
    place(admin, "guard-1", kitchen)
    place(admin, "guard-2", garden)

    upload_segment(admin, "guard-1", 1000.0, 1060.0, token=TOKEN_1)
    upload_segment(admin, "guard-1", 2000.0, 2060.0, token=TOKEN_1)
    upload_segment(admin, "guard-2", 1000.0, 1060.0, token=TOKEN_2)
    post_event(admin, "guard-1", 1010.0, 1015.0, score=0.8, token=TOKEN_1)
    post_event(admin, "guard-1", 2010.0, 2015.0, score=0.9, token=TOKEN_1)

    res = admin.get("/guards/guard-1/timeline?from=1000&to=1500")
    assert res.status_code == 200
    body = res.json()
    assert [s["started_at"] for s in body["segments"]] == [1000.0]
    assert [i["started_at"] for i in body["incidents"]] == [1010.0]

    assert admin.get("/guards/guard-1/timeline?from=1500&to=1000").status_code == 422

    viewer = setup_viewer(app, admin, [kitchen])
    assert viewer.get("/guards/guard-1/timeline?from=1000&to=2500").status_code == 200
    assert viewer.get("/guards/guard-2/timeline?from=1000&to=2500").status_code == 404
    assert TestClient(app).get("/guards/guard-1/timeline?from=1000&to=2500").status_code == 401


def test_old_default_gap_is_dropped_once_and_a_chosen_gap_is_kept(tmp_path):
    def gap_after_start():
        client = TestClient(create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False))
        client.post("/login", json={"password": ADMIN})
        return client.get("/admin/settings").json()["incident_gap_seconds"]

    def save_gap(marked):
        db = sqlite3.connect(tmp_path / "onlyguarder.sqlite3")
        db.execute("INSERT OR REPLACE INTO settings VALUES ('incident_gap_seconds', '60')")
        if not marked:
            db.execute("DELETE FROM settings WHERE key = 'incident_gap_migrated'")
        db.commit()
        db.close()

    gap_after_start()
    save_gap(marked=False)
    assert gap_after_start() == 2
    save_gap(marked=True)
    assert gap_after_start() == 60


def test_incidents_whose_footage_is_gone_can_be_left_out(admin):
    place(admin, "guard-1", make_room(admin, "Kitchen"))
    for start in (1000, 1060, 1120):
        upload_segment(admin, started_at=float(start), ended_at=float(start + 60))
    for start in (1010.0, 1070.0, 1130.0):
        post_event(admin, "guard-1", start, start + 5)
    first, second, _ = admin.get("/guards/guard-1/segments").json()
    for gone in (first, second):
        assert admin.delete(f"/admin/guards/guard-1/segments/{gone['id']}").status_code == 200
    assert [(i["started_at"], i["footage_missing"]) for i in admin.get("/incidents").json()] == [(1130.0, False), (1070.0, True), (1010.0, True)]
    assert [i["started_at"] for i in admin.get("/incidents?with_footage=true").json()] == [1130.0]
    # A limit counts only what is shown
    post_event(admin, "guard-1", 1100.0, 1101.0)
    assert [i["started_at"] for i in admin.get("/incidents?with_footage=true&limit=1&before=1150").json()] == [1130.0]
    day = admin.get("/guards/guard-1/timeline?from=900&to=1300").json()["incidents"]
    assert [i["footage_missing"] for i in day] == [True, True, True, False]
    assert admin.get("/stats?day_start=900").json()["incidents_today"] == 1


def test_motion_whose_footage_never_arrived_stays(admin):
    """The phone may have been destroyed right after it, so this is the motion that matters most."""
    place(admin, "guard-1", make_room(admin, "Kitchen"))
    upload_segment(admin, started_at=1000.0, ended_at=1060.0)
    post_event(admin, "guard-1", 1070.0, 1075.0)
    (shown,) = admin.get("/incidents?with_footage=true").json()
    assert (shown["footage_ready"], shown["footage_missing"], shown["segment"]) == (False, False, None)


def test_an_event_does_not_wait_for_deleted_footage(admin):
    place(admin, "guard-1", make_room(admin, "Kitchen"))
    upload_segment(admin, started_at=1000.0, ended_at=1060.0)
    post_event(admin, "guard-1", 1010.0, 1015.0)
    (only,) = admin.get("/guards/guard-1/segments").json()
    assert admin.delete(f"/admin/guards/guard-1/segments/{only['id']}").status_code == 200
    (shown,) = admin.get("/incidents").json()
    assert (shown["footage_ready"], shown["footage_missing"]) == (True, True)
    assert admin.get("/incidents?with_footage=true").json() == []
