"""
The setup of the introducer from the viewer, on the server's side: the page, the messages of the separate service, and
the way from an update of the server to the introducer. The service itself has its tests in test_introducer_service.py and
introducer/test/service.test.js. One test here lets the real program talk to the real server.
"""
import json
import shutil
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from app import introducer_build, introducer_setup, outside
from app.main import create_app
from test_pairing import ADMIN, Introducer, log_in
from test_second_factor import add_viewer, viewer_client

pytestmark = pytest.mark.needs_package("cryptography")
INTRODUCER = Path(__file__).resolve().parents[2] / "introducer"
HOST = "introducer-0123456789abcdef0123.example.workers.dev"
OTHER_HOST = "introducer-ffffffffffffffffffff.example.workers.dev"
SETUP = "/admin/outside/setup"


@pytest.fixture(autouse=True)
def no_introducer_is_reached(monkeypatch):
    monkeypatch.setattr(outside.OutsideConnection, "talk", lambda self, host: (_ for _ in ()).throw(OSError()))


@pytest.fixture
def clock(monkeypatch):
    real, moved = time.time, {"by": 0.0}
    monkeypatch.setattr(time, "time", lambda: real() + moved["by"])
    return lambda seconds: moved.update(by=moved["by"] + seconds)


@pytest.fixture
def codes():
    return []


@pytest.fixture
def pushed():
    return []


def build(data_dir, **options):
    app = create_app(data_dir=data_dir, admin_password=ADMIN, admins_need_second_factor=False, **options)
    app.state.database = data_dir / "onlyguarder.sqlite3"
    return app


@pytest.fixture
def app(tmp_path, codes, pushed):
    return build(
        tmp_path, introducer_starter=codes.append, update_starter=lambda: None,
        notify=lambda title, message: pushed.append((title, message)),
    )


@pytest.fixture
def admin(app):
    return log_in(app)


class Service:
    """Plays the program in the separate service."""

    def __init__(self, app, code, address="127.0.0.1"):
        self.client = TestClient(app, client=(address, 50000))
        self.begun = self.client.post("/outside/begin", json={"code": code})
        self.ticket = self.begun.json().get("ticket")

    def ask(self, step, **more):
        return self.client.post("/outside/progress", json={"ticket": self.ticket, "step": step, **more})

    def tell(self, step, **more):
        reply = self.ask(step, **more)
        assert reply.status_code == 200, reply.text
        return reply.json()

    def finish(self, host=HOST):
        return self.client.post("/outside/finish", json={"ticket": self.ticket, "host": host}).status_code


@pytest.fixture
def service(app, admin, codes):
    assert admin.post(SETUP).status_code == 202
    service = Service(app, codes[-1])
    assert service.begun.status_code == 200
    return service


def shown(admin):
    return admin.get("/admin/outside").json()["setup"]


def save_host(app, host=HOST):
    with closing(sqlite3.connect(app.state.database)) as db, db:
        outside.save_host(db, host)


def soon(seconds=300):
    return int(time.time()) + seconds


# The way of a setup


def test_a_whole_setup(app, admin, service, pushed, codes):
    assert service.begun.json()["host"] is None and len(codes) == 1
    assert shown(admin)["step"] == "starting"
    assert service.tell("preparing") == {}
    assert service.tell("code", code="AkharHH9", ends_at=soon()) == {}
    page = shown(admin)
    assert (page["step"], page["code"], page["by"], page["is_running"]) == ("code", "AkharHH9", "admin", True)
    assert 290 <= page["seconds_left"] <= 300 and "ends_at" not in page
    assert service.tell("installing") == {} and "code" not in shown(admin)
    assert service.finish() == 200
    assert admin.get("/admin/outside").json()["host"] == HOST
    # The setup goes on after the address was saved, until the login is gone
    assert service.tell("logging_out") == {} and shown(admin)["is_running"]
    service.tell("done", logged_out=True)
    page = shown(admin)
    assert (page["step"], page["logged_out"], page["result"], page["is_running"]) == ("done", True, "new", False)
    assert pushed == [("Outside connection set up", "Your home now has an introducer at Cloudflare. Done by admin.")]
    # The end is the end
    assert service.ask("installing").status_code == 401 and service.finish() == 401


