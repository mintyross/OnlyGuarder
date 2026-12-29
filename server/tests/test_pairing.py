"""Pairing of phones and computers. The introducer is played by a list of the messages it was sent."""
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import pairing_helpers
from app import pairing
from app.main import create_app, hash_recovery_code, totp_code
from pairing_helpers import NewDevice, current_code, log_in_with_code

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"
HOST = "introducer-0123456789abcdef0123.example.workers.dev"
# The tests of the Viewer app and of the page for computers check the same example
EXAMPLE = json.loads((Path(__file__).parent / "pairing_example.json").read_text())
pytestmark = pytest.mark.needs_package("cryptography", "websockets")


class Introducer:
    """Takes the place of the open connection."""

    def __init__(self, app, version=2):
        self.sent = []
        self.broken = False
        self.outside = app.state.outside_connection
        self.outside.version = version
        self.outside.build = app.state.introducer_setup.build
        self.outside.connection = self

    def send(self, text):
        if self.broken:
            raise OSError
        self.sent.append(json.loads(text))

    def says(self, **message):
        self.outside.read(json.dumps(message))

    def take(self):
        sent, self.sent = self.sent, []
        return sent

    def last_list(self):
        return [message["devices"] for message in self.sent if message["type"] == "devices"][-1]


@pytest.fixture
def app(tmp_path):
    app = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)
    # Without a thread, so nothing looks for the address, which does not exist
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        db.execute("INSERT INTO settings (key, value) VALUES ('outside_host', ?)", (HOST,))
    app.state.database = tmp_path / "onlyguarder.sqlite3"
    return app


@pytest.fixture
def introducer(app):
    return Introducer(app)


@pytest.fixture
def clock(monkeypatch):
    real, moved = time.time, {"by": 0.0}
    monkeypatch.setattr(time, "time", lambda: real() + moved["by"])
    return lambda seconds: moved.update(by=moved["by"] + seconds)


def query(app, sql, params=()):
    return pairing_helpers.query(app.state.database, sql, params)


def log_in(app, username="admin", password=ADMIN):
    return log_in_with_code(app, app.state.database, username, password)


def with_viewer(app):
    admin = log_in(app)
    viewer = {"username": "viewer", "password": VIEWER, "is_admin": False}
    return admin, admin.post("/admin/users", json=viewer).json()["id"]


def notifications(app):
    return query(app, "SELECT kind, title, message, muted FROM notifications ORDER BY id")


def begin(client, user_id=None):
    reply = client.post("/admin/pairings", json={"user_id": user_id})
    assert reply.status_code == 200, reply.text
    return reply.json()


def ask(introducer, link, **options):
    device = NewDevice(link, **options)
    introducer.says(type="pairing_joined")
    introducer.says(type="pairing", data=device.request())
    return device


def pair(client, introducer, user_id=None, **options):
    code = begin(client, user_id)
    device = ask(introducer, code["link"], **options)
    added = client.post(f"/admin/pairings/{code['id']}/add")
    assert added.status_code == 200, added.text
    return device, added.json()["id"]


def state(client, code):
    return client.get(f"/admin/pairings/{code['id']}").json()["state"]


# The rules that all three languages share


def test_the_shared_example():
    secret, host = EXAMPLE["secret"], EXAMPLE["introducer"]
    shared = pairing.derive(secret, host)
    assert shared.number == EXAMPLE["number"]
    assert pairing.to_text(shared.to_server) == EXAMPLE["to_server"]
    assert pairing.to_text(shared.to_device) == EXAMPLE["to_device"]
    assert EXAMPLE["link"] == f"https://{host}/#{secret}{pairing.fingerprint(EXAMPLE['server_key'])}"
    assert pairing.read_request(shared, EXAMPLE["request"]["sealed"]) == (EXAMPLE["device_key"], "phone", "Test phone")
    for name in ("request", "waiting", "result"):
        key = shared.to_server if name == "request" else shared.to_device
        message = pairing.unseal(key, name, EXAMPLE[name]["sealed"])
        assert message["body"] == EXAMPLE[name]["body"]
        signer = EXAMPLE["device_key"] if name == "request" else EXAMPLE["server_key"]
        text = pairing.signed_text(name, shared.number, EXAMPLE["device_key"], message["body"])
        pairing.check_signature(signer, message["signature"], text)
    connect = EXAMPLE["connect"]
    text = f"onlyguarder-introducer-v1\ndevice\n{host}\n{connect['id']}\n{connect['time']}"
    pairing.check_signature(EXAMPLE["device_key"], connect["signature"], text.encode())


