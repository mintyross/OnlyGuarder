"""Requests that could hide something need a recent check, and all admins are told about them."""
import io
import re
import sqlite3
import threading
import time
from contextlib import closing
from email.header import decode_header, make_header
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app, ntfy_sender

ADMIN = "correct-horse-battery"
VIEWER_PAGE = Path(__file__).parents[2] / "viewer" / "index.html"


@pytest.fixture
def home(tmp_path):
    """An admin, the database, and the alerts that left the server."""
    pushed = []
    app = create_app(
        data_dir=tmp_path, guard_tokens={"guard-1": "token-1"}, admin_password=ADMIN, admins_need_second_factor=False,
        notify=lambda title, message: pushed.append((title, message)),
    )
    client = TestClient(app)
    assert client.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200
    client.database, client.pushed = tmp_path / "onlyguarder.sqlite3", pushed
    return client


def query(client, sql, params=()):
    with closing(sqlite3.connect(client.database)) as db, db:
        return db.execute(sql, params).fetchall()


def add_segment(client, tmp_path, name="a.mp4", protected=0):
    (tmp_path / name).write_bytes(b"x" * 10)
    query(
        client, "INSERT INTO segments (guard_id, started_at, ended_at, path, size_bytes, uploaded_at, protected) VALUES ('guard-1', ?, ?, ?, 10, 0, ?)",
        (1000.0 + protected, 1060.0 + protected, str(tmp_path / name), protected),
    )
    return query(client, "SELECT MAX(id) FROM segments")[0][0]


def titles(client):
    return [title for (title,) in query(client, "SELECT title FROM notifications ORDER BY id")]


def settings(client, **changes):
    known = client.get("/admin/settings").json()
    body = {key: known[key] for key in ("quota_bytes", "ntfy_url", "alert_min_score", "incident_gap_seconds", "telegram_chat_id")}
    return {**body, **changes}


def test_dangerous_requests_need_a_recent_check_and_are_reported(home, tmp_path):
    kitchen = home.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    home.put("/admin/guards/guard-1/setup", json={"label": "Gate", "room_id": kitchen})
    group = home.post("/admin/groups", json={"name": "Family"}).json()["id"]
    kept, other = add_segment(home, tmp_path, protected=1), add_segment(home, tmp_path, "b.mp4")
    requests = [
        ("DELETE", f"/admin/guards/guard-1/segments/{kept}", None, "Footage deleted: Gate"),
        ("POST", "/admin/cleanup", {"segment_ids": [other]}, "Footage deleted"),
        ("PUT", "/admin/guards/guard-1/control", {"recording": False}, "Recording stopped: Gate"),
        ("POST", "/admin/pairing-codes", {"guard_id": "guard-1", "replace": True}, "Camera code: Gate"),
        ("PUT", f"/admin/groups/{group}", {"name": "Family", "room_ids": [kitchen], "user_ids": []}, "Group changed: Family"),
        ("DELETE", f"/admin/groups/{group}", None, "Group deleted: Family"),
        ("PUT", "/admin/settings", settings(home, quota_bytes=10**9), "Settings changed"),
        ("DELETE", "/admin/guards/guard-1", None, "Camera removed: Gate"),
    ]
    assert titles(home) == []
    query(home, "UPDATE sessions SET verified_at = ?", (time.time() - 601,))
    for method, path, body, _ in requests:
        assert home.request(method, path, json=body).status_code == 428, path
    assert titles(home) == [] and len(query(home, "SELECT 1 FROM segments")) == 2
    home.post("/me/check", json={"password": ADMIN})
    for method, path, body, title in requests:
        assert home.request(method, path, json=body).status_code == 200, path
        assert titles(home)[-1] == title
    assert len(titles(home)) == len(requests)
    messages = [message for (message,) in query(home, "SELECT message FROM notifications")]
    assert all(message.endswith("Done by admin.") for message in messages)
    assert "Rooms they can see: Kitchen" in messages[4]