@pytest.mark.parametrize("host, result, title", [(HOST, "updated", "Introducer updated"), (OTHER_HOST, "moved", "Introducer changed")])
def test_all_admins_hear_of_an_update_and_of_another_address(app, admin, codes, pushed, host, result, title):
    save_host(app)
    # Also in Home mode, so nobody can do it unnoticed
    admin.put("/admin/alerts-mode", json={"mode": "home"})
    admin.post(SETUP)
    service = Service(app, codes[-1])
    assert service.begun.json()["host"] == HOST
    # The answer to the first one can get lost
    assert [service.finish(host), service.finish(host), service.finish("a.b.workers.dev")] == [200, 200, 401]
    assert [title for title, _ in pushed] == [title] and shown(admin)["result"] == result


def test_the_way_from_a_computer_tells_the_admins_too(app, admin, pushed):
    code = admin.post("/admin/outside/code").json()["code"]
    # From another computer, which has no address of this one
    tool = Service(app, code, address="192.168.1.20")
    assert tool.begun.status_code == 200 and shown(admin) is None
    assert tool.ask("preparing").status_code == 401
    assert tool.finish() == 200 and [title for title, _ in pushed] == ["Outside connection set up"]


def test_a_failed_alert_does_not_fail_the_setup(app, admin, service, monkeypatch):
    monkeypatch.setattr(app.state.introducer_setup, "note_change", lambda *_: (_ for _ in ()).throw(sqlite3.OperationalError("busy")))
    assert service.finish() == 200 and admin.get("/admin/outside").json()["host"] == HOST


# Questions to the person


def test_an_answer_goes_to_the_question_that_was_shown(admin, service):
    def answer(step, **more):
        return admin.post(f"{SETUP}/answer", json={"step": step, **more}).status_code

    assert answer("code_ended") == 409
    assert service.tell("code_ended", refused=True) == {} and shown(admin)["refused"] is True
    assert answer("no_name") == 409 and answer("code_ended") == 200 and shown(admin)["is_answered"]
    # It is repeated until the service has gone on, because an answer can get lost
    assert service.tell("code_ended", refused=True) == service.tell("code_ended", refused=True) == {"again": True}
    assert service.tell("preparing") == {} and not shown(admin)["is_answered"]
    # The next code that runs out is a new question
    assert service.tell("code_ended", refused=False) == {}

    service.tell("accounts", names=["First", "Second"])
    assert [answer("accounts"), answer("accounts", account=2), answer("accounts", account=-1)] == [400, 400, 400]
    assert answer("accounts", account=1) == 200 and service.tell("accounts", names=["First", "Second"]) == {"account": 1}
    for step, reply in (("other_account", {"go_on": True}), ("no_name", {"again": True})):
        assert service.tell(step) == {} and answer(step) == 200 and service.tell(step) == reply
    service.tell("installing")
    assert answer("installing") == 400


def test_stop_ends_the_setup(app, admin, service, codes):
    service.tell("preparing")
    assert admin.delete(SETUP).status_code == 200 and shown(admin)["is_stopping"]
    assert service.tell("preparing") == {"stop": True}
    service.tell("logging_out")
    service.tell("failed", logged_out=True, reason="stopped")
    assert (shown(admin)["step"], shown(admin)["reason"], shown(admin)["is_running"]) == ("failed", "stopped", False)
    assert admin.delete(SETUP).status_code == 409

    # Before the service has begun, its code is taken back
    assert admin.post(SETUP).status_code == 202 and admin.delete(SETUP).status_code == 200
    assert Service(app, codes[-1]).begun.status_code == 401 and shown(admin)["reason"] == "stopped"


def test_a_stop_after_the_upload_comes_too_late(admin, service):
    service.tell("installing")
    service.finish()
    admin.delete(SETUP)
    assert service.tell("installing") == {}
    # Whatever the program says at the end, the introducer is there
    service.tell("failed", logged_out=False, reason="interrupted")
    assert (shown(admin)["step"], shown(admin)["logged_out"], "reason" in shown(admin)) == ("done", False, False)