def test_a_changed_message_is_refused():
    shared = pairing.derive(EXAMPLE["secret"], EXAMPLE["introducer"])
    good = EXAMPLE["request"]["sealed"]
    changed = pairing.from_text(good)
    wrong = [
        "", "x", "not base64!", good[:-4], EXAMPLE["waiting"]["sealed"], pairing.to_text(changed[:-1] + bytes([changed[-1] ^ 1])),
        pairing.to_text(bytes([changed[0] ^ 1]) + changed[1:]),
    ]
    for sealed in wrong:
        with pytest.raises(ValueError):
            pairing.read_request(shared, sealed)
    others = [pairing.derive(EXAMPLE["secret"], "other.example.workers.dev"), pairing.derive("A" * 22, EXAMPLE["introducer"])]
    for other in others:
        assert other.number != shared.number
        with pytest.raises(ValueError):
            pairing.read_request(other, good)
    # The right secret, but read as another message
    with pytest.raises(ValueError):
        pairing.unseal(shared.to_server, "waiting", good)


def test_a_request_must_be_signed_by_its_own_key():
    device, other = NewDevice(EXAMPLE["link"]), NewDevice(EXAMPLE["link"])
    assert pairing.read_request(device.shared, device.request()).key == device.key
    wrong = [
        device.request(key=other.key), device.request(key="A" * 87), device.request(key=device.key + "="), device.request(key=None),
        device.request(kind="camera"), device.request(kind=None),
    ]
    for sealed in wrong:
        with pytest.raises(ValueError):
            pairing.read_request(device.shared, sealed)


def test_names_from_devices_are_cleaned():
    names = {"  My\n\tphone\x00 ": "My phone", "x" * 100: "x" * 60, "\u202egnp.exe": "gnp.exe", "": "", None: "", 5: ""}
    for name, cleaned in names.items():
        assert pairing.clean_name(name) == cleaned
    device = NewDevice(EXAMPLE["link"], kind="computer", name="\n")
    assert pairing.read_request(device.shared, device.request()).name == "Computer"


# Pairing


def test_a_phone_is_paired(app, introducer):
    client = log_in(app)
    code = begin(client)
    device = NewDevice(code["link"])
    server_key = query(app, "SELECT 1 FROM settings WHERE key = 'server_private_key'") and client.get(
        "/app/proof", params={"challenge": "A" * 43}
    ).json()["key"]
    assert device.fingerprint == pairing.to_text(hashlib.sha256(pairing.from_text(server_key)).digest()[:16])
    assert introducer.take() == [{"type": "open_pairing", "number": device.shared.number, "seconds": 600}]
    # The introducer never learns the secret
    assert state(client, code) == "waiting"

    introducer.says(type="pairing_joined")
    assert state(client, code) == "joined"
    introducer.says(type="pairing", data=device.request())
    shown = client.get(f"/admin/pairings/{code['id']}").json()
    assert (shown["state"], shown["device"]) == ("asked", {"kind": "phone", "name": "Test phone"})
    [answer] = introducer.take()
    assert device.read("waiting", answer["data"], server_key) == {"key": server_key}
    # Nothing is stored before somebody presses Add
    assert client.get("/me/paired-devices").json() == []

    added = client.post(f"/admin/pairings/{code['id']}/add").json()
    # The list comes first, so the introducer knows the device when it connects with its number
    listed, result, closed = introducer.take()
    told = device.read("result", result["data"], server_key)
    assert told["home"] == ["http://192.168.1.50:8000"]
    # The app then turns on its alerts by itself
    assert told["alerts"] is True
    assert listed == {"type": "devices", "devices": [{"id": told["id"], "key": device.key}]}
    assert closed == {"type": "close_pairing"}
    [row] = client.get("/me/paired-devices").json()
    assert (row["id"], row["kind"], row["name"], row["last_seen_at"]) == (added["id"], "phone", "Test phone", None)
    assert state(client, code) == "added"
    assert client.post(f"/admin/pairings/{code['id']}/add").status_code == 409
    # The app itself never learned the random number of the device from this list
    assert told["id"] not in client.get("/me/paired-devices").text


