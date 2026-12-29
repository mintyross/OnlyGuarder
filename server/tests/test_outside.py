"""The outgoing connection to the introducer. A small stand-in on this computer plays the introducer."""
import base64
import importlib.util
import datetime
import json
import logging
import socket
import sqlite3
import ssl
import threading
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import keys, outside
from app.main import create_app

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"
ALERT = "The outside connection has been down for ten minutes."
WORKERS_HOST = "introducer-0123456789abcdef0123.example.workers.dev"
connects = pytest.mark.needs_package("cryptography", "websockets")
needs_cryptography = pytest.mark.needs_package("cryptography")


class StandIn:
    """Checks every proof like introducer/src/proof.js, and answers signs of life."""

    def __init__(self, port=0):
        from websockets.sync.server import serve

        self.public_key = None
        self.proofs = []
        self.agents = []
        self.alive_at = []
        self.connections = []
        # Refusals to give, one for each try, and whether signs of life stay without an answer
        self.refusals = []
        self.silent = False
        self.more = {}
        self.server = serve(self.talk, "127.0.0.1", port, process_request=self.check)
        self.host = "127.0.0.1:%d" % self.server.socket.getsockname()[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def check(self, connection, request):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

        signed_at = request.headers["X-OnlyGuarder-Time"]
        signature = base64.urlsafe_b64decode(request.headers["X-OnlyGuarder-Signature"] + "==")
        assert request.path == "/server" and len(signature) == 64
        point = base64.urlsafe_b64decode(self.public_key + "==")
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point).verify(
            encode_dss_signature(int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")),
            f"onlyguarder-introducer-v1\nserver\n{request.headers['Host']}\n{signed_at}".encode(),
            ec.ECDSA(hashes.SHA256()),
        )
        self.proofs.append(int(signed_at))
        self.agents.append(request.headers["User-Agent"])
        if self.refusals:
            status, body = self.refusals.pop(0)
            return connection.respond(status, json.dumps(body))
        return None

    def talk(self, connection):
        self.connections.append(connection)
        connection.send(json.dumps({"type": "hello", "version": 1, **self.more}))
        for message in connection:
            assert json.loads(message) == {"type": "alive"}
            self.alive_at.append(time.monotonic())
            if not self.silent:
                connection.send('{"type":"from a newer introducer"}')
                connection.send('{"type":"alive","usage":{}}')

    def close(self):
        self.server.shutdown()
        for connection in self.connections:
            connection.close()


@pytest.fixture
def stand_in():
    made = []

    def make(port=0):
        made.append(StandIn(port))
        return made[-1]

    yield make
    for one in made:
        one.close()


@pytest.fixture
def quick(monkeypatch):
    """A minute becomes a moment. The alert is far away unless a test moves it."""
    monkeypatch.setattr(outside, "ALIVE_EVERY_S", 0.1)
    monkeypatch.setattr(outside, "ANSWER_WAIT_S", 0.5)
    monkeypatch.setattr(outside, "CHANGE_CHECK_S", 0.05)
    monkeypatch.setattr(outside, "PAUSES_S", (0.05, 0.1))
    return monkeypatch


@pytest.fixture
def start(tmp_path):
    apps = []

    def build(**options):
        settings = {
            "data_dir": tmp_path, "admin_password": ADMIN, "admins_need_second_factor": False, "local_introducer": True,
        }
        apps.append(create_app(**{**settings, **options}))
        return apps[-1]

    yield build
    for app in apps:
        app.state.outside_connection.stop()


@pytest.fixture
def clock(monkeypatch):
    real = time.time
    moved = {"by": 0.0}
    monkeypatch.setattr(time, "time", lambda: real() + moved["by"])

    def move(seconds):
        moved["by"] += seconds

    return move


def log_in(app, username="admin", password=ADMIN):
    client = TestClient(app)
    assert client.post("/login", json={"username": username, "password": password}).status_code == 200
    return client


def set_up(client, introducer):
    code = client.post("/admin/outside/code").json()["code"]
    begun = TestClient(client.app).post("/outside/begin", json={"code": code}).json()
    if isinstance(introducer, StandIn):
        introducer.public_key = begun["public_key"]
        introducer = introducer.host
    reply = TestClient(client.app).post("/outside/finish", json={"ticket": begun["ticket"], "host": introducer})
    assert reply.status_code == 200, reply.text


def eventually(check, seconds=15):
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if check():
            return
        time.sleep(0.02)
    pytest.fail("it did not happen in time")


def state(client):
    return client.get("/admin/outside").json()["state"]


def query(tmp_path, sql, params=()):
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        return db.execute(sql, params).fetchall()


def alerts(tmp_path):
    return query(tmp_path, "SELECT message, muted FROM notifications WHERE kind = 'outside'")


def outside_threads():
    return [thread for thread in threading.enumerate() if thread.name == "outside-connection"]


# The setup


def test_nothing_runs_until_it_is_set_up(start, tmp_path):
    before = outside_threads()
    client = log_in(start())
    assert client.get("/admin/outside").json() == {
        "state": "off", "host": None, "since": None, "reason": None, "is_old": False,
        "needs_update": False, "can_set_up": False, "setup": None,
    }
    assert outside_threads() == before
    assert query(tmp_path, "SELECT key FROM settings WHERE key LIKE 'outside%' OR key LIKE '%private_key'") == []


@needs_cryptography
def test_the_setup_needs_an_admin_with_a_recent_check(start, clock):
    app = start()
    admin = log_in(app)
    admin.post("/admin/users", json={"username": "viewer", "password": VIEWER, "is_admin": False})
    requests = [("GET", "/admin/outside"), ("POST", "/admin/outside/code"), ("DELETE", "/admin/outside")]
    for method, path in requests:
        assert TestClient(app).request(method, path).status_code == 401
        assert log_in(app, "viewer", VIEWER).request(method, path).status_code == 403
    clock(10 * 60 + 1)
    assert admin.get("/admin/outside").status_code == 200
    assert [admin.request(*request).status_code for request in requests[1:]] == [428, 428]
    assert admin.post("/me/check", json={"password": ADMIN}).status_code == 200
    assert [admin.request(*request).status_code for request in requests[1:]] == [200, 200]


@needs_cryptography
def test_an_admin_without_a_second_factor_cannot_set_it_up(start):
    client = log_in(start(admins_need_second_factor=True))
    assert client.post("/admin/outside/code").status_code == 403


@needs_cryptography
def test_the_code_works_once_and_for_ten_minutes(start, clock, tmp_path):
    app = start()
    admin, tool = log_in(app), TestClient(app)

    def begin(code):
        return tool.post("/outside/begin", json={"code": code})

    def new_code():
        reply = admin.post("/admin/outside/code").json()
        assert reply["expires_in_seconds"] == 600
        return reply["code"]

    assert begin("").status_code == begin("AAAA-AAAA-AAAA-AAAA").status_code == 401
    code = new_code()
    reply = begin(f" {code.lower().replace('-', ' ')} ")
    assert reply.status_code == 200
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db:
        assert reply.json()["public_key"] == keys.public_key_text(keys.server_key(db))
    assert reply.json()["host"] is None
    assert begin(code).status_code == 401

    code = new_code()
    clock(10 * 60 - 1)
    assert begin(code).status_code == 200
    admin.post("/me/check", json={"password": ADMIN})
    code = new_code()
    clock(10 * 60)
    assert begin(code).status_code == 401
    admin.post("/me/check", json={"password": ADMIN})
    old, new = new_code(), new_code()
    assert [begin(old).status_code, begin(new).status_code] == [401, 200]


@needs_cryptography
def test_the_permission_to_finish_works_for_one_address_and_ends(start, clock, monkeypatch):
    # Nothing here may try to reach the real address
    monkeypatch.setattr(outside.OutsideConnection, "talk", lambda self, host: (_ for _ in ()).throw(OSError()))
    app = start()
    admin, tool = log_in(app), TestClient(app)

    def ticket():
        code = admin.post("/admin/outside/code").json()["code"]
        return tool.post("/outside/begin", json={"code": code}).json()["ticket"]

    def finish(value, host=WORKERS_HOST):
        return tool.post("/outside/finish", json={"ticket": value, "host": host}).status_code

    assert finish("") == finish("wrong") == 401
    first = ticket()
    # The answer can get lost, so the same address may come again, but no other one
    assert [finish(first), finish(first), finish(first, "other.example.workers.dev")] == [200, 200, 401]
    assert admin.get("/admin/outside").json()["host"] == WORKERS_HOST

    # A repeated setup learns the present address
    code = admin.post("/admin/outside/code").json()["code"]
    assert tool.post("/outside/begin", json={"code": code}).json()["host"] == WORKERS_HOST

    for end in (lambda: admin.delete("/admin/outside"), lambda: admin.post("/admin/outside/code"), lambda: clock(30 * 60)):
        admin.post("/me/check", json={"password": ADMIN})
        value = ticket()
        end()
        assert finish(value) == 401


@needs_cryptography
def test_only_addresses_of_cloudflare_are_accepted(start, monkeypatch):
    monkeypatch.setattr(outside.OutsideConnection, "talk", lambda self, host: (_ for _ in ()).throw(OSError()))
    app = start(local_introducer=False)
    admin, tool = log_in(app), TestClient(app)
    code = admin.post("/admin/outside/code").json()["code"]
    ticket = tool.post("/outside/begin", json={"code": code}).json()["ticket"]
    wrong = [
        "", "workers.dev", "example.workers.dev", "a.b.c.workers.dev", "a.b.workers.dev.example.com", "a.b.workers.dev/x",
        "a.b.workers.dev:444", "a.b.workers.dev\n", "user@a.b.workers.dev", "A.b.workers.dev", "https://a.b.workers.dev",
        "127.0.0.1:8000", "192.168.1.50", "a.bxworkers.dev",
    ]
    for host in wrong:
        assert tool.post("/outside/finish", json={"ticket": ticket, "host": host}).status_code == 400, host
    # A refused address does not use up the permission
    assert tool.post("/outside/finish", json={"ticket": ticket, "host": WORKERS_HOST}).status_code == 200


def test_a_missing_package_is_explained_and_changes_nothing(start, quick, tmp_path, monkeypatch):
    def missing(db):
        raise ModuleNotFoundError("No module named 'cryptography'", name="cryptography")

    monkeypatch.setattr(keys, "server_key", missing)
    # The connection would load websockets first, which may be missing here too
    monkeypatch.setattr(outside.OutsideConnection, "talk", lambda self, host: missing(None))
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        db.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        outside.save_host(db, WORKERS_HOST)
    if importlib.util.find_spec("websockets") is None:
        monkeypatch.setattr(outside.OutsideConnection, "connect_once", outside.OutsideConnection.talk)
    client = log_in(start(guard_tokens={"guard-1": "token-1"}))
    reply = client.post("/admin/outside/code")
    assert reply.status_code == 503 and "package" in reply.json()["detail"]
    eventually(lambda: state(client) == "broken")
    assert "package" in client.get("/admin/outside").json()["reason"]
    upload = client.post(
        "/guards/guard-1/segments", headers={"X-Guard-Token": "token-1"},
        data={"started_at": 1000.0, "ended_at": 1060.0}, files={"file": ("a.mp4", b"fake-mp4", "video/mp4")},
    )
    assert upload.status_code == 200


# The connection


@connects
def test_it_connects_and_sends_signs_of_life(start, quick, stand_in):
    client, introducer = log_in(start()), stand_in()
    began = time.time()
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected")
    shown = client.get("/admin/outside").json()
    assert shown["host"] == introducer.host and shown["reason"] is None and began <= shown["since"] <= time.time()
    eventually(lambda: len(introducer.alive_at) >= 5)
    assert len(introducer.proofs) == 1
    assert introducer.agents == ["OnlyGuarder"]
    assert abs(introducer.proofs[0] - time.time() * 1000) < 30_000


@connects
def test_the_introducer_tells_its_build(start, quick, stand_in):
    app, introducer = start(), stand_in()
    client = log_in(app)
    for more, build in (({"build": "0123456789abcdef"}, "0123456789abcdef"), ({"build": "<b>x</b>"}, None), ({}, None)):
        introducer.more, before = more, len(introducer.connections)
        set_up(client, introducer)
        eventually(lambda: len(introducer.connections) > before and state(client) == "connected")
        assert app.state.outside_connection.build == build
        assert client.delete("/admin/outside").status_code == 200


def test_the_first_sign_of_life_does_not_wait_for_a_minute(start, stand_in):
    client, introducer = log_in(start()), stand_in()
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected", seconds=10)
    assert len(introducer.alive_at) == 1
    assert (outside.ALIVE_EVERY_S, outside.ALERT_AFTER_S) == (60, 600)


@connects
def test_it_comes_back_after_a_break_and_after_a_restart_of_either_side(start, quick, stand_in):
    app = start()
    client, introducer = log_in(app), stand_in()
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected")

    introducer.connections[0].close()
    eventually(lambda: len(introducer.connections) == 2 and state(client) == "connected")

    introducer.close()
    eventually(lambda: state(client) == "broken")
    assert client.get("/admin/outside").json()["reason"]
    since = client.get("/admin/outside").json()["since"]
    time.sleep(0.3)
    assert client.get("/admin/outside").json()["since"] == since
    again = stand_in(int(introducer.host.split(":")[1]))
    again.public_key = introducer.public_key
    eventually(lambda: state(client) == "connected")

    app.state.outside_connection.stop()
    client = log_in(start())
    eventually(lambda: len(again.connections) == 2 and state(client) == "connected")


@connects
def test_it_connects_again_when_no_answer_comes(start, quick, stand_in):
    client, introducer = log_in(start()), stand_in()
    introducer.silent = True
    set_up(client, introducer)
    eventually(lambda: len(introducer.connections) >= 2)
    assert client.get("/admin/outside").json()["reason"] == "The introducer does not answer."
    introducer.silent = False
    eventually(lambda: state(client) == "connected")


@connects
def test_a_wrong_clock_is_corrected_at_once(start, quick, stand_in):
    quick.setattr(outside, "PAUSES_S", (60,))
    client, introducer = log_in(start()), stand_in()
    right = int(time.time() * 1000) + 3_600_000
    introducer.refusals = [(401, {"error": "time", "now": right})]
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected")
    assert len(introducer.proofs) == 2
    assert 0 <= introducer.proofs[1] - right < 30_000


@connects
def test_a_used_time_is_followed_by_a_later_one(start, quick, stand_in):
    quick.setattr(outside, "PAUSES_S", (60,))
    client, introducer = log_in(start()), stand_in()
    newest = int(time.time() * 1000) + 200_000
    introducer.refusals = [(401, {"error": "used", "newer_than": newest})]
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected")
    assert introducer.proofs[1] == newest + 1


@connects
@pytest.mark.parametrize(
    "refusal, words",
    [
        ((401, {"error": "signature"}), "Run the setup again"),
        ((503, {"error": "no key"}), "Run the setup again"),
        ((404, {}), "no introducer at the saved address"),
        ((429, {}), "free allowance"),
        ((401, {"error": "time", "now": "soon"}), "clock"),
        ((500, ["nonsense"]), "error 500"),
    ],
)
def test_a_refusal_is_explained(start, quick, stand_in, refusal, words):
    quick.setattr(outside, "PAUSES_S", (60,))
    client, introducer = log_in(start()), stand_in()
    introducer.refusals = [refusal]
    set_up(client, introducer)
    eventually(lambda: state(client) == "broken")
    assert words in client.get("/admin/outside").json()["reason"]
    assert len(introducer.proofs) == 1


@pytest.fixture
def false_answer(tmp_path):
    """Answers with a certificate that nobody vouches for, like a router without internet. Keeps what it is told."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, WORKERS_HOST[:64])])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(WORKERS_HOST)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    pem = tmp_path / "false-answer.pem"
    pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ) + certificate.public_bytes(serialization.Encoding.PEM)
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    listener = socket.create_server(("127.0.0.1", 0))
    told = []

    def answer():
        while True:
            try:
                plain, _ = listener.accept()
            except OSError:
                return
            plain.settimeout(5)
            try:
                with context.wrap_socket(plain, server_side=True) as secure:
                    told.append(secure.recv(4096))
            except OSError:
                told.append(b"")

    threading.Thread(target=answer, daemon=True).start()
    yield listener.getsockname(), told
    listener.close()


@connects
def test_a_false_certificate_is_refused_and_explained(start, quick, false_answer):
    from websockets.sync import client as websockets_client

    address, told = false_answer
    real_connect = websockets_client.connect
    quick.setattr(outside, "PAUSES_S", (60,))
    # The name stays the one at Cloudflare, but the answer comes from this computer
    quick.setattr(
        websockets_client, "connect",
        lambda uri, **options: real_connect(uri, sock=socket.create_connection(address), **options),
    )
    client = log_in(start())
    set_up(client, WORKERS_HOST)
    eventually(lambda: state(client) == "broken" and told)
    reason = client.get("/admin/outside").json()["reason"]
    assert "internet connection at home may be down" in reason and "new setup" in reason
    # The signed time was not sent to the wrong place
    assert told == [b""]


@connects
def test_disconnect_ends_the_connection_and_forgets_the_address(start, quick, stand_in, tmp_path):
    client, introducer = log_in(start()), stand_in()
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected")
    assert client.delete("/admin/outside").status_code == 200
    assert state(client) == "off"
    connection = introducer.connections[0]
    eventually(lambda: connection.close_code is not None)
    time.sleep(0.3)
    assert len(introducer.connections) == 1
    assert query(tmp_path, "SELECT key FROM settings WHERE key LIKE 'outside%'") == []
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected")


@connects
def test_pauses_grow_and_start_again_after_a_lasting_connection(monkeypatch):
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close

    pauses = []
    connection = outside.OutsideConnection(None, None)
    monkeypatch.setattr(outside.log, "warning", lambda *_: None)
    now = {"time": 1000.0}
    monkeypatch.setattr(outside.time, "monotonic", lambda: now["time"])

    def lasts(seconds, error):
        def attempt(host):
            if seconds is not None:
                connection.note_answer(host)
                now["time"] += seconds
            raise error
        return attempt

    refused = outside.NoAnswer()
    replaced = ConnectionClosedError(Close(4000, "replaced"), None)
    offline = [ssl.SSLError(), TimeoutError(), socket.gaierror(), ConnectionRefusedError()]
    attempts = [lasts(None, refused)] * 18 + [lasts(5, refused), lasts(3600, refused), lasts(None, refused), lasts(3600, replaced)]
    # In the first five minutes home comes back quickly, before the offline alarm goes out
    expected = [5, 10] + [20] * 15 + [300, 20, 5, 10, 300]
    # Without internet at home the pauses stay short, and they do not make a later refusal wait longer
    attempts += [lasts(3600, refused)] + [lasts(None, error) for error in offline * 2] + [lasts(None, refused), lasts(None, OSError())]
    expected += [5, 5, 10, 20, 30, 30, 30, 30, 30, 10, 5]
    monkeypatch.setattr(connection, "connect_once", lambda host: attempts.pop(0)(host))

    def wait(pause, down_since):
        pauses.append(pause)
        now["time"] += pause
        connection.stopped = not attempts

    monkeypatch.setattr(connection, "wait_after_failure", wait)
    connection.keep_connected("host")
    assert pauses == expected


# The alert


@connects
def test_the_alert_is_sent_once_for_each_break(start, quick, stand_in, tmp_path):
    quick.setattr(outside, "ALERT_AFTER_S", 0.6)
    sent = []
    # How old the break was each time the server had decided about the alert
    decided = []
    decide = outside.OutsideConnection.wait_after_failure

    def noted(self, pause, down_since):
        decide(self, pause, down_since)
        decided.append(time.monotonic() - down_since)

    quick.setattr(outside.OutsideConnection, "wait_after_failure", noted)

    def decide_late_again():
        decided.clear()
        eventually(lambda: len([age for age in decided if age > 0.8]) >= 2)

    app = start(notify=lambda title, message: sent.append((title, message)))
    client, introducer = log_in(app), stand_in()
    client.put("/admin/alerts-mode", json={"mode": "away"})
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected")
    # The setup itself is told to all admins
    sent.clear()
    time.sleep(0.9)
    assert alerts(tmp_path) == []

    def one_break():
        count = len(alerts(tmp_path))
        introducer.close()
        eventually(lambda: len(alerts(tmp_path)) == count + 1)
        since = client.get("/admin/outside").json()["since"]
        [(sent_at,)] = query(tmp_path, "SELECT MAX(created_at) FROM notifications WHERE kind = 'outside'")
        assert sent_at - since >= 0.55
        decide_late_again()
        assert len(alerts(tmp_path)) == count + 1

    port = int(introducer.host.split(":")[1])
    one_break()
    # A restart during the same break does not report it again
    app.state.outside_connection.stop()
    client = log_in(start(notify=lambda title, message: sent.append((title, message))))
    decide_late_again()
    assert alerts(tmp_path) == [(ALERT, 0)]

    public_key, introducer = introducer.public_key, stand_in(port)
    introducer.public_key = public_key
    eventually(lambda: state(client) == "connected")
    one_break()
    assert alerts(tmp_path) == [(ALERT, 0)] * 2
    assert sent == [("Outside connection", ALERT)] * 2


@connects
def test_a_short_break_and_home_mode_send_nothing(start, quick, stand_in, tmp_path):
    quick.setattr(outside, "ALERT_AFTER_S", 1.0)
    sent = []
    client = log_in(start(notify=lambda title, message: sent.append(message)))
    introducer = stand_in()
    client.put("/admin/alerts-mode", json={"mode": "home"})
    set_up(client, introducer)
    eventually(lambda: state(client) == "connected")
    sent.clear()
    for _ in range(3):
        count = len(introducer.connections)
        introducer.connections[-1].close()
        eventually(lambda: len(introducer.connections) > count and state(client) == "connected")
        time.sleep(0.4)
    assert alerts(tmp_path) == []
    introducer.close()
    eventually(lambda: alerts(tmp_path) == [(ALERT, 1)])
    assert sent == []
    admin_sees = client.get("/notifications").json()["items"]
    assert [item["message"] for item in admin_sees] == [
        ALERT, "Your home now has an introducer at Cloudflare. Done by admin.", "The alerts were switched to Home. Done by admin.",
    ]


def test_an_alert_that_cannot_be_stored_is_tried_again(tmp_path):
    from contextlib import contextmanager

    @contextmanager
    def open_db():
        with closing(sqlite3.connect(tmp_path / "test.sqlite3")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            yield db

    tries = []

    def alert():
        tries.append(1)
        if len(tries) == 1:
            raise sqlite3.OperationalError("database is locked")

    connection = outside.OutsideConnection(open_db, alert)
    long_ago = time.monotonic() - outside.ALERT_AFTER_S
    for expected, noted in ((1, False), (2, True), (2, True)):
        connection.wait_after_failure(0, long_ago)
        assert (len(tries), connection.alert_sent) == (expected, noted)


# What must stay secret


@connects
def test_the_private_key_stays_on_the_server(start, quick, stand_in, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    client, introducer = log_in(start()), stand_in()
    code = client.post("/admin/outside/code")
    begun = client.post("/outside/begin", json={"code": code.json()["code"]})
    introducer.public_key = begun.json()["public_key"]
    finished = client.post("/outside/finish", json={"ticket": begun.json()["ticket"], "host": introducer.host})
    eventually(lambda: state(client) == "connected")
    introducer.connections[0].close()
    eventually(lambda: len(introducer.connections) == 2)
    seen = "\n".join(reply.text for reply in (code, begun, finished, client.get("/admin/outside"), client.get("/admin/settings")))
    # The debug log of websockets has everything that was sent to the introducer
    assert "X-OnlyGuarder-Signature" in caplog.text
    seen += caplog.text

    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db:
        secret = keys.server_key(db).private_numbers().private_value.to_bytes(32, "big")
        stored = keys.read_setting(db, keys.SERVER_KEY_SETTING)
    lines = [line for line in stored.split("\n") if line and "-----" not in line]
    forms = [*lines, secret.hex(), base64.b64encode(secret).decode()[:40], base64.urlsafe_b64encode(secret).decode()[:40]]
    assert len(lines) >= 2
    assert not [form for form in forms if form in seen]
    # The normal log, which starts at warnings, does not have the address or the code either
    normal = "\n".join(record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING)
    assert "No outside connection" in normal
    assert introducer.host not in normal and code.json()["code"] not in caplog.text