# What the server does not trust


def test_unknown_steps_are_refused_and_change_nothing(admin, service):
    right = {"step": "code", "code": "AkharHH9", "ends_at": soon()}
    wrong = [
        {}, {"step": None}, {"step": ["preparing"]}, {"step": "unknown"}, {"step": "starting"}, {"step": "preparing", "code": "AkharHH9"},
        {"step": "code"}, {"step": "code", "code": "AkharHH9"}, {**right, "code": "https://a.b"}, {**right, "code": "AkharHH9\n"},
        {**right, "code": 12345678}, {**right, "ends_at": True}, {**right, "ends_at": 10**12}, {**right, "ends_at": 0},
        {**right, "link": "https://x"}, {"step": "code_ended", "refused": "yes"}, {"step": "accounts", "names": "First"},
        {"step": "accounts", "names": ["One"]}, {"step": "accounts", "names": ["First", 2]}, {"step": "accounts", "names": ["x"] * 201},
        {"step": "done"}, {"step": "done", "logged_out": 1}, {"step": "failed", "logged_out": True, "reason": "<b>"},
        {"step": "failed", "logged_out": True, "reason": ["tools"]},
    ]
    service.tell("preparing")
    for message in wrong:
        reply = service.client.post("/outside/progress", json={"ticket": service.ticket, **message})
        assert reply.status_code == 400 and shown(admin)["step"] == "preparing", message
    assert service.client.post("/outside/progress", json={"ticket": service.ticket, **right}).status_code == 200


def test_names_of_accounts_are_harmless_text(admin, service):
    names = ["Fir\u202est\n", "\ud83d", "x" * 300, "", "<b>Ä 家</b>"]
    # The way in which JSON writes half a character, which no text can hold
    content = json.dumps({"ticket": service.ticket, "step": "accounts", "names": names})
    assert service.client.post("/outside/progress", content=content, headers={"Content-Type": "application/json"}).status_code == 200
    assert shown(admin)["names"] == ["Fir st", "Account without a name", "x" * 100, "Account without a name", "<b>Ä 家</b>"]


def test_only_an_address_at_cloudflare_is_saved(tmp_path, codes):
    # Without the exception for tests
    app = build(tmp_path, introducer_starter=codes.append)
    admin = log_in(app)
    admin.post(SETUP)
    service = Service(app, codes[-1])
    assert service.finish("example.net") == service.finish("127.0.0.1:8000") == 400 and service.finish() == 200


def test_only_this_computer_speaks_for_the_service(app, admin, codes):
    admin.post(SETUP)
    assert Service(app, codes[-1], address="192.168.1.20").begun.status_code == 401
    service = Service(app, codes[-1])
    away = Service(app, "wrong", address="192.168.1.20")
    away.ticket = service.ticket
    assert away.ask("preparing").status_code == 401 and away.finish() == 401
    assert service.tell("preparing") == {}
    for ticket in ("", None, "wrong", 5, "ä"):
        service.ticket = ticket
        assert service.ask("preparing").status_code == 401


def test_who_may_start_answer_and_stop(app, admin, codes, clock):
    add_viewer(admin)
    for client, status in ((TestClient(app), 401), (viewer_client(app), 403)):
        assert client.post(SETUP).status_code == client.delete(SETUP).status_code == status
        assert client.post(f"{SETUP}/answer", json={"step": "no_name"}).status_code == status
    clock(10 * 60)
    assert admin.post(SETUP).status_code == 428 and codes == []


# One at a time


def test_only_one_setup_runs_at_a_time(app, admin, service, codes):
    assert admin.post(SETUP).status_code == admin.post("/admin/outside/code").status_code == admin.delete("/admin/outside").status_code == 409
    assert len(codes) == 1 and service.tell("preparing") == {}
    service.tell("failed", logged_out=True, reason="tools")
    assert admin.post(SETUP).status_code == 202 and len(codes) == 2
    # The older ticket has no effect on the new one
    assert service.ask("preparing").status_code == 401


