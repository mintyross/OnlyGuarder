import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ADMIN = "correct-horse-battery"
SCRIPT = Path(__file__).resolve().parents[1] / "update.sh"


# Endpoint behaviour, with the updater replaced by a recorder

@pytest.fixture
def starts():
    return []


@pytest.fixture
def admin(tmp_path, starts):
    app = create_app(
        data_dir=tmp_path,
        admin_password=ADMIN, admins_need_second_factor=False,
        update_starter=lambda: starts.append(time.time()),
    )
    client = TestClient(app)
    assert client.post("/login", json={"password": ADMIN}).status_code == 200
    return client


def test_update_status_is_idle_before_any_run(admin):
    status = admin.get("/admin/update").json()
    assert status["state"] == "idle"
    assert status["installed_commit"] is None


def test_update_button_starts_the_updater_once(admin, starts):
    response = admin.post("/admin/update")
    assert response.status_code == 202
    assert response.json() == {"state": "running"}
    assert len(starts) == 1
    assert admin.get("/admin/update").json()["state"] == "running"


def test_second_click_while_running_is_refused(admin, starts):
    admin.post("/admin/update")
    assert admin.post("/admin/update").status_code == 409
    assert len(starts) == 1


def test_a_stale_running_state_does_not_block_forever(tmp_path, starts):
    app = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False, update_starter=lambda: starts.append(1))
    client = TestClient(app)
    client.post("/login", json={"password": ADMIN})
    status_file = tmp_path / "update" / "status.json"
    status_file.parent.mkdir(parents=True)
    status_file.write_text(json.dumps({"state": "running", "message": "old", "updated_at": time.time() - 7200}))
    assert client.post("/admin/update").status_code == 202


def test_updater_that_cannot_start_reports_an_error(tmp_path):
    def broken():
        raise OSError("sudo rule missing")

    app = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False, update_starter=broken)
    client = TestClient(app)
    client.post("/login", json={"password": ADMIN})
    assert client.post("/admin/update").status_code == 500
    status = client.get("/admin/update").json()
    assert status["state"] == "error"
    assert "install script" in status["message"]


def test_update_logs_are_returned_on_request(tmp_path, admin):
    update_dir = tmp_path / "update"
    update_dir.mkdir(parents=True, exist_ok=True)
    (update_dir / "update.log").write_text("first line\nlast line\n")
    assert "log" not in admin.get("/admin/update").json()
    assert admin.get("/admin/update?logs=true").json()["log"].endswith("last line")


def test_installed_commit_is_shown(tmp_path, admin):
    update_dir = tmp_path / "update"
    update_dir.mkdir(parents=True, exist_ok=True)
    (update_dir / "installed_commit").write_text("abc1234\n")
    assert admin.get("/admin/update").json()["installed_commit"] == "abc1234"


def updater_folder(data_dir):
    folder = data_dir.with_name(data_dir.name + "-update")
    folder.mkdir()
    return folder


def test_the_page_shows_what_the_updater_wrote_in_its_own_folder(tmp_path, admin):
    admin.post("/admin/update")
    old, folder = tmp_path / "update", updater_folder(tmp_path)
    (old / "installed_commit").write_text("abc1234\n")
    (old / "update.log").write_text("old line\n")
    # Until the updater has written there, the files of an older updater count
    assert admin.get("/admin/update?logs=true").json()["log"] == "old line"
    (folder / "installed_commit").write_text("def5678\n")
    (folder / "update.log").write_text("new line\n")
    (folder / "status.json").write_text(json.dumps({"state": "success", "message": "Updated", "updated_at": time.time() + 1}))
    shown = admin.get("/admin/update?logs=true").json()
    assert (shown["state"], shown["installed_commit"], shown["log"]) == ("success", "def5678", "new line")


