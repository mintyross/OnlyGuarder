"""
Every request of the server is tried by everybody who should not get an answer: without a login, with a wrong token of a
camera, and as a viewer who may see another room. A new request is tried too, without a change here, unless it is open on
purpose. test_remote.py does the same for access from outside, and test_second_factor.py for admins without a second factor.

Then everybody sends nonsense. It must be refused and never end in an error of the server.
"""
import io
import json
import re
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.main import create_app

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"
TOKENS = {"guard-1": "token-1", "guard-2": "token-2"}

# These need no login. Those with a code or a proof of their own have tests that try wrong ones
OPEN = {
    ("GET", "/admin"), ("GET", "/admin/status"), ("POST", "/admin/setup"), ("POST", "/login"), ("POST", "/login/code"),
    ("POST", "/login/recover"), ("GET", "/login/fingerprint"), ("POST", "/login/fingerprint"), ("POST", "/logout"), ("POST", "/admin/login"), ("POST", "/admin/logout"), ("GET", "/remote/challenge"),
    ("POST", "/pairing/complete"), ("GET", "/app/proof"),
    # Only for the setup of the introducer, which runs on this computer and brings a secret
    ("POST", "/outside/begin"), ("POST", "/outside/progress"), ("POST", "/outside/finish"),
}
# A viewer may use these, and gets only what belongs to the own rooms
FOR_VIEWERS = {
    ("GET", "/layout"), ("GET", "/notifications"), ("POST", "/notifications/seen"), ("GET", "/stats"), ("GET", "/incidents"), ("POST", "/session/extend"),
}


def picture():
    held = io.BytesIO()
    Image.new("RGB", (64, 48), (40, 90, 60)).save(held, "JPEG")
    return held.getvalue()


PICTURE = picture()


def requests_of(app):
    found = [
        (method.upper(), path) for path, methods in app.openapi()["paths"].items() for method in methods
    ]
    assert len(found) > 100
    return found


def filled(path, guard="guard-1"):
    path = path.replace("{guard_id}", guard).replace("{started_at}", "1000.0")
    return re.sub(r"\{\w+\}", "1", path)


def log_in(app, name, password):
    client = TestClient(app)
    assert client.post("/login", json={"username": name, "password": password}).status_code == 200
    return client


@pytest.fixture(scope="module")
def home(tmp_path_factory):
    """Two rooms with a camera and footage each. The viewer may see only the second room."""
    app = create_app(
        data_dir=tmp_path_factory.mktemp("rights"), guard_tokens=TOKENS, admin_password=ADMIN, admins_need_second_factor=False,
        update_starter=lambda: None,
    )
    admin = log_in(app, "admin", ADMIN)
    rooms = []
    for guard, token in TOKENS.items():
        header = {"X-Guard-Token": token}
        assert admin.post("/admin/rooms", json={"name": f"Room of {guard}"}).status_code in (200, 201)
        rooms.append(admin.get("/admin/rooms").json()[-1]["id"])
        reply = admin.put(f"/admin/guards/{guard}/setup", json={"room_id": rooms[-1], "label": f"Camera of {guard}"})
        assert reply.status_code == 200, reply.text
        video = {"file": ("a.mp4", b"secret of " + guard.encode(), "video/mp4")}
        assert admin.post(f"/guards/{guard}/segments", data={"started_at": 1000, "ended_at": 1060}, files=video, headers=header).status_code == 200
        motion = {"started_at": 1010, "ended_at": 1020, "score": 0.9, "peak_score": 0.9}
        assert admin.post(f"/guards/{guard}/events", json=motion, headers=header).status_code == 200
        assert admin.post(f"/guards/{guard}/snapshot", content=PICTURE, headers=header).status_code == 200
    group = admin.post("/admin/groups", json={"name": "Second room"}).json()
    group_id = group["id"] if "id" in group else admin.get("/admin/groups").json()[0]["id"]
    assert admin.post("/admin/users", json={"username": "anna", "password": VIEWER}).status_code in (200, 201)
    anna = next(user["id"] for user in admin.get("/admin/users").json() if user["username"] == "anna")
    reply = admin.put(f"/admin/groups/{group_id}", json={"name": "Second room", "room_ids": [rooms[1]], "user_ids": [anna]})
    assert reply.status_code == 200, reply.text
    app.state.rooms = rooms
    return app


def test_nothing_answers_without_a_login(home):
    stranger = TestClient(home)
    wrong = []
    for method, path in requests_of(home):
        for headers in ({}, {"X-Guard-Token": "token-3"}, {"X-Guard-Token": "token-2"}, {"Cookie": "session=1; admin_session=1"}):
            reply = stranger.request(method, filled(path), json={}, headers=headers)
            # What the request holds is looked at first for some, which tells nothing about the home
            if (method, path) not in OPEN and reply.status_code not in (401, 403, 422):
                wrong.append((method, path, headers, reply.status_code))
    assert wrong == []


def test_the_open_requests_exist(home):
    assert OPEN - set(requests_of(home)) == set()


