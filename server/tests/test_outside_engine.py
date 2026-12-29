"""
The connection against the real introducer code in Cloudflare's local engine, and the real setup tool.
They need Node.js and the packages of introducer/, which the home server does not have. CI sets
ONLYGUARDER_REQUIRE_INTRODUCER, and there a skip is a failure.
"""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from app import alerts, introducer_build, keys, outside, pairing
from app.main import create_app
from pairing_helpers import NewDevice, log_in_with_code

INTRODUCER = Path(__file__).resolve().parents[2] / "introducer"
ADMIN = "correct-horse-battery"
pytestmark = pytest.mark.needs_package("cryptography", "websockets")


@pytest.fixture(autouse=True)
def needs_the_introducer():
    if shutil.which("node") is None or not (INTRODUCER / "node_modules" / "miniflare").exists():
        reason = "Node.js or the packages of introducer/ are not installed"
        if os.environ.get("ONLYGUARDER_REQUIRE_INTRODUCER") == "1":
            pytest.fail(reason, pytrace=False)
        pytest.skip(reason)


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(outside, "ALIVE_EVERY_S", 0.2)
    monkeypatch.setattr(outside, "CHANGE_CHECK_S", 0.05)
    monkeypatch.setattr(outside, "PAUSES_S", (0.2,))
    return monkeypatch


@pytest.fixture
def start(tmp_path):
    apps = []

    def build():
        apps.append(create_app(
            data_dir=tmp_path / "data", admin_password=ADMIN, admins_need_second_factor=False, local_introducer=True,
        ))
        return apps[-1]

    yield build
    for app in apps:
        app.state.outside_connection.stop()