def test_what_pairing_needs(app, introducer, clock):
    assert TestClient(app).post("/admin/pairings").status_code == 401
    without = TestClient(app, base_url="http://192.168.1.50:8000", client=("192.168.1.20", 50000))
    assert without.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200
    assert "second factor" in without.post("/admin/pairings").json()["detail"]
    client = log_in(app)
    begin(client)

    introducer.outside.version = 1
    assert "Run the setup" in client.post("/admin/pairings").json()["detail"]
    introducer.outside.version = 2
    introducer.broken = True
    assert client.post("/admin/pairings").status_code == 409
    introducer.outside.connection = None
    assert "no outside connection" in client.post("/admin/pairings").json()["detail"]
    introducer.outside.connection, introducer.broken = introducer, False
    begin(client)

    day = time.strftime("%Y-%m-%d", time.gmtime())
    query(app, "INSERT INTO cloud_usage (day, kind, amount) VALUES (?, 'rows_written', 90000)", (day,))
    assert "allowance" in client.post("/admin/pairings").json()["detail"]
    query(app, "UPDATE cloud_usage SET amount = 89999")
    begin(client)

    query(app, "DELETE FROM settings WHERE key = 'outside_host'")
    assert "not set up" in client.post("/admin/pairings").json()["detail"]
    clock(10 * 60 + 1)
    assert client.post("/admin/pairings").status_code == 428


def test_a_code_ends_after_ten_minutes_or_with_a_new_one(app, introducer, clock):
    client = log_in(app)
    old, new = begin(client), begin(client)
    assert client.get(f"/admin/pairings/{old['id']}").status_code == 404
    ask(introducer, old["link"])
    assert state(client, new) == "failed"

    code = begin(client)
    ask(introducer, code["link"])
    clock(599)
    assert state(client, code) == "asked"
    clock(1)
    assert state(client, code) == "ended"
    assert client.post(f"/admin/pairings/{code['id']}/add").status_code == 409
    assert query(app, "SELECT * FROM paired_devices") == []


def test_only_the_first_device_can_use_a_code(app, introducer):
    client = log_in(app)
    code = begin(client)
    ask(introducer, code["link"])
    # The introducer refuses a second one. If it did not, the server would end the pairing
    ask(introducer, code["link"], name="Second")
    assert state(client, code) == "failed"
    assert client.post(f"/admin/pairings/{code['id']}/add").status_code == 409


def test_a_device_cannot_change_its_request(app, introducer):
    """Otherwise another device could be added than the one that is shown."""
    client = log_in(app)
    code = begin(client)
    ask(introducer, code["link"])
    introducer.says(type="pairing", data=NewDevice(code["link"], name="Second").request())
    assert state(client, code) == "failed"
    assert client.get("/me/paired-devices").json() == []


def test_nonsense_a_leaving_device_and_a_new_connection_end_the_pairing(app, introducer):
    client = log_in(app)
    for data in ("nonsense", None, 5, NewDevice(EXAMPLE["link"]).request()):
        code = begin(client)
        introducer.says(type="pairing_joined")
        introducer.says(type="pairing", data=data)
        assert state(client, code) == "failed"
        assert introducer.take()[-1] == {"type": "close_pairing"}

    code = begin(client)
    ask(introducer, code["link"])
    introducer.says(type="pairing_left")
    assert state(client, code) == "left"
    assert client.post(f"/admin/pairings/{code['id']}/add").status_code == 409

    code = begin(client)
    ask(introducer, code["link"])
    introducer.outside.on_connected()
    assert state(client, code) == "ended"
    # Messages without an open pairing have no effect
    introducer.says(type="pairing", data="x")
    introducer.says(type="pairing_joined")
    assert client.get("/me/paired-devices").json() == []