def test_the_newest_status_counts(tmp_path, admin, starts):
    folder = updater_folder(tmp_path)
    (folder / "status.json").write_text(json.dumps({"state": "success", "message": "Last week", "updated_at": time.time() - 600_000}))
    assert admin.get("/admin/update").json()["message"] == "Last week"
    # Only this server's own note is newer, and it must stop a second click
    admin.post("/admin/update")
    assert admin.get("/admin/update").json()["state"] == "running"
    assert admin.post("/admin/update").status_code == 409 and len(starts) == 1
    for damaged in ("", "[]", '{"state":"success"}', '{"state":"success","updated_at":"soon"}'):
        (folder / "status.json").write_text(damaged)
        assert admin.get("/admin/update").json()["state"] == "running"


def test_viewer_cannot_start_an_update(tmp_path, starts):
    app = create_app(
        data_dir=tmp_path,
        admin_password=ADMIN, admins_need_second_factor=False,
        update_starter=lambda: starts.append(1),
    )
    admin = TestClient(app)
    admin.post("/login", json={"password": ADMIN})
    admin.post("/admin/users", json={"username": "viewer", "password": "viewer-password-1"})
    viewer = TestClient(app)
    viewer.post("/login", json={"username": "viewer", "password": "viewer-password-1"})
    assert viewer.post("/admin/update").status_code == 403
    assert viewer.get("/admin/update").status_code == 403
    assert starts == []


def test_the_installer_and_the_updater_use_the_same_folder():
    install = (SCRIPT.parent / "install.sh").read_text(encoding="utf-8")
    assert "DATA_DIR=/var/lib/onlyguarder\n" in install and "UPDATE_DIR=/var/lib/onlyguarder-update\n" in install
    assert 'install -d -m 755 -o root -g root "$UPDATE_DIR"' in install
    assert 'UPDATE_DIR="${DATA_DIR%/}-update"' in SCRIPT.read_text(encoding="utf-8")


def test_sudo_rule_is_written_by_the_install_script_only_for_that_command():
    install = (SCRIPT.parent / "install.sh").read_text()
    assert "/usr/bin/systemctl start --no-block onlyguarder-update.service" in install
    assert "NOPASSWD" in install


# The updater script, run for real against a local repository

def run_git(cwd, *args):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()


def write_version(root, marker, passing=True):
    (root / "server" / "app").mkdir(parents=True, exist_ok=True)
    (root / "server" / "tests").mkdir(parents=True, exist_ok=True)
    (root / "viewer").mkdir(parents=True, exist_ok=True)
    (root / "introducer" / "src").mkdir(parents=True, exist_ok=True)
    (root / "introducer" / "test").mkdir(parents=True, exist_ok=True)
    (root / "introducer" / "src" / "index.js").write_text(marker)
    (root / "introducer" / "test" / "index.test.js").write_text("")
    (root / "server" / "app" / "__init__.py").write_text("")
    (root / "server" / "app" / "main.py").write_text(marker)
    (root / "server" / "requirements.txt").write_text("")
    (root / "server" / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n")
    verdict = "assert True" if passing else "assert False"
    (root / "server" / "tests" / "test_version.py").write_text(f"def test_version():\n    {verdict}\n")
    (root / "viewer" / "index.html").write_text(f"<p>{marker}</p>")


@pytest.fixture
def repo(tmp_path):
    """A repository with a first version, its installed copy, and a second version pushed afterwards."""
    origin = tmp_path / "origin"
    origin.mkdir()
    run_git(origin, "init", "-q", "-b", "main")
    write_version(origin, "OLD")
    run_git(origin, "add", "-A")
    run_git(origin, "commit", "-q", "-m", "first")
    first = run_git(origin, "rev-parse", "HEAD")

    install = tmp_path / "install"
    shutil.copytree(origin / "server", install / "server", ignore=shutil.ignore_patterns("tests"))
    shutil.copytree(origin / "viewer", install / "viewer")
    data, update = tmp_path / "data", tmp_path / "data-update"
    data.mkdir()
    update.mkdir()
    (update / "installed_commit").write_text(first + "\n")
    return {"origin": origin, "install": install, "data": data, "update": update, "first": first, "tmp": tmp_path}


def push_version(repo, marker, passing=True):
    write_version(repo["origin"], marker, passing=passing)
    run_git(repo["origin"], "add", "-A")
    run_git(repo["origin"], "commit", "-q", "-m", marker)
    return run_git(repo["origin"], "rev-parse", "HEAD")


def stub_systemctl(tmp_path):
    calls = tmp_path / "systemctl-calls.log"
    stub = tmp_path / "systemctl"
    stub.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\nexit 0\n')
    stub.chmod(0o755)
    return stub, calls


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def health(tmp_path):
    """A local web server that answers /health while the test runs, as the real service would."""
    root = tmp_path / "health-root"
    root.mkdir()
    (root / "health").write_text("ok")
    port = free_port()
    process = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(root)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/health"
    process.terminate()
    process.wait(timeout=5)


def run_updater(repo, tmp_path, health_url, tries="2", pip="true"):
    stub, calls = stub_systemctl(tmp_path)
    env = {
        **os.environ,
        "ONLYGUARDER_REPO_URL": str(repo["origin"]),
        "ONLYGUARDER_INSTALL_DIR": str(repo["install"]),
        "ONLYGUARDER_DATA_DIR": str(repo["data"]),
        "ONLYGUARDER_PYTHON": sys.executable,
        "ONLYGUARDER_PIP": pip,
        "ONLYGUARDER_SYSTEMCTL": str(stub),
        "ONLYGUARDER_HEALTH_URL": health_url,
        "ONLYGUARDER_HEALTH_TRIES": tries,
    }
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=300)
    status = json.loads((repo["update"] / "status.json").read_text())
    restarts = calls.read_text().splitlines() if calls.exists() else []
    return result, status, restarts