@pytest.fixture
def run_introducer(tmp_path):
    running = []

    def run(public_key, port, *more):
        process = subprocess.Popen(
            ["node", str(INTRODUCER / "test" / "local.js"), public_key, str(tmp_path / "introducer"), str(port), *map(str, more)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )
        running.append(process)
        assert process.stdout.readline().strip() == f"127.0.0.1:{port}"
        return process

    yield run
    for process in running:
        stop_introducer(process)


def stop_introducer(process):
    if process.poll() is None:
        process.stdin.close()
        process.wait(timeout=20)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def log_in(app):
    client = TestClient(app)
    assert client.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200
    return client


def begin(client):
    code = client.post("/admin/outside/code").json()["code"]
    return client.post("/outside/begin", json={"code": code}).json()


def eventually(check, seconds=20):
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if check():
            return
        time.sleep(0.05)
    pytest.fail("it did not happen in time")


def shown(client):
    return client.get("/admin/outside").json()


def test_it_connects_and_comes_back_after_a_restart_of_either_side(start, quick, run_introducer):
    app, port = start(), free_port()
    client = log_in(app)
    setup = begin(client)
    process = run_introducer(setup["public_key"], port)
    assert client.post("/outside/finish", json={"ticket": setup["ticket"], "host": f"127.0.0.1:{port}"}).status_code == 200
    eventually(lambda: shown(client)["state"] == "connected")
    # It stays connected while signs of life are answered
    since = shown(client)["since"]
    time.sleep(1)
    # Every sign of life brings the introducer's own count
    cloud = client.get("/admin/cloud-limits").json()
    assert cloud["today"]["rows_written"] >= 5 and cloud["today"]["requests"] >= 4
    assert time.time() - cloud["reported_at"] < 5
    found = shown(client)
    assert (found["state"], found["host"], found["since"], found["reason"], found["is_old"]) == ("connected", f"127.0.0.1:{port}", since, None, False)

    stop_introducer(process)
    eventually(lambda: shown(client)["state"] == "broken")
    run_introducer(setup["public_key"], port)
    eventually(lambda: shown(client)["state"] == "connected")

    app.state.outside_connection.stop()
    client = log_in(start())
    eventually(lambda: shown(client)["state"] == "connected")


def test_a_server_with_another_key_or_a_wrong_clock(start, quick, run_introducer, monkeypatch, tmp_path):
    client, port = log_in(start()), free_port()
    setup = begin(client)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        stranger = keys.server_key(db)
    process = run_introducer(keys.public_key_text(stranger), port)
    client.post("/outside/finish", json={"ticket": setup["ticket"], "host": f"127.0.0.1:{port}"})
    eventually(lambda: shown(client)["state"] == "broken")
    assert "Run the setup again" in shown(client)["reason"]
    stop_introducer(process)

    # An hour ahead: the right time comes with the first refusal. After that the clock is set right
    real = time.time
    monkeypatch.setattr(outside.time, "time", lambda: real() + 3600)
    run_introducer(setup["public_key"], port)
    eventually(lambda: shown(client)["state"] == "connected")


def test_a_time_used_before_a_restart_is_followed_by_a_later_one(start, quick, run_introducer, monkeypatch):
    app, port = start(), free_port()
    client = log_in(app)
    setup = begin(client)
    run_introducer(setup["public_key"], port)
    # Four minutes ahead is still accepted. The restarted server has the right time, which is now too old
    real = time.time
    monkeypatch.setattr(outside.time, "time", lambda: real() + 240)
    client.post("/outside/finish", json={"ticket": setup["ticket"], "host": f"127.0.0.1:{port}"})
    eventually(lambda: shown(client)["state"] == "connected")
    app.state.outside_connection.stop()
    monkeypatch.setattr(outside.time, "time", real)
    monkeypatch.setattr(outside, "PAUSES_S", (3600,))
    client = log_in(start())
    eventually(lambda: shown(client)["state"] == "connected")


def test_a_second_server_with_the_same_key_is_noticed(start, quick, run_introducer, monkeypatch):
    app, port = start(), free_port()
    client = log_in(app)
    setup = begin(client)
    run_introducer(setup["public_key"], port)
    client.post("/outside/finish", json={"ticket": setup["ticket"], "host": f"127.0.0.1:{port}"})
    eventually(lambda: shown(client)["state"] == "connected")
    monkeypatch.setattr(outside, "PAUSES_S", (0.2, 3600))
    copy = log_in(start())
    eventually(lambda: "Another server" in (shown(client)["reason"] or ""))
    eventually(lambda: shown(copy)["state"] == "connected")
    time.sleep(1)
    assert [shown(client)["state"], shown(copy)["state"]] == ["broken", "connected"]


def test_the_setup_tool_and_the_server_understand_each_other(start, monkeypatch, tmp_path):
    # The address in this test does not exist, and nothing may look for it
    monkeypatch.setattr(outside.OutsideConnection, "talk", lambda self, host: (_ for _ in ()).throw(OSError()))
    app, port = start(), free_port()
    client = log_in(app)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, ws="none", log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    eventually(lambda: server.started)
    try:
        hosts = []
        for turn in ("first", "again"):
            folder = tmp_path / turn
            folder.mkdir()
            code = client.post("/admin/outside/code").json()["code"]
            result = subprocess.run(
                ["node", str(INTRODUCER / "test" / "answer-setup.js"), str(folder), f"http://127.0.0.1:{port}", code],
                capture_output=True, text=True, timeout=60,
            )
            assert result.returncode == 0, result.stderr
            login, deploy, logout = json.loads(result.stdout)
            with closing(sqlite3.connect(tmp_path / "data" / "onlyguarder.sqlite3")) as db:
                assert "SERVER_PUBLIC_KEY:" + keys.public_key_text(keys.server_key(db)) in deploy
            assert f"BUILD:{introducer_build.of_folder(INTRODUCER)}" in deploy
            hosts.append(shown(client)["host"])
            assert hosts[-1].startswith(deploy[deploy.index("--name") + 1] + ".")
        assert hosts[0] == hosts[1]
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_a_device_is_paired_connects_and_is_removed(start, quick, run_introducer, tmp_path):
    from websockets.sync.client import connect

    app, port, database = start(), free_port(), tmp_path / "data" / "onlyguarder.sqlite3"
    client = log_in_with_code(app, database, "admin", ADMIN)
    setup = begin(client)
    process = run_introducer(setup["public_key"], port)
    address = f"127.0.0.1:{port}"
    client.post("/outside/finish", json={"ticket": setup["ticket"], "host": address})
    eventually(lambda: client.post("/admin/pairings").status_code == 200)
    code = client.post("/admin/pairings").json()
    state = lambda: client.get(f"/admin/pairings/{code['id']}").json()["state"]

    device = NewDevice(code["link"])
    pairing_line, waiting = ask_with_code(address, device)
    with pairing_line:
        assert device.read("waiting", waiting["data"], setup["public_key"]) == {"key": setup["public_key"]}
        eventually(lambda: state() == "asked")
        # Somebody else with the same code
        with connect(f"ws://{address}/device?pairing={device.shared.number}") as late:
            assert json.loads(late.recv(10)) == {"type": "refused", "error": "code used"}
        added = client.post(f"/admin/pairings/{code['id']}/add").json()
        told = device.read("result", json.loads(pairing_line.recv(10))["data"], setup["public_key"])

    # The new device is let in at once, and home learns when it was there
    with connect(f"ws://{address}{device.path(address, told['id'])}") as line:
        assert json.loads(line.recv(10)) == {"type": "home", "silent": False, "since": None}
        eventually(lambda: client.get("/me/paired-devices").json()[0]["last_seen_at"] is not None)
        # The device stays connected while home connects again
        app.state.outside_connection.address_changed()
        line.send("ping")
        assert line.recv(10) == "pong"

        # Removed while the introducer is away. The next connection tells it
        app.state.outside_connection.stop()
        client = log_in_with_code(start(), database, "admin", ADMIN)
        eventually(lambda: shown(client)["state"] == "connected")
    eventually(lambda: client.post("/admin/pairings").status_code == 200)
    unused = client.post("/admin/pairings").json()
    stop_introducer(process)
    eventually(lambda: shown(client)["state"] == "broken")
    assert client.get(f"/admin/pairings/{unused['id']}").json()["state"] == "lost"
    assert client.delete(f"/me/paired-devices/{added['id']}").status_code == 200
    run_introducer(setup["public_key"], port)
    eventually(lambda: client.post("/admin/pairings").status_code == 200)
    with connect(f"ws://{address}{device.path(address, told['id'])}") as line:
        assert json.loads(line.recv(10)) == {"type": "refused", "error": "unknown"}


def ask_with_code(address, device):
    """
    Home does not wait until the introducer has heard of a new code. A person needs seconds to scan it, but this
    device can be there earlier than the code.
    """
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect

    ends = time.monotonic() + 15
    while time.monotonic() < ends:
        line = connect(f"ws://{address}/device?pairing={device.shared.number}")
        try:
            line.send(json.dumps({"type": "pairing", "data": device.request()}))
        except ConnectionClosed:
            pass
        answer = json.loads(line.recv(10))
        if answer != {"type": "refused", "error": "code unknown"}:
            return line, answer
        line.close()
        time.sleep(0.05)
    pytest.fail("the introducer never heard of the code")


def pair(client, address, setup):
    eventually(lambda: client.post("/admin/pairings").status_code == 200)
    code = client.post("/admin/pairings").json()
    device = NewDevice(code["link"])
    line, _ = ask_with_code(address, device)
    with line:
        eventually(lambda: client.get(f"/admin/pairings/{code['id']}").json()["state"] == "asked")
        client.post(f"/admin/pairings/{code['id']}/add")
        return device, device.read("result", json.loads(line.recv(10))["data"], setup["public_key"])["id"]


def sayer(line, device, id):
    def say(name, **body):
        signed = alerts.sign(device.private_key, name, id, {"time": time.time_ns() // 1_000_000, **body})
        line.send(json.dumps({"type": "to_home", "data": json.dumps({"name": name, **signed})}))

    return say


PUSH_ADDRESS = f"{alerts.PUSH_SERVICE}/fcm/send/{'x' * 40}"


def test_a_phone_turns_alerts_on_and_confirms_one(start, quick, run_introducer, tmp_path, monkeypatch):
    from websockets.sync.client import connect

    sent = []
    monkeypatch.setattr(alerts, "encrypt", lambda text, key, secret: text)
    monkeypatch.setattr(alerts, "post", lambda address, headers, body: sent.append(json.loads(json.loads(body)["body"])) or 201)
    app, port, database = start(), free_port(), tmp_path / "data" / "onlyguarder.sqlite3"
    client = log_in_with_code(app, database, "admin", ADMIN)
    setup = begin(client)
    run_introducer(setup["public_key"], port)
    address = f"127.0.0.1:{port}"
    client.post("/outside/finish", json={"ticket": setup["ticket"], "host": address})
    device, id = pair(client, address, setup)

    with connect(f"ws://{address}{device.path(address, id)}") as line:
        assert json.loads(line.recv(10))["type"] == "home"

        say = sayer(line, device, id)

        def hear():
            message = json.loads(line.recv(10))
            assert message["type"] == "from_home"
            answer = json.loads(message["data"])
            pairing.check_signature(setup["public_key"], answer["signature"], alerts.signed_text(answer["name"], id, answer["body"]))
            return answer["name"], json.loads(answer["body"])

        say("ask")
        name, info = hear()
        assert (name, info["wanted"], info["on"]) == ("info", True, False)
        say("on", address=PUSH_ADDRESS, key=device.key, secret="BTBZMqHH6r4Tts7J_aSIgg")
        assert [hear(), hear()] == [("saved", {}), ("tested", {"result": "accepted"})]
        app.state.phone_alerts.submit("Motion: Hall", "Motion at 12:00")
        assert len(app.state.phone_alerts.waiting) >= 1 and sent[-1]["title"] == "Motion: Hall"
        say("shown", ids=[sent[-1]["id"]])
        eventually(lambda: all(entry[2].title != "Motion: Hall" for entry in app.state.phone_alerts.waiting.values()))
        assert client.get("/me/paired-devices").json()[0]["alerts"]["confirmed_at"]


def test_a_silent_home_sets_off_the_alarm_and_comes_back(start, quick, run_introducer, tmp_path, monkeypatch):
    from websockets.sync.client import connect

    monkeypatch.setattr(alerts, "encrypt", lambda text, key, secret: text)
    monkeypatch.setattr(alerts, "post", lambda address, headers, body: 201)
    app, port, database = start(), free_port(), tmp_path / "data" / "onlyguarder.sqlite3"
    client = log_in_with_code(app, database, "admin", ADMIN)
    setup = begin(client)
    file = tmp_path / "sent"
    file.touch()
    run_introducer(setup["public_key"], port, "test/fast.js", file)
    address = f"127.0.0.1:{port}"
    client.post("/outside/finish", json={"ticket": setup["ticket"], "host": address})
    device, id = pair(client, address, setup)

    def sent():
        lines = [json.loads(line) for line in file.read_text().splitlines()]
        assert all(line["address"] == PUSH_ADDRESS and line["authorization"].startswith("vapid t=") for line in lines)
        return [json.loads(json.loads(pairing.from_text(line["body"]))["body"]) for line in lines]

    offline = lambda: client.get("/admin/offline-alarm").json()
    with connect(f"ws://{address}{device.path(address, id)}") as line:
        def hear(kind):
            while (message := json.loads(line.recv(10)))["type"] != kind:
                pass
            return message

        say = sayer(line, device, id)
        say("ask", alarm=True)
        say("on", address=PUSH_ADDRESS, key=device.key, secret="BTBZMqHH6r4Tts7J_aSIgg")
        eventually(lambda: offline()["state"] == "watching" and offline()["watched"] == 1)

        assert client.post("/admin/offline-alarm/test").status_code == 200
        eventually(lambda: offline()["phones"][0]["test"]["result"] == "accepted")
        assert [message["kind"] for message in sent()] == ["try"]
        say("shown", ids=[sent()[0]["id"]])
        eventually(lambda: offline()["phones"][0]["test"]["confirmed_at"])

        app.state.outside_connection.stop()
        while not (home := hear("home")).get("alarm"):
            pass
        assert home["silent"] is True and home["since"] <= time.time() * 1000
        eventually(lambda: [message["kind"] for message in sent()] == ["try", "silent"])
        line.send(json.dumps({"type": "alarm_shown"}))
        time.sleep(0.3)

        client = log_in_with_code(start(), database, "admin", ADMIN)
        eventually(lambda: offline()["silences"])
        [silence] = offline()["silences"]
        assert silence["sent"] and silence["confirmed"] and silence["since"] * 1000 == home["since"]
        eventually(lambda: offline()["state"] == "watching")
        with closing(sqlite3.connect(database)) as db:
            assert db.execute("SELECT COUNT(*) FROM notifications WHERE title LIKE '%home is back%' OR message LIKE '%home is back%'").fetchone()[0] == 1

        # Home that says goodbye is not silent
        assert client.delete("/admin/outside").json()["alarm_stays"] is False
        time.sleep(4)
        assert len(sent()) == 2


def test_an_older_introducer_says_that_the_setup_is_needed(start, quick, run_introducer, monkeypatch, tmp_path):
    client, port = log_in_with_code(start(), tmp_path / "data" / "onlyguarder.sqlite3", "admin", ADMIN), free_port()
    setup = begin(client)
    run_introducer(setup["public_key"], port)
    # As if this server came from a later time
    monkeypatch.setattr(outside, "DEVICES_VERSION", outside.ALARM_VERSION + 1)
    client.post("/outside/finish", json={"ticket": setup["ticket"], "host": f"127.0.0.1:{port}"})
    eventually(lambda: "Run the setup" in client.post("/admin/pairings").json()["detail"])
    assert shown(client)["state"] == "connected"