def test_a_setup_and_an_update_refuse_each_other(app, admin, codes):
    admin.post(SETUP)
    reply = admin.post("/admin/update")
    assert reply.status_code == 409 and "setup of the introducer" in reply.json()["detail"]
    assert admin.get("/admin/update").json()["state"] == "idle"
    admin.delete(SETUP)
    assert admin.post("/admin/update").status_code == 202
    reply = admin.post(SETUP)
    assert reply.status_code == 409 and "updated" in reply.json()["detail"] and len(codes) == 1


def test_a_silent_service_has_ended(app, admin, service, codes, clock):
    service.tell("preparing")
    clock(110)
    service.tell("preparing")
    clock(110)
    assert shown(admin)["is_running"]
    clock(20)
    page = shown(admin)
    # There may still be a login
    assert (page["step"], page["reason"], page["logged_out"], page["is_running"]) == ("failed", "silent", False, False)
    assert service.ask("preparing").status_code == 401 and service.finish() == 401

    admin.post("/me/check", json={"password": ADMIN})
    assert admin.post(SETUP).status_code == 202
    clock(121)
    assert (shown(admin)["reason"], shown(admin)["logged_out"]) == ("silent", True)
    clock(3601)
    assert shown(admin) is None


def test_silence_after_the_address_is_a_success(admin, service, clock):
    service.finish()
    clock(121)
    assert (shown(admin)["step"], shown(admin)["logged_out"], shown(admin)["result"]) == ("done", False, "new")


# Starting the service


def test_without_the_service_only_the_way_from_a_computer_is_left(tmp_path):
    admin = log_in(build(tmp_path))
    assert admin.get("/admin/outside").json()["can_set_up"] is False
    assert admin.post(SETUP).status_code == 409 and admin.post("/admin/outside/code").status_code == 200


def test_the_code_is_written_for_systemd_and_only_one_command_is_run(tmp_path, monkeypatch):
    from app import main

    data = tmp_path / "data"
    unit, code = tmp_path / "unit", tmp_path / "data-introducer" / "code"
    code.parent.mkdir()
    code.write_text("")
    unit.write_text("")
    monkeypatch.setattr(main, "INTRODUCER_UNIT_FILE", unit)
    ran = []
    monkeypatch.setattr(main.subprocess, "run", lambda command, **_: ran.append((command, code.read_text())))
    app = build(data)
    admin = log_in(app)
    assert admin.get("/admin/outside").json()["can_set_up"] is True and admin.post(SETUP).status_code == 202
    [(command, written)] = ran
    script = (Path(__file__).resolve().parents[1] / "introducer-service.sh").read_text(encoding="utf-8")
    assert " ".join(command) == "sudo -n /usr/bin/systemctl start --no-block onlyguarder-introducer.service"
    assert "NOPASSWD: /usr/bin/systemctl start --no-block $NAME.service" in script and 'CODE_DIR="${DATA_DIR%/}-introducer"' in script
    assert Service(app, written.strip()).begun.status_code == 200


def test_a_service_that_cannot_start_leaves_nothing_running(tmp_path):
    def broken(code):
        raise subprocess.CalledProcessError(1, "sudo")

    admin = log_in(build(tmp_path, introducer_starter=broken))
    assert admin.post(SETUP).status_code == 500 and shown(admin) is None
    assert admin.post("/admin/outside/code").status_code == 200


# From an update of the server to the introducer


def needs_update(admin):
    return admin.get("/admin/outside").json()["needs_update"]


def test_an_introducer_from_other_code_is_noticed(app, admin):
    assert not needs_update(admin)
    introducer = Introducer(app, version=4)
    assert introducer.outside.build == introducer_build.of_folder(INTRODUCER) and not needs_update(admin)
    # None is one from before the checksum
    for build in ("0" * 16, None):
        introducer.outside.build = build
        assert needs_update(admin)
    introducer.outside.connection = None
    assert not needs_update(admin)


def test_a_waiting_approval_is_told_once(app, admin, pushed, clock, monkeypatch):
    setup, introducer = app.state.introducer_setup, Introducer(app, version=4)

    def minutes(count):
        for _ in range(count * 2):
            clock(30)
            setup.look()

    minutes(10)
    introducer.outside.build = None
    # Time for the page that has started the update
    minutes(4)
    assert pushed == []
    minutes(10)
    assert [title for title, _ in pushed] == ["The introducer needs an update"] and "Update introducer" in pushed[0][1]
    # Not again after a restart, but for the next version of the introducer
    setup.behind_since = None
    minutes(10)
    assert len(pushed) == 1
    monkeypatch.setattr(setup, "build", "1" * 16)
    minutes(10)
    assert len(pushed) == 2


