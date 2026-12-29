"""What the tests of pairing share: the side of the new device, and a login with a second factor."""
import json
import sqlite3
import time
from contextlib import closing
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from app import keys, pairing
from app.main import totp_code


class NewDevice:
    """The side of the phone or computer, as pairing.py describes it."""

    def __init__(self, link, kind="phone", name="Test phone"):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self.private_key = keys.server_key(db)
        self.key = keys.public_key_text(self.private_key)
        address, end = link.split("/#")
        self.host = address.removeprefix("https://")
        self.secret, self.fingerprint = end[:22], end[22:]
        self.shared = pairing.derive(self.secret, self.host)
        self.kind, self.name = kind, name

    def request(self, **changes):
        body = json.dumps({"key": self.key, "kind": self.kind, "name": self.name, **changes})
        text = pairing.signed_text("request", self.shared.number, self.key, body)
        signature = pairing.to_text(keys.short_signature(self.private_key, text))
        return pairing.seal(self.shared.to_server, "request", {"body": body, "signature": signature})

    def read(self, name, sealed, server_key):
        message = pairing.unseal(self.shared.to_device, name, sealed)
        text = pairing.signed_text(name, self.shared.number, self.key, message["body"])
        pairing.check_signature(server_key, message["signature"], text)
        return json.loads(message["body"])

    def path(self, host, device_id):
        """The address of a paired device at the introducer, with its signature."""
        now = int(time.time() * 1000)
        text = f"onlyguarder-introducer-v1\ndevice\n{host}\n{device_id}\n{now}".encode()
        signature = pairing.to_text(keys.short_signature(self.private_key, text))
        return "/device?" + urlencode({"id": device_id, "time": now, "signature": signature})


def query(database, sql, params=()):
    with closing(sqlite3.connect(database)) as db, db:
        return db.execute(sql, params).fetchall()


def current_code(database, username):
    """A code from the authenticator app. One that was used already is followed by the next one."""
    sql = "SELECT totp_secret, totp_last_step FROM users WHERE username = ?"
    [(secret, last_step)] = query(database, sql, (username,))
    return totp_code(secret, max(int(time.time() // 30), (last_step or 0) + 1))


def log_in_with_code(app, database, username, password):
    """Sets up the second factor at the first login, and uses it at the next ones."""
    client = TestClient(app, base_url="http://192.168.1.50:8000", client=("192.168.1.20", 50000))
    reply = client.post("/login", json={"username": username, "password": password})
    assert reply.status_code == 200, reply.text
    if "login_token" in reply.json():
        body = {"login_token": reply.json()["login_token"], "code": current_code(database, username)}
        assert client.post("/login/code", json=body).status_code == 200
    else:
        secret = client.post("/me/second-factor/setup", json={"password": password}).json()["secret"]
        code = totp_code(secret, int(time.time() // 30))
        assert client.post("/me/second-factor/confirm", json={"code": code}).status_code == 200
    return client