def test_only_phones_of_admins_are_told_to_turn_on_alerts(app, introducer):
    client = log_in(app)
    guest = client.post("/admin/users", json={"username": "guest", "password": VIEWER}).json()["id"]
    log_in(app, "guest", VIEWER)
    for body, kind in (({"user_id": guest}, "phone"), ({}, "computer")):
        code = client.post("/admin/pairings", json=body).json()
        device = ask(introducer, code["link"], kind=kind)
        introducer.take()
        client.post(f"/admin/pairings/{code['id']}/add")
        _, result, _ = introducer.take()
        message = pairing.unseal(device.shared.to_device, "result", result["data"])
        assert json.loads(message["body"])["alerts"] is False


def test_a_device_can_be_refused(app, introducer):
    client = log_in(app)
    code = begin(client)
    device = ask(introducer, code["link"])
    introducer.take()
    assert client.delete(f"/admin/pairings/{code['id']}").status_code == 200
    result, closed = introducer.take()
    message = pairing.unseal(device.shared.to_device, "result", result["data"])
    assert json.loads(message["body"]) == {"refused": True}
    assert closed == {"type": "close_pairing"}
    assert state(client, code) == "refused"
    assert client.get("/me/paired-devices").json() == []
    # A closed window ends an unused code
    code = begin(client)
    client.delete(f"/admin/pairings/{code['id']}")
    assert state(client, code) == "ended"


def test_only_the_session_that_made_the_code_can_use_it(app, introducer):
    admin, viewer_id = with_viewer(app)
    assert admin.post("/admin/users", json={"username": "second", "password": VIEWER, "is_admin": True}).status_code == 200
    code = begin(admin)
    ask(introducer, code["link"])
    for other in (log_in(app), log_in(app, "second", VIEWER)):
        assert other.get(f"/admin/pairings/{code['id']}").status_code == 404
        assert other.post(f"/admin/pairings/{code['id']}/add").status_code == 409
        other.delete(f"/admin/pairings/{code['id']}")
    assert state(admin, code) == "asked"
    assert admin.post(f"/admin/pairings/{code['id']}/add").status_code == 200


def test_a_device_is_not_added_when_it_cannot_be_told(app, introducer):
    client = log_in(app)
    code = begin(client)
    ask(introducer, code["link"])
    introducer.broken = True
    reply = client.post(f"/admin/pairings/{code['id']}/add")
    assert reply.status_code == 409 and "not added" in reply.json()["detail"]
    assert client.get("/me/paired-devices").json() == []


def test_the_same_key_is_not_paired_twice(app, introducer):
    client = log_in(app)
    code = begin(client)
    device = ask(introducer, code["link"])
    client.post(f"/admin/pairings/{code['id']}/add")
    code = begin(client)
    again = NewDevice(code["link"])
    again.private_key, again.key = device.private_key, device.key
    introducer.says(type="pairing_joined")
    introducer.says(type="pairing", data=again.request())
    assert "already paired" in client.post(f"/admin/pairings/{code['id']}/add").json()["detail"]
    assert len(client.get("/me/paired-devices").json()) == 1


# The list and removal


def test_a_removed_device_disappears_from_the_introducer(app, introducer, clock):
    client = log_in(app)
    first, first_id = pair(client, introducer)
    second, second_id = pair(client, introducer, kind="computer", name="Laptop")
    assert [device["key"] for device in introducer.last_list()] == [first.key, second.key]
    assert client.put(f"/me/paired-devices/{second_id}", json={"name": "  Desk \n"}).json()["name"] == "Desk"
    assert client.put(f"/me/paired-devices/{second_id}", json={"name": " "}).status_code == 422
    assert {device["name"] for device in client.get("/me/paired-devices").json()} == {"Test phone", "Desk"}

    clock(10 * 60 + 1)
    assert client.delete(f"/me/paired-devices/{first_id}").status_code == 428
    client.post("/me/check", json={"password": ADMIN, "code": current_code(app.state.database, "admin")})
    # Without a connection the device is removed here, and the next connection brings the shorter list
    introducer.outside.connection = None
    introducer.take()
    assert client.delete(f"/me/paired-devices/{first_id}").status_code == 200
    assert introducer.sent == []
    introducer.outside.connection = introducer
    introducer.outside.on_connected()
    assert [device["key"] for device in introducer.last_list()] == [second.key]
    assert client.delete(f"/me/paired-devices/{first_id}").status_code == 404


