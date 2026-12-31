import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import CODE_ALPHABET, create_app
from app.recover import recover

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"
NEW = "brand-new-password"
SCRIPT = Path(__file__).resolve().parents[1] / "recover.sh"
CODE = re.compile(rf"(?:[{CODE_ALPHABET}]{{4}}-){{3}}[{CODE_ALPHABET}]{{4}}")


@pytest.fixture
def app(tmp_path):
    return create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)


def log_in(client, password=ADMIN, username="admin"):
    return client.post("/login", json={"username": username, "password": password})


def signed_in(app, password=ADMIN, username="admin"):
    client = TestClient(app)
    assert log_in(client, password, username).status_code == 200
    return client


def add_user(admin, username, is_admin=False):
    body = {"username": username, "password": VIEWER, "is_admin": is_admin}
    assert admin.post("/admin/users", json=body).status_code == 200


def query(tmp_path, sql, params=()):
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        return db.execute(sql, params).fetchall()


def answers(*texts):
    left = iter(texts)
    return lambda prompt: next(left)


@pytest.fixture
def new_code(tmp_path, capsys):
    def create(*texts):
        assert recover(tmp_path, answers(*(texts or ("1",)))) == 0
        return CODE.search(capsys.readouterr().out).group()

    return create


def use(client, code, username="admin", password=NEW):
    return client.post("/login/recover", json={"username": username, "code": code, "password": password})


# Using a code

def test_code_sets_a_new_password_and_logs_in(app, new_code):
    client = TestClient(app)
    response = use(client, new_code())
    assert response.status_code == 200
    assert response.json()["username"] == "admin"
    assert client.get("/admin/users").status_code == 200
    assert log_in(TestClient(app), NEW).status_code == 200
    assert log_in(TestClient(app), ADMIN).status_code == 401


def test_creating_a_code_changes_nothing_yet(app, new_code):
    client = signed_in(app)
    new_code()
    assert client.get("/layout").status_code == 200
    assert log_in(TestClient(app)).status_code == 200


def test_code_works_once(app, new_code):
    code = new_code()
    assert use(TestClient(app), code).status_code == 200
    assert use(TestClient(app), code, password="yet-another-one").status_code == 401
    assert log_in(TestClient(app), NEW).status_code == 200


def test_code_expires_after_fifteen_minutes(app, new_code, tmp_path):
    code = new_code()
    query(tmp_path, "UPDATE admin_recovery SET expires_at = expires_at - ?", (15 * 60,))
    assert use(TestClient(app), code).status_code == 401
    assert log_in(TestClient(app)).status_code == 200


def test_code_can_be_typed_without_dashes_and_in_small_letters(app, new_code):
    assert use(TestClient(app), f" {new_code().replace('-', ' ').lower()} ").status_code == 200


def test_new_code_replaces_the_older_one(app, new_code):
    first, second = new_code(), new_code()
    assert use(TestClient(app), first).status_code == 401
    assert use(TestClient(app), second).status_code == 200


def test_wrong_code_and_wrong_name_get_the_same_answer(app, new_code):
    code = new_code()
    wrong_code = use(TestClient(app), "AAAA-AAAA-AAAA-AAAA")
    wrong_name = use(TestClient(app), code, "nobody")
    assert wrong_code.status_code == wrong_name.status_code == 401
    assert wrong_code.json() == wrong_name.json()
    assert use(TestClient(app), code).status_code == 200


def test_short_password_is_refused_and_keeps_the_code(app, new_code):
    code = new_code()
    assert use(TestClient(app), code, password="short").status_code == 422
    assert use(TestClient(app), code).status_code == 200


def test_recovery_ends_sessions_trust_and_waits_of_that_account_only(app, new_code, tmp_path):
    old = signed_in(app)
    add_user(old, "viewer")
    viewer = signed_in(app, VIEWER, "viewer")
    stranger = TestClient(app)
    for _ in range(6):
        log_in(stranger, "nope")
    assert log_in(TestClient(app)).status_code == 429
    assert use(TestClient(app), new_code()).status_code == 200
    assert old.get("/layout").status_code == 401
    assert viewer.get("/layout").status_code == 200
    assert log_in(TestClient(app), NEW).status_code == 200
    for _ in range(6):
        log_in(stranger, "nope")
    assert log_in(old, NEW).status_code == 429