def test_ordinary_changes_need_no_check_and_leave_no_message(home):
    query(home, "UPDATE sessions SET verified_at = 1")
    control = "/admin/guards/guard-1/control"
    assert home.put(control, json={"recording": True, "resolution": "HD"}).status_code == 200
    query(home, "UPDATE devices SET desired_recording = 0")
    # It is paused already, so nothing is stopped
    assert home.put(control, json={"recording": False, "resolution": "SD"}).status_code == 200
    assert home.put(control, json={"recording": True}).status_code == 200
    assert titles(home) == []
    home.post("/me/check", json={"password": ADMIN})
    assert home.put("/admin/settings", json=settings(home)).status_code == 200
    group = home.post("/admin/groups", json={"name": "Family"}).json()["id"]
    assert home.put(f"/admin/groups/{group}", json={"name": "Friends", "room_ids": [], "user_ids": []}).status_code == 200
    assert titles(home) == []


def rooms_with_a_viewer(client):
    """A kitchen that one viewer sees, a garden whose group is empty, and an attic whose group has only an admin."""
    kitchen, garden, attic = (client.post("/admin/rooms", json={"name": name}).json()["id"] for name in ("Kitchen", "Garden", "Attic"))
    viewer = client.post("/admin/users", json={"username": "anna", "password": ADMIN}).json()["id"]
    [(admin,)] = query(client, "SELECT id FROM users WHERE username = 'admin'")
    for name, room, users in (("Family", kitchen, [viewer]), ("Nobody", garden, []), ("Admins", attic, [admin])):
        group = client.post("/admin/groups", json={"name": name}).json()["id"]
        client.put(f"/admin/groups/{group}", json={"name": name, "room_ids": [room], "user_ids": users})
    query(client, "DELETE FROM notifications")
    client.pushed.clear()
    return kitchen, garden, attic


def test_a_camera_is_shown_to_viewers_only_after_a_check_and_with_a_message(home):
    kitchen, garden, attic = rooms_with_a_viewer(home)
    setup = "/admin/guards/guard-1/setup"
    query(home, "UPDATE sessions SET verified_at = 1")
    # Nobody new sees the camera in these rooms
    for room in (garden, attic, None):
        assert home.put(setup, json={"label": "Gate", "room_id": room}).status_code == 200
    assert home.put(setup, json={"label": "Renamed", "room_id": kitchen, "general_view": True}).status_code == 428
    assert query(home, "SELECT label, room_id, general_view FROM devices") == [("Gate", None, 0)]
    assert titles(home) == []
    home.post("/me/check", json={"password": ADMIN})
    assert home.put(setup, json={"label": "Renamed", "room_id": kitchen}).status_code == 200
    # The message uses the name that the admins know
    text = "Gate is now in the room Kitchen. Accounts that can see it: anna. Done by admin."
    assert query(home, "SELECT kind, guard_id, title, message FROM notifications") == [("security", "", "Camera moved: Gate", text)]
    assert home.pushed == [("Camera moved: Gate", text)]
    query(home, "UPDATE sessions SET verified_at = 1")
    # It stays in the room, and then leaves it
    assert home.put(setup, json={"label": "Gate", "room_id": kitchen, "general_view": True}).status_code == 200
    assert home.put(setup, json={"label": "Gate", "room_id": None}).status_code == 200
    assert len(titles(home)) == 1


def test_an_unknown_camera_or_room_is_named_before_the_check(home):
    kitchen, _, _ = rooms_with_a_viewer(home)
    query(home, "UPDATE sessions SET verified_at = 1")
    assert home.put("/admin/guards/guard-9/setup", json={"room_id": kitchen}).status_code == 404
    assert home.put("/admin/guards/guard-1/setup", json={"room_id": 999}).status_code == 422


def test_a_phone_that_moves_itself_to_viewers_is_reported(home):
    kitchen, garden, _ = rooms_with_a_viewer(home)

    def move(**body):
        return home.put("/guards/guard-1/setup", json=body, headers={"X-Guard-Token": "token-1"}).status_code

    assert move(label="Sink", room_id=garden) == 200
    assert titles(home) == []
    assert move(label="Sink", room_id=kitchen) == 200
    assert move(label="Tap", room_id=kitchen) == move(label="Tap") == 200
    [(guard, title, message)] = query(home, "SELECT guard_id, title, message FROM notifications")
    assert (guard, title) == ("", "Camera moved: Sink")
    assert message.endswith("Accounts that can see it: anna. The room was chosen on the phone itself.")