def test_nobody_reaches_the_devices_of_others_except_admins(app, introducer):
    admin, viewer_id = with_viewer(app)
    viewer = log_in(app, "viewer", VIEWER)
    _, admins = pair(admin, introducer)
    _, viewers = pair(admin, introducer, viewer_id)
    assert [device["id"] for device in viewer.get("/me/paired-devices").json()] == [viewers]
    assert viewer.put(f"/me/paired-devices/{admins}", json={"name": "x"}).status_code == 404
    assert viewer.delete(f"/me/paired-devices/{admins}").status_code == 404
    assert admin.delete(f"/me/paired-devices/{viewers}").status_code == 404
    path = f"/admin/users/{viewer_id}/paired-devices"
    assert viewer.get(path).status_code == viewer.delete(f"{path}/{viewers}").status_code == 403
    assert TestClient(app).get(path).status_code == TestClient(app).get("/me/paired-devices").status_code == 401
    assert [device["id"] for device in admin.get(path).json()] == [viewers]
    assert admin.delete(f"{path}/{admins}").status_code == 404
    assert admin.delete(f"{path}/{viewers}").status_code == 200
    assert len(introducer.last_list()) == 1


def test_what_happens_to_devices_when_the_account_changes(app, introducer):
    admin, viewer_id = with_viewer(app)
    viewer = log_in(app, "viewer", VIEWER)
    pair(admin, introducer)
    kept, _ = pair(admin, introducer, viewer_id)
    # A new password leaves them alone, also when an admin sets it
    assert viewer.put("/me/password", json={"password": "another-password-2"}).status_code == 200
    assert admin.put(f"/admin/users/{viewer_id}", json={"password": VIEWER}).status_code == 200
    assert len(admin.get(f"/admin/users/{viewer_id}/paired-devices").json()) == 1
    # The recovery command removes all of its own account
    code = "ABCD-EFGH-JKMN-PQRS"
    query(app, "INSERT INTO admin_recovery SELECT ?, id, ? FROM users WHERE username = 'admin'", (hash_recovery_code(code), time.time() + 60))
    fresh = TestClient(app)
    reply = fresh.post("/login/recover", json={"username": "admin", "code": code, "password": "a-new-password-3"})
    assert reply.status_code == 200
    assert [device["key"] for device in introducer.last_list()] == [kept.key]
    admin = log_in(app, password="a-new-password-3")
    assert admin.delete(f"/admin/users/{viewer_id}").status_code == 200
    assert introducer.last_list() == []
    assert query(app, "SELECT * FROM paired_devices") == []


def test_the_last_contact_is_kept(app, introducer):
    client = log_in(app)
    pair(client, introducer)
    [(device_id,)] = query(app, "SELECT device_id FROM paired_devices")
    shown = lambda: client.get("/me/paired-devices").json()[0]["last_seen_at"]
    introducer.says(type="device_seen", id=device_id, at=1_790_000_000_000)
    assert shown() == 1_790_000_000
    introducer.says(type="devices", count=1, seen={device_id: 1_780_000_000_000, "unknown": 1_795_000_000_000})
    assert shown() == 1_790_000_000
    for wrong in ("x", None, -1, True, 10**20, [1]):
        introducer.says(type="device_seen", id=device_id, at=wrong)
        introducer.says(type="devices", seen={device_id: wrong})
        introducer.says(type="devices", seen=wrong)
        introducer.says(type="device_seen", id=wrong, at=1_795_000_000_000)
    assert shown() == 1_790_000_000
    introducer.says(type="devices", error="not understood")