def test_nothing_is_told_while_the_page_goes_on(app, admin, codes, pushed, clock):
    setup, introducer = app.state.introducer_setup, Introducer(app, version=4)
    introducer.outside.build = None
    admin.post(SETUP)
    service = Service(app, codes[-1])
    for _ in range(20):
        clock(30)
        service.tell("code", code="AkharHH9", ends_at=soon())
        setup.look()
    service.finish()
    service.tell("done", logged_out=True)
    # Cloudflare can run the old code for a moment longer, which is no reason to ask again
    assert not needs_update(admin)
    setup.look()
    assert [title for title, _ in pushed] == ["Outside connection set up"]
    clock(121)
    assert needs_update(admin)


# The real program with the real server. Only Cloudflare's tool is played


@pytest.fixture
def address(app, monkeypatch):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", ws="none"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=20)


# The package of a release has no introducer/test, and homes run these tests from it, some of them with Node.js
@pytest.mark.skipif(
    shutil.which("node") is None or not (INTRODUCER / "test" / "fake-cloudflare.js").exists(),
    reason="Node.js or the played Cloudflare is missing",
)
def test_the_real_program_and_this_server_understand_each_other(app, admin, codes, address, tmp_path):
    folder = tmp_path / "login"
    folder.mkdir()
    program = f"""
        import {{ Service }} from {json.dumps((INTRODUCER / "service.js").as_uri())};
        import {{ fakeCloudflare, TEXTS }} from {json.dumps((INTRODUCER / "test" / "fake-cloudflare.js").as_uri())};
        const folder = {json.dumps(str(folder))};
        const many = {{ text: TEXTS.many([["First", "1".repeat(32)], ["Second", "2".repeat(32)]]), fails: true }};
        const {{ program }} = fakeCloudflare(folder, {{
          login: [{{ text: TEXTS.code + TEXTS.expired, fails: true }}, {{ text: TEXTS.code, logsIn: true, waitMs: 300 }}],
          deployments: [many], deploy: [{{ text: TEXTS.noName, fails: true }}, {{}}],
        }});
        const service = () => new Service({{ folder, program, toldEveryMs: 30 }});
        await service().run();
        await service().logOut();
        process.exit(0);
    """
    assert admin.post(SETUP).status_code == 202
    begun = Service(app, codes[-1]).begun.json()
    (folder / "setup.json").write_text(json.dumps({**begun, "server": address}))
    process = subprocess.Popen(["node", "--input-type=module", "-e", program], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    seen, answers = [], {"code_ended": {}, "accounts": {"account": 1}, "no_name": {}}
    ends = time.monotonic() + 60
    while (page := shown(admin))["is_running"] and time.monotonic() < ends:
        if page["step"] not in seen[-1:]:
            seen.append(page["step"])
        if page["step"] in answers and not page["is_answered"]:
            admin.post(f"{SETUP}/answer", json={"step": page["step"], **answers[page["step"]]})
        time.sleep(0.01)
    process.kill()
    said = process.communicate()[0]
    assert (page["step"], page.get("logged_out"), page["result"]) == ("done", True, "new"), said
    assert [step for step in seen if step in answers] == ["code_ended", "accounts", "no_name"] and "code" in seen
    assert admin.get("/admin/outside").json()["host"].endswith(".example.workers.dev")


def test_the_steps_are_those_that_the_service_describes():
    text = (INTRODUCER / "service.js").read_text(encoding="utf-8")
    table = [line[3:].split()[0] for line in text.split("//   step ")[1].split("\n//\n")[0].splitlines()[1:]]
    assert table == list(introducer_setup.STEPS)
    reasons = text.split("REASONS = [")[1].split("]")[0]
    assert tuple(word.strip(' "') for word in reasons.split(",")) == introducer_setup.REASONS
