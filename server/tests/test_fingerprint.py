"""The login with a fingerprint. The phone is played by a key, which the finger would unlock in the app."""
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import fingerprint, keys, main, pairing, remote
from pairing_helpers import current_code, log_in_with_code
from test_pairing import ADMIN, VIEWER, Introducer, app, clock, introducer, query, with_viewer  # noqa: F401
from test_remote import Outside

# FingerprintTest.kt of the Viewer app checks the same example
EXAMPLE = json.loads((Path(__file__).parent / "fingerprint_example.json").read_text())
pytestmark = pytest.mark.needs_package("cryptography", "websockets")
HOME = "http://192.168.1.50:8000"


def new_key():
    from cryptography.hazmat.primitives.asymmetric import ec

    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def admin(app):
    return log_in_with_code(app, app.state.database, "admin", ADMIN)


def proof(app, client, name, signer, challenge=None, server_key=None, **changes):
    if challenge is None:
        reply = client.post("/me/fingerprint/challenge") if name == "add" else client.get("/login/fingerprint")
        assert reply.status_code == 200, reply.text
        challenge = reply.json()["challenge"]
    if server_key is None:
        server_key = client.get("/app/proof", params={"challenge": "A" * 43}).json()["key"]
    signature = pairing.to_text(keys.short_signature(signer, fingerprint.signed_text(name, server_key, challenge)))
    return {"key": keys.public_key_text(signer), "challenge": challenge, "signature": signature, **changes}


def turn_on(app, client):
    key = new_key()
    reply = client.put("/me/fingerprint", json=proof(app, client, "add", key))
    assert reply.status_code == 200, reply.text
    return key


def log_in(app, key, client=None, headers=None):
    client = client or TestClient(app, base_url=HOME)
    return client.post("/login/fingerprint", json=proof(app, client, "login", key), headers=headers)


def key_count(app):
    return query(app, "SELECT COUNT(*) FROM fingerprint_keys")[0][0]


def test_both_ends_sign_the_same_texts():
    for name in ("add", "login"):
        text = fingerprint.signed_text(name, EXAMPLE["server_key"], EXAMPLE["challenge"])
        assert text.decode() == EXAMPLE[f"{name}_text"]
        assert fingerprint.is_signed(name, EXAMPLE["server_key"], EXAMPLE["key"], EXAMPLE["challenge"], EXAMPLE[f"{name}_signature"])
    assert not fingerprint.is_signed("add", EXAMPLE["server_key"], EXAMPLE["key"], EXAMPLE["challenge"], EXAMPLE["login_signature"])


def test_it_replaces_the_password_and_the_code(app, admin):
    key = turn_on(app, admin)
    [(title, message, muted)] = query(app, "SELECT title, message, muted FROM notifications WHERE title = 'Fingerprint login'")
    assert "admin" in message and muted == 0
    admin.post("/logout")
    assert admin.get("/layout").status_code == 401
    reply = log_in(app, key, admin)
    assert reply.status_code == 200, reply.text
    assert reply.json()["username"] == "admin" and reply.json()["can_change"] is True
    assert admin.get("/layout").status_code == 200
    # The same device, and not one more
    [device] = admin.get("/me/devices").json()
    assert device["current"] and device["fingerprint"]


def test_sensitive_changes_still_need_the_password_and_a_code(app, admin):
    key = turn_on(app, admin)
    admin.post("/logout")
    log_in(app, key, admin)
    assert admin.put("/me/password", json={"password": "another-long-password"}).status_code == 428
    assert admin.post("/me/fingerprint/challenge").status_code == 428
    assert admin.post("/me/check", json={"password": ADMIN}).status_code == 403
    assert admin.post("/me/check", json={"password": ADMIN, "code": current_code(app.state.database, "admin")}).status_code == 200
    assert admin.post("/me/fingerprint/challenge").status_code == 200


def test_turning_it_on_needs_a_recent_check(app, admin, clock):
    ready = proof(app, admin, "add", new_key())
    clock(main.RECENT_CHECK_S + 1)
    assert admin.put("/me/fingerprint", json=ready).status_code == 428
    assert TestClient(app, base_url=HOME).put("/me/fingerprint", json=ready).status_code == 401
    assert key_count(app) == 0


def test_only_the_right_signature_logs_in(app, admin):
    key, other = turn_on(app, admin), new_key()
    client = TestClient(app, base_url=HOME)
    used = proof(app, client, "login", key)
    assert client.post("/login/fingerprint", json=used).status_code == 200
    client = TestClient(app, base_url=HOME)
    for wrong, status in (
        (used, 410),
        (proof(app, client, "login", key, challenge="A" * 43), 410),
        (proof(app, client, "login", other), 404),
        (proof(app, client, "login", other, key=keys.public_key_text(key)), 401),
        # What was signed for another purpose or another home
        (proof(app, client, "add", key, challenge=client.get("/login/fingerprint").json()["challenge"]), 401),
        (proof(app, client, "login", key, server_key=keys.public_key_text(other)), 401),
        (proof(app, client, "login", key, signature="A" * 86), 401),
        (proof(app, client, "login", key, signature="?" * 86), 401),
        (proof(app, client, "login", key, key="A" * 87), 401),
        (proof(app, client, "login", key, signature="A"), 422),
    ):
        assert client.post("/login/fingerprint", json=wrong).status_code == status
    assert client.get("/layout").status_code == 401
    assert query(app, "SELECT COUNT(*) FROM login_attempts") == [(0,)]