def test_an_error_in_pairing_does_not_end_the_connection(app, introducer, monkeypatch):
    client = log_in(app)
    begin(client)
    introducer.says(type="pairing_joined")
    monkeypatch.setattr(pairing, "read_request", lambda *_: 1 / 0)
    introducer.says(type="pairing", data="x")
    assert client.get("/me/paired-devices").status_code == 200


def test_there_is_a_limit_for_all_devices(app, introducer, monkeypatch):
    client = log_in(app)
    pair(client, introducer)
    monkeypatch.setattr(pairing, "MAX_DEVICES", 1)
    assert "too many" in client.post("/admin/pairings").json()["detail"]


# Who can pair, and where


def test_only_admins_pair_and_they_choose_the_account(app, introducer):
    admin, viewer_id = with_viewer(app)
    assert "no second factor" in admin.post("/admin/pairings", json={"user_id": viewer_id}).json()["detail"]
    viewer = log_in(app, "viewer", VIEWER)
    code = begin(admin, viewer_id)
    path = f"/admin/pairings/{code['id']}"
    replies = [viewer.post("/admin/pairings"), viewer.get(path), viewer.post(f"{path}/add"), viewer.delete(path)]
    assert [reply.status_code for reply in replies] == [403] * 4
    # The refused viewer did not end the admin's code
    ask(introducer, code["link"], name="Phone of the viewer")
    assert admin.post(f"{path}/add").status_code == 200
    assert [device["name"] for device in viewer.get("/me/paired-devices").json()] == ["Phone of the viewer"]
    assert admin.get("/me/paired-devices").json() == []
    assert admin.post("/admin/pairings", json={"user_id": 999}).status_code == 404


def test_every_new_device_is_reported_also_in_home_mode(app, introducer):
    admin, viewer_id = with_viewer(app)
    log_in(app, "viewer", VIEWER)
    admin.put("/admin/alerts-mode", json={"mode": "home"})
    pair(admin, introducer, viewer_id, name="Tablet")
    message = '"Tablet" was paired with the account viewer. Done by admin.'
    assert notifications(app)[-1] == ("security", "New paired device", message, 0)


def test_a_device_is_paired_only_from_the_home_network(app, introducer):
    client = log_in(app)
    begin(client)

    def answer(address="http://192.168.1.50:8000", comes_from="192.168.1.20"):
        same_login = TestClient(app, base_url=address, client=(comes_from, 50000), cookies=dict(client.cookies))
        return same_login.post("/admin/pairings").json()["detail"]

    for comes_from in ("100.101.102.103", "8.8.8.8", "fd7a:115c:a1e0::5", "unknown"):
        assert "at home" in answer(comes_from=comes_from), comes_from
    # The new phone would keep these as the address of the home, and could not open them
    for address in ("http://127.0.0.1:8000", "http://localhost:8000", "http://100.101.102.103:8000", "http://home.example.ts.net:8000"):
        assert "address that other devices" in answer(address=address), address


def test_home_addresses_are_recognised():
    for address in ("192.168.1.20", "10.0.0.5", "172.16.3.4", "127.0.0.1", "::ffff:192.168.1.20", "fe80::1%eth0", "fd12::1"):
        assert pairing.is_at_home(address), address
    for address in ("100.64.0.1", "::ffff:100.64.0.1", "fd7a:115c:a1e0::1", "8.8.8.8", "2001:4860::1", "", "home"):
        assert not pairing.is_at_home(address), address
    for host in ("192.168.1.50", "homeserver", "homeserver.local"):
        assert pairing.works_for_others(host), host
    for host in ("", "localhost", "127.0.0.1", "::1", "100.64.0.1", "home.example.ts.net"):
        assert not pairing.works_for_others(host), host


# What else belongs to a device


