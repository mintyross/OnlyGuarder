"""
Video from outside with two real ends: the server, line/service.py as a program of its own, and the phone of phone.py.
Only the introducer is played, and a spy between the service and the server keeps every byte that the service passes on.

This needs Linux and the packages of the line service. CI loads them with line/prepare.sh, and there nothing is skipped.
"""
import base64
import hashlib
import http.client
import importlib.util
import json
import os
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import pairing_helpers
from app import keys, live, pairing, remote
from app.main import create_app
from live_viewer import RATE, Camera, Viewer, summary
from pairing_helpers import NewDevice, current_code, log_in_with_code

ADMIN = "correct-horse-battery"
HOST = "introducer-0123456789abcdef0123.example.workers.dev"
SERVICE = Path(__file__).resolve().parents[1] / "line" / "service.py"
PACKAGES = os.environ.get("ONLYGUARDER_LINE_PACKAGES")
if PACKAGES:
    # At the end, so that the server keeps its own packages
    sys.path.append(PACKAGES)
IS_REQUIRED = os.environ.get("ONLYGUARDER_REQUIRE_LINE") == "1"
pytestmark = pytest.mark.skipif(
    not IS_REQUIRED and (sys.platform == "win32" or importlib.util.find_spec("aiortc") is None),
    reason="needs Linux and the packages of the line service",
)


def new_code(database):
    """Each code works once, and a test needs more of them than a minute has."""
    pairing_helpers.query(database, "UPDATE users SET totp_last_step = NULL")
    return current_code(database, "admin")


def wait_until(ready, seconds=15.0):
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if found := ready():
            return found
        time.sleep(0.02)
    return ready()


class Spy:
    """Stands in the place of the entrance for the service, and keeps what passes in both directions."""

    def __init__(self, folder, real):
        folder.mkdir()
        self.real, self.seen, self.tickets = real, bytearray(), []
        # Set by the test in which the line service itself plays the server
        self.impostor, self.heard = None, []
        os.symlink(real / "control", folder / "control")
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(folder / "entrance"))
        self.listener.listen()
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                service, _ = self.listener.accept()
            except OSError:
                return
            if self.impostor is not None:
                threading.Thread(target=self.pretend, args=(service,), daemon=True).start()
                continue
            server = socket.socket(socket.AF_UNIX)
            server.connect(str(self.real / "entrance"))
            threading.Thread(target=self.copy, args=(service, server, True), daemon=True).start()
            threading.Thread(target=self.copy, args=(server, service, False), daemon=True).start()

    def pretend(self, service):
        service.recv(44, socket.MSG_WAITALL)
        service.sendall(b"+")
        try:
            with self.impostor.wrap_socket(service, server_side=True) as line:
                self.heard.append(line.recv(1000))
        except OSError:
            self.heard.append(b"")

    def copy(self, source, target, is_up):
        try:
            first = True
            while data := source.recv(65536):
                if first and is_up:
                    self.tickets.append(data)
                first = False
                self.seen += data
                target.sendall(data)
        except OSError:
            pass
        for end in (source, target):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Home:
    """The server with one paired phone, and the introducer between them."""

    def __init__(self, folder):
        self.data = folder / "data"
        self.line_folder = folder / "data-line"
        self.line_folder.mkdir()
        self.spy = Spy(folder / "spy", self.line_folder)
        self.programs, self.sent = [], []
        self.app = create_app(
            data_dir=self.data, admin_password=ADMIN, guard_tokens={"guard-1": "token-1"}, line_starter=self.start_service,
        )
        self.database = self.data / "onlyguarder.sqlite3"
        pairing_helpers.query(self.database, "INSERT INTO settings (key, value) VALUES ('outside_host', ?)", (HOST,))
        self.outside = self.app.state.outside_connection
        self.outside.version, self.outside.connection = 4, self
        self.outside.build = self.app.state.introducer_setup.build
        self.access = self.app.state.remote_access
        self.admin = log_in_with_code(self.app, self.database, "admin", ADMIN)
        code = self.admin.post("/admin/pairings", json={}).json()
        self.device = NewDevice(code["link"], name="Test phone")
        self.says(type="pairing_joined")
        self.says(type="pairing", data=self.device.request())
        self.row = self.admin.post(f"/admin/pairings/{code['id']}/add").json()["id"]
        [(self.device_id,)] = self.query("SELECT device_id FROM paired_devices")

    def start_service(self):
        # Not through -I alone, because the packages are where this Python finds them
        packages = PACKAGES or str(Path(importlib.util.find_spec("aiortc").origin).parents[1])
        self.programs.append(subprocess.Popen(
            [sys.executable, "-I", str(SERVICE), str(self.line_folder.with_name("spy")), packages, "--local"],
            stderr=subprocess.PIPE, text=True,
        ))

    def query(self, sql, params=()):
        return pairing_helpers.query(self.database, sql, params)

    # The introducer

    def send(self, text):
        self.sent.append(json.loads(text))

    def says(self, **message):
        self.outside.read(json.dumps(message))

    def ask(self, offer, **changes):
        body = json.dumps({"time": int(time.time() * 1000), "offer": offer, **changes})
        signature = keys.short_signature(self.device.private_key, remote.signed_text("connect", self.device_id, body))
        self.sent.clear()
        data = {"name": "connect", "body": body, "signature": pairing.to_text(signature)}
        self.says(type="from_device", id=self.device_id, data=json.dumps(data))
        [message] = wait_until(lambda: [m for m in self.sent if m["type"] == "to_device"], 20)
        answer = json.loads(message["data"])
        with closing(sqlite3.connect(self.database)) as db:
            public_key = keys.public_key_text(keys.server_key(db))
        assert message["id"] == self.device_id and answer["name"] == "connected"
        pairing.check_signature(public_key, answer["signature"], remote.signed_text("connected", self.device_id, answer["body"]))
        return json.loads(answer["body"])

    # The switch

    def switch(self, is_on):
        return self.admin.put(
            "/admin/remote", json={"is_on": is_on, "password": ADMIN, "code": new_code(self.database)},
        )

    def turn_on(self):
        reply = self.switch(True)
        assert reply.status_code == 200, reply.text
        assert wait_until(lambda: self.access.describe()["state"] == "ready"), self.programs[-1].poll()

    def alerts(self):
        return [row[0] for row in self.query("SELECT title FROM notifications ORDER BY id")]


