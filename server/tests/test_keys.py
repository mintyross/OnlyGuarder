import logging
import sqlite3
import threading
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import keys
from app.main import create_app

ADMIN = "correct-horse-battery"
SETTINGS = (keys.SERVER_KEY_SETTING, keys.WEB_PUSH_KEY_SETTING)
needs_cryptography = pytest.mark.needs_package("cryptography")


def open_database(tmp_path):
    return closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3"))


def stored_keys(tmp_path):
    with open_database(tmp_path) as db:
        return dict(db.execute("SELECT key, value FROM settings WHERE key IN (?, ?)", SETTINGS).fetchall())


def use_both_keys(tmp_path):
    with open_database(tmp_path) as db, db:
        return [key.private_numbers().private_value for key in (keys.server_key(db), keys.web_push_key(db))]


def start(tmp_path, **options):
    return create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False, **options)


def test_starting_the_server_creates_no_keys(tmp_path):
    start(tmp_path)
    assert stored_keys(tmp_path) == {}


@needs_cryptography
def test_keys_are_created_once_and_survive_a_restart(tmp_path):
    start(tmp_path)
    first = use_both_keys(tmp_path)
    saved = stored_keys(tmp_path)
    assert set(saved) == set(SETTINGS)
    assert first[0] != first[1]
    start(tmp_path)
    assert use_both_keys(tmp_path) == first
    assert stored_keys(tmp_path) == saved


@needs_cryptography
def test_both_keys_can_sign(tmp_path):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    start(tmp_path)
    with open_database(tmp_path) as db, db:
        for key in (keys.server_key(db), keys.web_push_key(db)):
            assert key.curve.name == "secp256r1"
            signature = key.sign(b"message", ec.ECDSA(hashes.SHA256()))
            key.public_key().verify(signature, b"message", ec.ECDSA(hashes.SHA256()))


@needs_cryptography
def test_requests_at_the_same_time_get_the_same_key(tmp_path, monkeypatch):
    start(tmp_path)
    # Every thread has found no key before the first one stores its own
    together = threading.Barrier(4, timeout=10)
    create = keys.new_private_key

    def create_together():
        key = create()
        together.wait()
        return key

    monkeypatch.setattr(keys, "new_private_key", create_together)
    results = []

    def ask():
        with open_database(tmp_path) as db, db:
            results.append(keys.server_key(db).private_numbers().private_value)

    threads = [threading.Thread(target=ask) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 4 and len(set(results)) == 1


@needs_cryptography
def test_a_damaged_key_is_reported_and_not_replaced(tmp_path):
    start(tmp_path)
    with open_database(tmp_path) as db, db:
        db.execute("INSERT INTO settings (key, value) VALUES (?, 'damaged')", (keys.SERVER_KEY_SETTING,))
        with pytest.raises(ValueError):
            keys.server_key(db)
    assert stored_keys(tmp_path) == {keys.SERVER_KEY_SETTING: "damaged"}


@needs_cryptography
def test_keys_are_never_in_an_answer_or_in_the_log(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    start(tmp_path)
    use_both_keys(tmp_path)
    app = start(tmp_path, guard_tokens={"guard-1": "token-1"})
    client = TestClient(app, raise_server_exceptions=False)
    assert client.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200

    # Every page that can be read, with the settings saved once in between
    paths = [path for path, methods in app.openapi()["paths"].items() if "get" in methods]
    assert "/admin/settings" in paths and "/layout" in paths
    answers = []
    for path in paths:
        for name, value in (("guard_id", "guard-1"), ("event_id", "1"), ("segment_id", "1"), ("user_id", "1"), ("pairing_id", "x")):
            path = path.replace("{" + name + "}", value)
        assert "{" not in path
        answers.append(client.get(path, params={"from_ts": 0, "to_ts": 60}).text)
    settings = client.get("/admin/settings").json()
    saved = client.put("/admin/settings", json=settings)
    assert saved.status_code == 200, saved.text
    answers.append(saved.text)

    # A line of the stored text is searched for, because an answer could write line breaks differently
    secrets = [line for value in stored_keys(tmp_path).values() for line in value.split("\n") if line and "-----" not in line]
    assert len(secrets) >= 4
    seen = "\n".join(answers) + caplog.text
    assert not [line for line in secrets if line in seen]
    assert not [name for name in SETTINGS if name in seen]
    # Saving the settings keeps the keys
    assert set(stored_keys(tmp_path)) == set(SETTINGS)