def test_without_a_second_factor_no_device_stays_paired(app, introducer):
    admin, viewer_id = with_viewer(app)
    viewer = log_in(app, "viewer", VIEWER)
    own, _ = pair(admin, introducer)
    path = f"/admin/users/{viewer_id}/paired-devices"

    pair(admin, introducer, viewer_id)
    # A replaced second factor is still one
    proof = {"password": VIEWER, "code": current_code(app.state.database, "viewer")}
    secret = viewer.post("/me/second-factor/setup", json=proof).json()["secret"]
    assert viewer.post("/me/second-factor/confirm", json={"code": totp_code(secret, int(time.time() // 30))}).status_code == 200
    assert len(admin.get(path).json()) == 1
    proof = {"password": VIEWER, "code": current_code(app.state.database, "viewer")}
    assert viewer.post("/me/second-factor/off", json=proof).status_code == 200
    assert admin.get(path).json() == []
    assert [device["key"] for device in introducer.last_list()] == [own.key]

    log_in(app, "viewer", VIEWER)
    pair(admin, introducer, viewer_id)
    assert admin.delete(f"/admin/users/{viewer_id}/second-factor").status_code == 200
    assert admin.get(path).json() == []
    assert [device["key"] for device in introducer.last_list()] == [own.key]


def test_a_second_factor_switched_off_during_the_pairing_ends_it(app, introducer):
    admin, viewer_id = with_viewer(app)
    log_in(app, "viewer", VIEWER)
    code = begin(admin, viewer_id)
    ask(introducer, code["link"])
    assert admin.delete(f"/admin/users/{viewer_id}/second-factor").status_code == 200
    reply = admin.post(f"/admin/pairings/{code['id']}/add")
    assert reply.status_code == 409 and "second factor" in reply.json()["detail"]
    assert query(app, "SELECT * FROM paired_devices") == []


def test_an_admin_can_sign_an_account_out(app, introducer, clock):
    admin, viewer_id = with_viewer(app)
    viewer = log_in(app, "viewer", VIEWER)
    pair(admin, introducer, viewer_id)
    path = f"/admin/users/{viewer_id}/logins"
    assert viewer.delete(path).status_code == 403
    assert admin.delete(path).status_code == 200
    assert viewer.get("/me/paired-devices").status_code == 401
    assert query(app, "SELECT COUNT(*) FROM trusted_devices WHERE user_id = ?", (viewer_id,)) == [(0,)]
    assert len(admin.get(f"/admin/users/{viewer_id}/paired-devices").json()) == 1
    [(own,)] = query(app, "SELECT id FROM users WHERE username = 'admin'")
    assert admin.delete(f"/admin/users/{own}/logins").status_code == 409
    assert admin.delete("/admin/users/999/logins").status_code == 404
    clock(10 * 60 + 1)
    assert admin.delete(path).status_code == 428


def test_the_old_entry_of_the_same_device_is_named(app, introducer):
    client = log_in(app)
    _, first = pair(client, introducer, name="Android phone")
    pair(client, introducer, name="Another phone")
    client.put(f"/me/paired-devices/{first}", json={"name": "Kitchen phone"})
    # An entry from a version that did not keep the device's own name
    query(app, "INSERT INTO paired_devices (user_id, device_id, public_key, kind, name, paired_at) SELECT id, 'x', 'x', 'phone', 'Android phone', 1 FROM users")
    code = begin(client)
    ask(introducer, code["link"], name="Android phone")
    older = client.post(f"/admin/pairings/{code['id']}/add").json()["older"]
    assert [device["name"] for device in older] == ["Kitchen phone", "Android phone"]
    code = begin(client)
    ask(introducer, code["link"], kind="computer", name="Android phone")
    assert client.post(f"/admin/pairings/{code['id']}/add").json()["older"] == []


def test_a_lost_connection_ends_the_code(app, introducer):
    client = log_in(app)
    code = begin(client)
    introducer.outside.on_lost()
    assert state(client, code) == "lost"
    assert client.post(f"/admin/pairings/{code['id']}/add").status_code == 409
    # A finished pairing keeps its result
    code = begin(client)
    ask(introducer, code["link"])
    client.post(f"/admin/pairings/{code['id']}/add")
    introducer.outside.on_lost()
    assert state(client, code) == "added"