class FalseServer(Exception):
    pass


class Outside:
    """What the app on the phone does through the line."""

    def __init__(self, home, poor=None, links=4):
        from phone import Phone

        self.home, self.phone = home, Phone(poor)
        answer = home.ask(self.phone.offer())
        assert "answer" in answer, answer
        self.port = self.phone.connect(answer["answer"], links)
        # The phone knows the key from the pairing and looks at nothing else
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.check_hostname, self.context.verify_mode = False, ssl.CERT_NONE
        self.cookies = {}

    def request(self, method, path, body=None, **headers):
        line = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.context, timeout=40)
        with closing(line):
            line.connect()
            if self.key_of(line.sock.getpeercert(binary_form=True)) != self.home.device.fingerprint:
                raise FalseServer
            if body is not None:
                body, headers["Content-Type"] = json.dumps(body), "application/json"
            if self.cookies:
                headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
            line.request(method, path, body, headers)
            reply = line.getresponse()
            for name, value in reply.getheaders():
                if name.lower() == "set-cookie":
                    assert "secure" in value.lower() and "httponly" in value.lower()
                    name, _, value = value.partition(";")[0].partition("=")
                    self.cookies[name] = value
            return reply.status, reply.read()

    @staticmethod
    def key_of(certificate):
        from cryptography import x509

        key = x509.load_der_x509_certificate(certificate).public_key()
        with closing(sqlite3.connect(":memory:")):
            return pairing.fingerprint(keys.public_key_text(type("Key", (), {"public_key": lambda self: key})()))

    def log_in(self):
        challenge = json.loads(self.request("GET", "/remote/challenge")[1])["challenge"]
        text = remote.signed_text("login", self.home.device_id, challenge)
        proof = {
            "X-OnlyGuarder-Challenge": challenge,
            "X-OnlyGuarder-Signature": pairing.to_text(keys.short_signature(self.home.device.private_key, text)),
        }
        status, body = self.request("POST", "/login", {"username": "admin", "password": ADMIN}, **proof)
        assert status == 200, body
        code = new_code(self.home.database)
        status, body = self.request("POST", "/login/code", {"login_token": json.loads(body)["login_token"], "code": code})
        assert status == 200, body


@pytest.fixture
def home(tmp_path):
    made = Home(tmp_path)
    yield made
    made.access.stop()
    made.spy.listener.close()
    for program in made.programs:
        try:
            program.wait(timeout=10)
        finally:
            program.kill()
            program.stderr.close()


@pytest.fixture
def outside(home):
    made = []

    def make(**options):
        made.append(Outside(home, **options))
        return made[-1]

    yield make
    for one in made:
        one.phone.close()


def store_recording(home, size):
    content = os.urandom(size - 14) + b"end-of-footage"
    reply = home.admin.post(
        "/guards/guard-1/segments", headers={"X-Guard-Token": "token-1"},
        data={"started_at": "1000.0", "ended_at": "1060.0"}, files={"file": ("segment.mp4", content, "video/mp4")},
    )
    assert reply.status_code == 200, reply.text
    [(number,)] = home.query("SELECT id FROM segments")
    return content, f"/guards/guard-1/segments/{number}/video"