def test_a_viewer_gets_nothing_of_another_room(home):
    viewer = log_in(home, "anna", VIEWER)
    wrong, allowed = [], []
    for method, path in requests_of(home):
        if (method, path) in OPEN | FOR_VIEWERS or path.startswith("/me/"):
            continue
        query = {"from": 1000, "to": 1060, "id": "1", "after": 0, "free_bytes": 1}
        reply = viewer.request(method, filled(path), params=query, json={})
        if reply.status_code not in (401, 403, 404, 422) or b"secret of guard-1" in reply.content:
            wrong.append((method, path, reply.status_code))
        # The same request for the own room, so a wrong question does not look like a refusal
        if "{guard_id}" in path and method == "GET" and viewer.get(filled(path, "guard-2"), params=query).status_code == 200:
            allowed.append(path)
    assert wrong == []
    assert {"/guards/{guard_id}/segments", "/guards/{guard_id}/timeline", "/guards/{guard_id}/events", "/guards/{guard_id}/snapshot"} <= set(allowed)


def test_what_a_viewer_reads_names_no_other_room(home):
    viewer = log_in(home, "anna", VIEWER)
    for path in ("/layout", "/notifications", "/stats?day_start=900", "/incidents", "/incidents?guard_id=guard-1", f"/incidents?room_id={home.state.rooms[0]}"):
        reply = viewer.get(path)
        assert "guard-1" not in reply.text and "Room of guard-1" not in reply.text, path
    assert "guard-2" in viewer.get("/layout").text


def test_ids_of_another_camera_do_not_open_its_footage(home):
    """The footage of the first room is asked for under the name of the camera that the viewer may see."""
    viewer, admin = log_in(home, "anna", VIEWER), log_in(home, "admin", ADMIN)
    for path, kind in (("segments", "video"), ("segments", "subtitles.vtt"), ("events", "picture"), ("events", "video"), ("events", "subtitles.vtt")):
        entry = admin.get(f"/guards/guard-1/{path}").json()[0]["id"]
        for client in (viewer, admin):
            reply = client.get(f"/guards/guard-2/{path}/{entry}/{kind}")
            assert reply.status_code == 404, (path, kind, reply.status_code)


# Nonsense

HUGE = 10**400
NONSENSE = [
    None, True, -1, 0, 1.5, 10**20, HUGE, "", "x", "\x00", "\U0001f600" * 50, "\ud83d", "../../etc/passwd", "' OR 1=1 --", "<script>alert(1)</script>",
    [], [None], [[[]]], {}, {"a": {"b": []}}, "9" * 5000,
]
NUMBERS = ["nan", "inf", "-inf", "1e308", "-1e308", "9" * 30, "-1", "0", "", "x", "%00"]