def test_home_and_away_need_no_check_but_are_recorded(home):
    query(home, "UPDATE sessions SET verified_at = 1")
    for mode in ("away", "home", "home", "away"):
        assert home.put("/admin/alerts-mode", json={"mode": mode}).status_code == 200
    assert titles(home) == ["Alerts: Home", "Alerts: Away"]
    assert home.pushed == []


def test_changed_alerts_are_reported_through_the_old_way_and_also_in_home_mode(home):
    home.put("/admin/alerts-mode", json={"mode": "home"})
    assert home.put("/admin/settings", json=settings(home, quota_bytes=5 * 10**9)).status_code == 200
    # The storage limit has nothing to do with alerts, so Home mode keeps it quiet
    assert home.pushed == []
    secret = "https://ntfy.example.net/secret-topic"
    assert home.put("/admin/settings", json=settings(home, ntfy_url=secret, telegram_chat_id="123")).status_code == 200
    [(title, message)] = home.pushed
    assert title == "Settings changed"
    assert "the push alert address, the Telegram chat" in message and "secret-topic" not in message


def test_the_report_leaves_before_the_new_address_is_saved(tmp_path):
    saved = []

    def notify(title, message):
        with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db:
            saved.append(db.execute("SELECT value FROM settings WHERE key = 'ntfy_url'").fetchone())

    client = TestClient(create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False, notify=notify))
    client.post("/login", json={"username": "admin", "password": ADMIN})
    assert client.put("/admin/settings", json=settings(client, ntfy_url="https://new.example.net/x")).status_code == 200
    assert saved == [None]


def test_another_phone_takes_a_camera_over_only_on_purpose_and_keeps_its_place(home):
    kitchen = home.post("/admin/rooms", json={"name": "Kitchen"}).json()["id"]
    home.put("/admin/guards/guard-1/setup", json={"label": "Gate", "room_id": kitchen, "general_view": True})
    home.put("/admin/guards/guard-1/sensitivity", json={"motion_sensitivity": "high"})
    home.put("/admin/guards/guard-1/control", json={"recording": False, "resolution": "SD"})
    refused = home.post("/admin/pairing-codes", json={"guard_id": "guard-1"})
    assert refused.status_code == 409 and "exists already" in refused.json()["detail"]
    assert query(home, "SELECT * FROM pairing_codes") == []
    code = home.post("/admin/pairing-codes", json={"guard_id": "guard-1", "replace": True}).json()["code"]
    token = home.post("/pairing/complete", json={"guard_id": "guard-1", "code": code}).json()["device_token"]
    sql = "SELECT label, room_id, general_view, motion_sensitivity, desired_recording, desired_resolution FROM devices"
    # The new phone records, whatever the old one was told
    assert query(home, sql) == [("Gate", kitchen, 1, "high", 1, None)]
    assert home.get("/guards/guard-1/setup", headers={"X-Guard-Token": "token-1"}).status_code == 401
    assert home.get("/guards/guard-1/setup", headers={"X-Guard-Token": token}).status_code == 200
    assert home.post("/admin/pairing-codes", json={"guard_id": "guard-2"}).status_code == 200


def test_the_list_of_all_requests_is_not_public(home):
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert home.get(path).status_code == 404, path


def test_the_viewer_never_reads_a_name_as_html():
    """Names of devices, cameras and accounts come from other people. Only fixed drawings may be HTML."""
    page = VIEWER_PAGE.read_text(encoding="utf-8")
    values = re.findall(r"\.innerHTML\s*\+?=\s*([^;\n]+)", page)
    allowed = re.compile(r"'<svg [^']*'?|info\.icon|HEALTH_ICONS\[name\]")
    assert values and [value for value in values if not allowed.fullmatch(value)] == []
    for way in ("outerHTML", "insertAdjacentHTML", "document.write", "createContextualFragment", "setHTMLUnsafe", "srcdoc"):
        assert way not in page, way