def test_a_phone_logs_in_and_watches_and_the_service_reads_nothing(home, outside):
    content, path = store_recording(home, 2_000_000)
    home.turn_on()
    phone = outside()
    assert phone.request("GET", path)[0] == 401
    phone.log_in()
    assert json.loads(phone.request("GET", "/admin/status")[1])["username"] == "admin"
    assert phone.request("GET", path) == (200, content)
    # A jump inside a video
    assert phone.request("GET", path, Range="bytes=1500000-1500099") == (206, content[1_500_000:1_500_100])
    assert phone.request("GET", "/")[0] == 200
    assert phone.request("DELETE", "/admin/guards/guard-1")[0] == 403
    assert "Login from outside" in home.alerts()

    seen = bytes(home.spy.seen)
    assert len(seen) > len(content)
    for secret in (ADMIN.encode(), b"end-of-footage", content[1000:1032], b"admin", b"/login", *map(str.encode, phone.cookies.values())):
        assert secret not in seen


def test_the_service_can_only_use_its_ticket(home, outside):
    home.turn_on()
    outside(links=1).request("GET", "/admin/status")
    [ticket, *_] = home.spy.tickets
    entrance = str(home.line_folder / "entrance")
    for text, answer in ((ticket, b"+"), (b"A" * 43 + b"\n", b""), (b"GET / HTTP/1.1\r\nHost: home\r\n" + b"x" * 30, b"")):
        with socket.socket(socket.AF_UNIX) as line:
            line.settimeout(10)
            line.connect(entrance)
            line.sendall(text)
            try:
                assert line.recv(10) == answer
            except ConnectionError:
                assert answer == b""


def test_a_false_server_gets_nothing(home, outside, tmp_path):
    from app import entrance

    home.turn_on()
    phone = outside(links=1)
    assert phone.request("GET", "/admin/status")[0] == 200
    other = tmp_path / "other"
    create_app(data_dir=other, admin_password=ADMIN)
    home.spy.impostor = entrance.certificate(lambda: closing(sqlite3.connect(other / "onlyguarder.sqlite3")))
    with pytest.raises(FalseServer):
        phone.request("POST", "/login", {"username": "admin", "password": ADMIN})
    assert wait_until(lambda: home.spy.heard) == [b""]


def test_a_poor_line_only_makes_it_slower(home, outside):
    content, path = store_recording(home, 1_500_000)
    home.turn_on()
    phone = outside(poor=(0.03, 0.01))
    phone.log_in()
    status, received = phone.request("GET", path)
    assert status == 200 and hashlib.sha256(received).digest() == hashlib.sha256(content).digest()
    assert sum(relay.dropped for relay in phone.phone.relays) > 5
    # A phone whose battery is empty says nothing at the end
    for relay in phone.phone.relays:
        relay.loss = 1
    assert wait_until(lambda: not home.access.lines, 60), "the line of a silent phone stayed open"