def test_newer_version_is_installed_when_tests_and_health_pass(repo, health):
    new = push_version(repo, "NEW")
    result, status, restarts = run_updater(repo, repo["tmp"], health)
    assert result.returncode == 0, result.stdout + result.stderr
    assert status["state"] == "success"
    assert (repo["install"] / "server" / "app" / "main.py").read_text() == "NEW"
    assert (repo["install"] / "viewer" / "index.html").read_text() == "<p>NEW</p>"
    assert (repo["update"] / "installed_commit").read_text().strip() == new
    assert (repo["install"] / "introducer" / "src" / "index.js").read_text() == "NEW"
    assert not (repo["install"] / "introducer" / "test").exists()
    assert not (repo["install"] / "previous").exists()
    assert restarts == ["restart onlyguarder"]
    # The folder that the server can write to is neither used nor trusted
    assert list(repo["data"].iterdir()) == []


def test_links_of_the_server_do_not_lead_the_updater_anywhere(repo, health):
    """The updater is root, and whoever controls the server can put anything into the data folder."""
    trap = repo["tmp"] / "trap"
    trap.mkdir()
    (trap / "status.json").write_text("untouched")
    (trap / "installed_commit").write_text(push_version(repo, "NEW") + "\n")
    (repo["data"] / "update").symlink_to(trap, target_is_directory=True)
    result, status, _ = run_updater(repo, repo["tmp"], health)
    assert result.returncode == 0 and status["state"] == "success"
    assert (repo["install"] / "server" / "app" / "main.py").read_text() == "NEW"
    assert (trap / "status.json").read_text() == "untouched"
    assert sorted(path.name for path in trap.iterdir()) == ["installed_commit", "status.json"]


def add_introducer_script(repo, text):
    (repo["origin"] / "server" / "introducer-service.sh").write_text(text)
    return push_version(repo, "NEW")


def test_the_script_for_the_introducer_runs_from_the_new_version(repo, health):
    add_introducer_script(repo, 'echo "$ONLYGUARDER_INSTALL_DIR $ONLYGUARDER_DATA_DIR $ONLYGUARDER_PORT" > "$ONLYGUARDER_INSTALL_DIR/ran"\n')
    result, status, _ = run_updater(repo, repo["tmp"], health)
    assert result.returncode == 0 and status["state"] == "success"
    assert (repo["install"] / "ran").read_text().split() == [str(repo["install"]), str(repo["data"]), "8000"]