def test_deleted_footage_leaves_no_picture_behind(home, tmp_path):
    guard = {"X-Guard-Token": "token-1"}
    picture = io.BytesIO()
    Image.new("RGB", (64, 48), "white").save(picture, "JPEG")
    segments = [add_segment(home, tmp_path), None]
    query(home, "UPDATE segments SET started_at = 2000, ended_at = 2060 WHERE id = ?", (segments[0],))
    segments[1] = add_segment(home, tmp_path, "b.mp4")
    events = []
    for start in (1010.0, 2010.0, 3010.0):
        event = {"started_at": start, "ended_at": start + 2, "score": 0.2}
        events.append(home.post("/guards/guard-1/events", json=event, headers=guard).json()["id"])
        sent = home.post(f"/guards/guard-1/events/{start:.3f}/picture", content=picture.getvalue(), headers=guard)
        assert sent.status_code == 200
    pictures = tmp_path / "event_pictures"
    (pictures / f"event_{events[0]}_stamped.jpg").write_bytes(b"made from the footage")

    def shown():
        return [home.get(f"/guards/guard-1/events/{event}/picture").status_code for event in events]

    assert shown() == [200, 200, 200]
    assert home.delete(f"/admin/guards/guard-1/segments/{segments[1]}").status_code == 200
    assert shown() == [404, 200, 200]
    assert home.post("/admin/cleanup", json={"segment_ids": [segments[0]]}).status_code == 200
    assert shown() == [404, 404, 200]
    assert [path.name for path in pictures.iterdir()] == ["guard-1_3010.000_stamped.jpg"]


def test_footage_of_a_removed_camera_keeps_its_captions(home, tmp_path):
    segment = add_segment(home, tmp_path)
    path = f"/guards/guard-1/segments/{segment}/subtitles.vtt"
    assert home.get(path).status_code == 200
    assert home.delete("/admin/guards/guard-1").status_code == 200
    captions = home.get(path)
    assert captions.status_code == 200 and "guard-1 ·" in captions.text


def test_a_viewer_sees_messages_that_many_others_followed(home):
    for name in ("Kitchen", "Garden"):
        home.post("/admin/rooms", json={"name": name})
    home.put("/admin/guards/guard-1/setup", json={"label": "", "room_id": 1})
    user = home.post("/admin/users", json={"username": "viewer", "password": ADMIN}).json()["id"]
    group = home.post("/admin/groups", json={"name": "Family"}).json()["id"]
    home.put(f"/admin/groups/{group}", json={"name": "Family", "room_ids": [1], "user_ids": [user]})
    sql = "INSERT INTO notifications (created_at, kind, guard_id, title, message) VALUES (1, 'motion', ?, ?, '')"
    query(home, sql, ("guard-1", "Kitchen moved"))
    for _ in range(5):
        query(home, sql, ("guard-2", "Garden moved"))
    viewer = TestClient(home.app)
    assert viewer.post("/login", json={"username": "viewer", "password": ADMIN}).status_code == 200
    seen = viewer.get("/notifications?limit=3").json()
    assert [item["title"] for item in seen["items"]] == ["Kitchen moved"] and seen["unread"] == 1
    assert len(home.get("/notifications?limit=3").json()["items"]) == 3


def test_ntfy_gets_titles_in_every_script():
    titles = []

    class Topic(BaseHTTPRequestHandler):
        def do_POST(self):
            titles.append(self.headers["Title"])
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Topic)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    names = ["Camera offline: Gate", "Camera offline: Кухня", "Camera offline: Küche", "two\nlines"]
    try:
        for name in names:
            ntfy_sender(f"http://127.0.0.1:{server.server_port}/topic")(name, "text")
    finally:
        server.shutdown()
        server.server_close()
    assert titles[0] == names[0]
    assert [str(make_header(decode_header(title))) for title in titles] == names