def kinds(schema, whole):
    """A body that fits, as far as the description of the server tells it, so that nonsense reaches one field at a time."""
    if "$ref" in schema:
        return kinds(whole["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]], whole)
    for several in ("anyOf", "allOf", "oneOf"):
        if several in schema:
            return kinds(schema[several][0], whole)
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    kind = schema.get("type")
    if kind == "object":
        return {name: kinds(each, whole) for name, each in schema.get("properties", {}).items()}
    if kind == "array":
        return []
    if kind == "string":
        return "a" * max(8, schema.get("minLength", 0))
    if kind == "boolean":
        return True
    return max(1, schema.get("minimum", schema.get("exclusiveMinimum", 0) + 1))


def as_json(body):
    """Also what a careful client would refuse to send, such as half a letter."""
    return {"content": json.dumps(body).encode(), "headers": {"Content-Type": "application/json"}}


# These end the login of the test or start something outside of the server
LEFT_ALONE = {("POST", "/logout"), ("POST", "/admin/logout"), ("DELETE", "/me/devices/{device_id}")}


@pytest.fixture
def careful(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens=TOKENS, admin_password=ADMIN, admins_need_second_factor=False, update_starter=lambda: None)
    return app, log_in(app, "admin", ADMIN)


@pytest.mark.parametrize("part", range(4))
def test_nonsense_is_refused_and_breaks_nothing(careful, part):
    app, _ = careful
    # An error of the server gives an answer here, as it does in a real home, so that all of them are found at once
    admin = TestClient(app, raise_server_exceptions=False)
    assert admin.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200
    whole, broken = app.openapi(), set()

    def send(method, path, what, **options):
        reply = admin.request(method, path, headers={"X-Guard-Token": "token-1", **options.pop("headers", {})}, **options)
        if reply.status_code >= 500 and reply.status_code != 503:
            broken.add((method, path, reply.status_code, str(what)[:80]))

    for number, (method, path) in enumerate(sorted(requests_of(app))):
        if number % 4 != part or (method, path) in LEFT_ALONE:
            continue
        about = whole["paths"][path][method.lower()]
        content = about.get("requestBody", {}).get("content", {})
        if "application/json" in content:
            for body in NONSENSE:
                if body != HUGE:
                    send(method, filled(path), body, **as_json(body))
            send(method, filled(path), "broken", content=b'{"a": ', headers={"Content-Type": "application/json"})
            send(method, filled(path), "deep", content=b"[" * 100_000, headers={"Content-Type": "application/json"})
            good = kinds(content["application/json"]["schema"], whole)
            for field in good if isinstance(good, dict) else ():
                for value in NONSENSE:
                    if value != HUGE:
                        send(method, filled(path), {field: value}, **as_json({**good, field: value}))
                for value in ("NaN", "Infinity", "-Infinity", "1e999", str(HUGE)):
                    text = "{" + ", ".join([f'"{field}": {value}'] + [f'"{name}": null' for name in good if name != field]) + "}"
                    send(method, filled(path), text, content=text.encode(), headers={"Content-Type": "application/json"})
        names = [each["name"] for each in about.get("parameters", []) if each["in"] == "query"]
        for name in names:
            for value in NUMBERS:
                send(method, filled(path), {name: value}, params={**{other: "1" for other in names}, name: value})
        if "{" in path:
            for value in ("0", "-1", "9" * 30, "x", "..%2f..%2fetc%2fpasswd", "%00", "nan", "inf", "%F0%9F%98%80"):
                send(method, re.sub(r"\{\w+\}", value, path), value, params={name: "1" for name in names}, json={})
        if method == "POST" and path.endswith(("picture", "snapshot")):
            for body in (b"", b"\xff\xd8", b"x" * 100_000):
                send(method, filled(path), body[:10], content=body)
    assert not broken, "\n" + "\n".join(map(str, sorted(broken)))


def test_wrong_times_of_a_recording_are_refused(careful):
    _, admin = careful
    for start, end in (("nan", "nan"), ("0", "inf"), ("-inf", "1"), ("1e300", "1e301"), ("20", "10"), ("x", "y"), ("", "")):
        reply = admin.post("/guards/guard-1/segments", data={"started_at": start, "ended_at": end}, files={"file": ("a.mp4", b"x")}, headers={"X-Guard-Token": "token-1"})
        assert reply.status_code == 422, (start, end, reply.status_code)
    assert admin.get("/guards/guard-1/segments").json() == []


def test_a_storage_limit_that_deletes_almost_everything_is_refused(careful, monkeypatch):
    from conftest import REAL_MIN_QUOTA_BYTES

    app, admin = careful
    monkeypatch.setattr(main, "MIN_QUOTA_BYTES", REAL_MIN_QUOTA_BYTES)
    video = {"file": ("a.mp4", b"x" * 100, "video/mp4")}
    assert admin.post("/guards/guard-1/segments", data={"started_at": 1000, "ended_at": 1060}, files=video, headers={"X-Guard-Token": "token-1"}).status_code == 200
    settings = admin.get("/admin/settings").json()
    for limit in (0, 1, 999_999_999):
        reply = admin.put("/admin/settings", json={**settings, "quota_bytes": limit})
        assert reply.status_code == 422 and "at least 1 GB" in reply.json()["detail"]
    assert admin.put("/admin/settings", json={**settings, "quota_bytes": 10**9}).json()["quota_bytes"] == 10**9
    assert len(admin.get("/guards/guard-1/segments").json()) == 1


def test_a_limit_of_nothing_from_an_older_version_deletes_nothing(careful, tmp_path):
    _, admin = careful
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('storage_quota_bytes', '0')")
    video = {"file": ("a.mp4", b"x" * 100, "video/mp4")}
    for start in (1000, 1060):
        assert admin.post("/guards/guard-1/segments", data={"started_at": start, "ended_at": start + 60}, files=video, headers={"X-Guard-Token": "token-1"}).status_code == 200
    assert len(admin.get("/guards/guard-1/segments").json()) == 2 and admin.get("/admin/settings").json()["quota_bytes"] is None


def test_every_answer_carries_the_rules_for_the_browser(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path, admin_password=ADMIN))
    for path, status in (("/", 200), ("/layout", 401), ("/nothing-here", 404)):
        reply = client.get(path)
        assert reply.status_code == status
        rules = reply.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in rules and reply.headers["x-content-type-options"] == "nosniff"
        # Both scripts of the page are named, and no other one may run
        scripts = next(rule for rule in rules.split("; ") if rule.startswith("script-src "))
        assert scripts.count("'sha256-") == client.get("/").text.count("<script>") == 2 and "unsafe" not in scripts


def test_a_picture_that_is_not_a_jpeg_never_reaches_its_reader(monkeypatch):
    held = io.BytesIO()
    Image.new("I", (8, 8)).save(held, "TIFF")
    with pytest.raises(main.HTTPException):
        main.validate_jpeg_upload(held.getvalue(), 10**6, 1000, "picture")
    asked = []
    original = main.Image.open
    monkeypatch.setattr(main.Image, "open", lambda file, formats=None: asked.append(formats) or original(file, formats=formats))
    main.validate_jpeg_upload(PICTURE, 10**6, 1000, "picture")
    assert asked == [("JPEG",)]