@pytest.mark.parametrize("speed, least", [(None, 10), (400_000, 1.5)])
def test_live_video_is_smooth_and_does_not_fall_behind(home, outside, speed, least):
    """On a line that is slower than the video, pictures are left out, and those that are shown are still new."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    home.query("INSERT OR IGNORE INTO devices (guard_id) VALUES ('guard-1')")
    home.query("UPDATE devices SET desired_preview_fps = ?", (RATE,))
    cameras = TestClient(home.app)
    camera = Camera(lambda picture: cameras.post(
        "/guards/guard-1/snapshot", content=picture, headers={"X-Guard-Token": "token-1"},
    ).raise_for_status().json()["preview_fps"])
    try:
        home.turn_on()
        phone = outside(poor=(0.04, 0.003, speed) if speed else None)
        phone.log_in()
        viewer = Viewer(phone.port, phone.context, phone.cookies, "guard-1")
        began = time.monotonic()
        shown = [each for each in viewer.watch(9) if each[0] > began + 3]
        found = summary(shown, 6)
        print(found)
        assert found["a_second"] >= least, found
        # A busy test computer adds some of this
        assert found["95%_s"] < 2.5, found
        [video] = home.app.state.live_videos.open.values()
        encoder = video.encoder
        # The page closes, and nothing says so
        assert wait_until(lambda: not home.app.state.live_videos.open, live.END_AFTER_S + 3)
        assert encoder.poll() is not None
    finally:
        camera.stop()


def test_several_videos_at_once_and_one_that_is_left(home, outside):
    content, path = store_recording(home, 3_000_000)
    home.turn_on()
    phone = outside()
    phone.log_in()
    line = http.client.HTTPSConnection("127.0.0.1", phone.port, context=phone.context, timeout=20)
    cookie = "; ".join(f"{name}={value}" for name, value in phone.cookies.items())
    line.request("GET", path, headers={"Cookie": cookie})
    line.getresponse().read(1000)
    line.sock.close()
    line.close()
    results = []
    watching = [threading.Thread(target=lambda: results.append(phone.request("GET", path))) for _ in range(4)]
    for each in watching:
        each.start()
    for each in watching:
        each.join(40)
    assert results == [(200, content)] * 4
    [open_line] = home.access.lines.values()
    assert wait_until(lambda: not open_line.streams, 5), "a stream stayed open"


def test_a_removed_phone_is_cut_off_within_a_second(home, outside):
    home.turn_on()
    phone = outside()
    phone.log_in()
    assert len(home.access.describe()["devices"]) == 1
    assert home.admin.delete(f"/me/paired-devices/{home.row}").status_code == 200
    began = time.monotonic()
    assert wait_until(lambda: not home.access.lines, 3)
    assert time.monotonic() - began < 1
    assert home.query("SELECT COUNT(*) FROM sessions WHERE channel = 'remote'") == [(0,)]
    assert home.query("SELECT COUNT(*) FROM trusted_devices WHERE token_hash LIKE 'remote:%'") == [(0,)]
    assert wait_until(lambda: not phone.phone.is_connected(), 5)


def test_turning_it_off_ends_everything_and_tells_the_admins(home, outside):
    home.turn_on()
    phone = outside()
    phone.log_in()
    assert home.switch(False).status_code == 200
    assert home.access.lines == {} and home.access.thread is None
    assert home.query("SELECT COUNT(*) FROM sessions WHERE channel = 'remote'") == [(0,)]
    assert home.programs[-1].wait(timeout=10) == 0
    assert wait_until(lambda: not phone.phone.is_connected(), 5)
    assert home.alerts()[-1] == "Video from outside off" and "Video from outside on" in home.alerts()
    assert home.ask("v=0") == {"to": pytest.approx(time.time() * 1000, abs=5000), "refused": "off"}


def test_a_service_that_dies_is_started_again(home, outside, monkeypatch):
    monkeypatch.setattr(remote, "START_PAUSES_S", (0.2,))
    monkeypatch.setattr(remote, "CHECK_EVERY_S", 0.1)
    home.turn_on()
    outside()
    home.programs[-1].kill()
    assert wait_until(lambda: not home.access.lines, 5)
    assert wait_until(lambda: len(home.programs) > 1 and home.access.describe()["state"] == "ready")
    # The phone asks again and gets a new line
    outside().log_in()


def test_what_is_no_offer_is_refused(home):
    home.turn_on()
    for offer in ("v=0", "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n", "x" * 7000):
        assert home.ask(offer)["refused"] == "not ready"
    assert wait_until(lambda: not home.access.lines, 5)
    # The service has survived that
    assert home.access.describe()["state"] == "ready" and len(home.programs) == 1


def test_a_phone_that_never_connects_leaves_nothing(home):
    from phone import Phone

    home.turn_on()
    phone = Phone()
    try:
        # The answer never reaches the phone
        assert "answer" in home.ask(phone.offer())
        assert home.access.lines
        assert wait_until(lambda: not home.access.lines, 30), "the line stayed open"
    finally:
        phone.close()


@pytest.fixture
def service():
    spec = importlib.util.spec_from_file_location("line_service", SERVICE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_addresses_outside_leave_the_home(service):
    lines = [
        "v=0", "c=IN IP4 192.168.1.50", "m=application 5000 UDP/DTLS/SCTP webrtc-datachannel",
        "a=candidate:1 1 udp 100 192.168.1.50 5000 typ host", "a=candidate:2 1 udp 100 100.100.1.2 5000 typ host",
        "a=candidate:3 1 udp 100 0f2c.local 5000 typ host", "a=candidate:4 1 tcp 100 8.8.4.4 9 typ host tcptype active",
        "a=candidate:5 1 udp 100 8.8.4.4 5000 typ srflx raddr 192.168.1.50 rport 5000 generation 0",
        "a=candidate:6 1 udp 100 fe80::1 5000 typ host", "a=candidate:7 1 udp 100 2606:4700::1111 5000 typ host",
    ]
    cleaned = service.clean("\r\n".join(lines) + "\r\n", local=False)
    assert "192.168" not in cleaned and "100.100" not in cleaned
    assert [line for line in cleaned.splitlines() if "candidate" in line] == [
        "a=candidate:5 1 udp 100 8.8.4.4 5000 typ srflx raddr 0.0.0.0 rport 0",
        "a=candidate:7 1 udp 100 2606:4700::1111 5000 typ host",
    ]


def test_the_ticket_is_never_the_same():
    device = remote.Device(1, "id", "key", "name", 1, "admin")
    tickets = {remote.Line(number, device).ticket for number in range(100)}
    assert len(tickets) == 100 and all(len(base64.urlsafe_b64decode(ticket + "=")) == 32 for ticket in tickets)