def test_device_used_for_recovery_becomes_trusted(app, new_code):
    client = TestClient(app)
    use(client, new_code())
    for _ in range(6):
        log_in(TestClient(app), "nope")
    assert log_in(client, NEW).status_code == 200


def test_code_stops_working_when_the_account_is_no_longer_admin(app, new_code, tmp_path):
    add_user(signed_in(app), "second", is_admin=True)
    code = new_code("2")
    query(tmp_path, "UPDATE users SET is_admin = 0 WHERE username = 'second'")
    assert use(TestClient(app), code, "second").status_code == 401


# Creating a code

def test_only_the_hash_of_the_code_is_stored(app, new_code, tmp_path):
    code = new_code()
    stored = query(tmp_path, "SELECT code_hash FROM admin_recovery")
    assert stored == [(main.hash_recovery_code(code),)]
    assert code.replace("-", "") not in str(stored)


def test_command_lists_admins_only_and_asks_again(app, tmp_path, capsys):
    admin = signed_in(app)
    add_user(admin, "viewer")
    add_user(admin, "Second", is_admin=True)
    assert recover(tmp_path, answers("0", "x", "", "3", "2")) == 0
    out = capsys.readouterr().out
    assert "1. admin" in out and "2. Second" in out and "viewer" not in out.replace("the viewer", "")
    assert "Recovery code for Second" in out
    assert query(tmp_path, "SELECT user_id FROM admin_recovery") == [(3,)]


def test_command_can_be_stopped(app, tmp_path, capsys):
    def stop(prompt):
        raise KeyboardInterrupt

    assert recover(tmp_path, stop) == 1
    assert query(tmp_path, "SELECT COUNT(*) FROM admin_recovery") == [(0,)]


def test_command_without_an_admin_points_to_the_setup(tmp_path, capsys):
    create_app(data_dir=tmp_path)
    assert recover(tmp_path, answers()) == 1
    assert "create it with the setup code" in capsys.readouterr().out


def test_command_without_a_database_creates_none(tmp_path, capsys):
    assert recover(tmp_path, answers()) == 1
    assert list(tmp_path.iterdir()) == []


# The script, run for real

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the script runs on the Debian server")


def run_script(data_dir, typed="1\n", **extra):
    env = {**os.environ, "ONLYGUARDER_DATA_DIR": str(data_dir), "ONLYGUARDER_PYTHON": sys.executable, **extra}
    return subprocess.run(["bash", str(SCRIPT)], input=typed, capture_output=True, text=True, env=env, cwd="/")


@linux_only
def test_script_prints_a_working_code(app, tmp_path):
    result = run_script(tmp_path)
    assert result.returncode == 0, result.stderr
    assert use(TestClient(app), CODE.search(result.stdout).group()).status_code == 200


@linux_only
def test_script_asks_for_sudo_when_the_database_cannot_be_read(tmp_path):
    result = run_script(tmp_path / "missing", PATH=stub_path(tmp_path, id='[ "$1" = -u ] && echo 1000 || echo someone'))
    assert result.returncode == 1
    assert "sudo" in result.stderr


@linux_only
def test_script_run_by_root_switches_to_the_owner_of_the_database(app, tmp_path):
    called = tmp_path / "called"
    path = stub_path(
        tmp_path,
        id='[ "$1" = -u ] && echo 0 || echo root',
        stat="echo onlyguarder",
        runuser=f'echo "$@" > "{called}"',
    )
    assert run_script(tmp_path, PATH=path).returncode == 0
    assert called.read_text().split() == [
        "-u", "onlyguarder", "--", sys.executable, "-m", "app.recover", "--data-dir", str(tmp_path),
    ]


def stub_path(tmp_path, **commands):
    folder = tmp_path / "stubs"
    folder.mkdir()
    for name, body in commands.items():
        (folder / name).write_text(f"#!/bin/sh\n{body}\n")
        (folder / name).chmod(0o755)
    return f"{folder}:{os.environ['PATH']}"