def test_a_challenge_ends_and_there_are_not_endlessly_many(app, admin, monkeypatch):
    key = turn_on(app, admin)
    client = TestClient(app, base_url=HOME)
    late = proof(app, client, "login", key)
    real = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: real() + fingerprint.CHALLENGE_S + 1)
    assert client.post("/login/fingerprint", json=late).status_code == 410
    challenges = fingerprint.Challenges()
    first = challenges.new()
    for _ in range(fingerprint.MOST_CHALLENGES):
        last = challenges.new()
    assert len(challenges.open) == fingerprint.MOST_CHALLENGES
    assert not challenges.take(first) and challenges.take(last) and not challenges.take(last)


def test_it_ends_with_the_device(app, admin):
    key = turn_on(app, admin)
    [device] = admin.get("/me/devices").json()
    assert admin.delete(f"/me/devices/{device['id']}").json()["logged_out"] is True
    assert log_in(app, key).status_code == 404


def test_it_ends_with_a_new_password_on_another_device(app, admin):
    key = turn_on(app, admin)
    computer = log_in_with_code(app, app.state.database, "admin", ADMIN)
    own = turn_on(app, computer)
    assert computer.put("/me/password", json={"password": "another-long-password"}).status_code == 200
    assert log_in(app, key).status_code == 404
    # The device of the change keeps its own, like its login
    assert log_in(app, own).status_code == 200


def test_it_ends_with_the_second_factor(app, admin):
    key = turn_on(app, admin)
    started = admin.post("/me/second-factor/setup", json={"password": ADMIN, "code": current_code(app.state.database, "admin")})
    code = main.totp_code(started.json()["secret"], int(time.time() // 30))
    assert admin.post("/me/second-factor/confirm", json={"code": code}).status_code == 200
    assert log_in(app, key).status_code == 404


def test_it_ends_when_an_admin_signs_the_account_out_or_deletes_it(app):
    admin, viewer_id = with_viewer(app)
    viewer = TestClient(app, base_url=HOME)
    for end in (f"/admin/users/{viewer_id}/logins", f"/admin/users/{viewer_id}"):
        # Viewers may use it too, also without a second factor
        assert viewer.post("/login", json={"username": "viewer", "password": VIEWER}).status_code == 200
        key = turn_on(app, viewer)
        assert log_in(app, key).json()["username"] == "viewer"
        assert admin.delete(end).status_code == 200
        assert log_in(app, key).status_code == 404 and key_count(app) == 0


def test_turning_it_off_and_on_again(app, admin):
    old = turn_on(app, admin)
    new = turn_on(app, admin)
    assert log_in(app, old).status_code == 404 and key_count(app) == 1
    assert admin.delete("/me/fingerprint").status_code == 200
    assert admin.get("/me/devices").json()[0]["fingerprint"] is False
    assert log_in(app, new).status_code == 404


def test_the_key_goes_on_when_the_app_has_lost_its_mark(app, admin):
    key = turn_on(app, admin)
    fresh = TestClient(app, base_url=HOME)
    assert log_in(app, key, fresh).status_code == 200
    devices = {device["current"]: device for device in fresh.get("/me/devices").json()}
    assert devices[True]["fingerprint"] and not devices[False]["fingerprint"]


def test_from_outside_the_phone_itself_must_ask_too(app, admin, introducer):
    key = turn_on(app, admin)
    phone = Outside(app, admin, introducer)
    assert log_in(app, key, phone.client).status_code == 401
    before = query(app, "SELECT COUNT(*) FROM notifications")[0][0]
    for _ in range(2):
        reply = log_in(app, key, phone.client, phone.proof())
        assert reply.status_code == 200, reply.text
    assert phone.client.get("/layout").status_code == 200
    # The admins hear of the first one only
    assert query(app, "SELECT COUNT(*) FROM notifications")[0][0] == before + 1
    assert "fingerprint" in query(app, "SELECT message FROM notifications ORDER BY id DESC LIMIT 1")[0][0]
    # It counts as no code, so the next password still needs one
    assert phone.give_password().json()["code_required"] is True
    assert phone.client.put("/me/fingerprint", json={}).status_code == 403


def test_from_outside_only_the_account_of_the_phone_works(app, introducer):
    admin, _ = with_viewer(app)
    viewer = TestClient(app, base_url=HOME)
    viewer.post("/login", json={"username": "viewer", "password": VIEWER})
    key = turn_on(app, viewer)
    phone = Outside(app, admin, introducer)
    assert log_in(app, key, phone.client, phone.proof()).status_code == 403