def test_a_failing_script_for_the_introducer_stops_nothing(repo, health):
    new = add_introducer_script(repo, "echo broken\nexit 3\n")
    result, status, restarts = run_updater(repo, repo["tmp"], health)
    assert result.returncode == 0 and status["state"] == "success"
    assert (repo["update"] / "installed_commit").read_text().strip() == new
    assert restarts == ["restart onlyguarder"]
    assert "could not be prepared" in (repo["update"] / "update.log").read_text()


def test_a_failure_after_the_restart_keeps_the_new_version(repo, health):
    """The previous version is gone by then, so restoring it would leave no server at all."""
    push_version(repo, "NEW")
    (repo["update"] / "installed_commit").unlink()
    (repo["update"] / "installed_commit").mkdir()
    result, status, _ = run_updater(repo, repo["tmp"], health)
    assert result.returncode != 0 and status["state"] == "error"
    assert "The new version is running" in status["message"]
    assert (repo["install"] / "server" / "app" / "main.py").read_text() == "NEW"


@pytest.mark.parametrize("had_introducer", [True, False])
def test_every_folder_is_restored(repo, health, had_introducer):
    if had_introducer:
        shutil.copytree(repo["origin"] / "introducer", repo["install"] / "introducer")
    push_version(repo, "NEW")
    result, status, _ = run_updater(repo, repo["tmp"], health, pip="false")
    assert result.returncode != 0
    assert "The previous version was restored" in status["message"]
    assert (repo["install"] / "server" / "app" / "main.py").read_text() == "OLD"
    assert (repo["install"] / "viewer" / "index.html").read_text() == "<p>OLD</p>"
    assert (repo["install"] / "introducer").exists() == had_introducer
    if had_introducer:
        assert (repo["install"] / "introducer" / "src" / "index.js").read_text() == "OLD"


def test_same_version_changes_nothing(repo, health):
    (repo["update"] / "installed_commit").write_text(run_git(repo["origin"], "rev-parse", "HEAD") + "\n")
    result, status, restarts = run_updater(repo, repo["tmp"], health)
    assert result.returncode == 0
    assert status["state"] == "success"
    assert "Already up to date" in status["message"]
    assert (repo["install"] / "server" / "app" / "main.py").read_text() == "OLD"
    assert restarts == []


def test_failing_tests_leave_the_running_version_alone(repo, health):
    push_version(repo, "BROKEN", passing=False)
    result, status, restarts = run_updater(repo, repo["tmp"], health)
    assert result.returncode != 0
    assert status["state"] == "error"
    assert "Nothing on the running server was changed" in status["message"]
    assert (repo["install"] / "server" / "app" / "main.py").read_text() == "OLD"
    assert restarts == []


def test_server_that_does_not_answer_is_rolled_back(repo, tmp_path):
    push_version(repo, "NEW")
    closed = f"http://127.0.0.1:{free_port()}/health"
    result, status, restarts = run_updater(repo, repo["tmp"], closed)
    assert result.returncode != 0
    assert status["state"] == "error"
    # The health URL is closed for the restored version too, so the message says it did not start
    assert "did not start" in status["message"]
    assert (repo["install"] / "server" / "app" / "main.py").read_text() == "OLD"
    assert (repo["install"] / "viewer" / "index.html").read_text() == "<p>OLD</p>"
    assert not (repo["install"] / "previous").exists()
    assert restarts == ["restart onlyguarder", "restart onlyguarder"]


def test_status_file_is_valid_json_after_every_run(repo, health):
    push_version(repo, "NEW")
    run_updater(repo, repo["tmp"], health)
    json.loads((repo["update"] / "status.json").read_text())


def test_log_keeps_the_last_run_only(repo, health):
    (repo["update"] / "update.log").write_text("old run line\n")
    push_version(repo, "NEW")
    run_updater(repo, repo["tmp"], health)
    log = (repo["update"] / "update.log").read_text()
    assert "old run line" not in log
    assert "Running the server tests" in log
