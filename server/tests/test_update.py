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


def test_the_source_of_updates_is_chosen_and_told_to_the_admins(tmp_path, admin):
    shown = admin.get("/admin/update").json()
    assert (shown["source"], shown["installed_version"]) == ("releases", None)
    for source in ("main", "main", "releases"):
        assert admin.put("/admin/update/source", json={"source": source}).json() == {"source": source}
        assert admin.get("/admin/update").json()["source"] == source
        # The updater reads this file
        assert (tmp_path / "update" / "source").read_text() == source
    assert admin.put("/admin/update/source", json={"source": "main; reboot"}).status_code == 422
    told = [each["message"] for each in admin.get("/notifications").json()["items"] if each["title"] == "Source of updates changed"]
    assert len(told) == 2 and "not released yet" in told[1]
    admin.post("/admin/update")
    assert admin.put("/admin/update/source", json={"source": "main"}).status_code == 409


def test_a_damaged_source_means_released_versions(tmp_path, admin):
    (tmp_path / "update").mkdir()
    (tmp_path / "update" / "source").write_bytes(b"\xff\xfe")
    assert admin.get("/admin/update").json()["source"] == "releases"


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


class Releases:
    """The part of GitHub that the updater asks."""

    def __init__(self, folder):
        self.folder, self.list = folder, []
        (folder / "download").mkdir()
        self.show()

    def show(self):
        (self.folder / "releases").write_text(json.dumps(self.list))

    def add(self, repo, version, change=lambda folder: None):
        folder = self.folder / "download" / f"server-v{version}"
        script = repo["origin"] / "server" / "release.py"
        shutil.copy(SCRIPT.with_name("release.py"), script)
        subprocess.run([sys.executable, str(script), "build", version, str(folder)], check=True)
        change(folder)
        self.list.append({"tag_name": f"server-v{version}", "draft": False, "prerelease": False})
        self.show()


@pytest.fixture
def releases(health, tmp_path):
    return Releases(tmp_path / "health-root")


def run_updater(repo, tmp_path, health_url, tries="2", pip="true", releases=False):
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
        **({"ONLYGUARDER_RELEASES": health_url.removesuffix("/health")} if releases else {}),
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


# Released versions, which are packages at GitHub

def installed(repo):
    def read(name):
        file = repo["update"] / name
        return file.read_text().strip() if file.exists() else None
    return (repo["install"] / "server" / "app" / "main.py").read_text(), read("installed_version"), read("installed_commit")


@pytest.fixture
def released(repo, releases):
    """The origin has the package tool and an address, like the real one."""
    run_git(repo["origin"], "remote", "add", "origin", "https://name:secret@github.com/someone/OnlyGuarder.git")
    (repo["origin"] / "LICENSE").write_text("free")
    (repo["origin"] / "viewer" / "tests").mkdir()
    (repo["origin"] / "viewer" / "tests" / "test_page.py").write_text("")
    return releases


def test_the_newest_released_version_is_installed_and_not_the_newest_commit(repo, released, health):
    commits = {}
    # 0.10.0 is newer than 0.9.0, although it is older in the alphabet
    for version in ("0.9.0", "0.10.0"):
        commits[version] = push_version(repo, version)
        released.add(repo, version)
    released.list += [
        {"tag_name": "v7.0.0"}, {"tag_name": "app-v8.0.0"}, {"tag_name": "server-v9.0.0", "prerelease": True}, {"tag_name": "server-v9"},
    ]
    released.show()
    push_version(repo, "NOT RELEASED")
    result, status, restarts = run_updater(repo, repo["tmp"], health, releases=True)
    assert result.returncode == 0, (repo["update"] / "update.log").read_text()
    assert status["message"] == "Updated to 0.10.0. The server is running the new version."
    assert installed(repo) == ("0.10.0", "0.10.0", commits["0.10.0"])
    assert restarts == ["restart onlyguarder"]
    assert not (repo["install"] / "server" / "tests").exists() and not (repo["update"] / "package").exists()
    _, status, restarts = run_updater(repo, repo["tmp"], health, releases=True)
    assert status["message"] == "Already up to date at 0.10.0. Nothing was changed." and len(restarts) == 1


def test_the_newest_commit_is_used_only_when_it_was_chosen_or_nothing_was_released(repo, released, health):
    first = push_version(repo, "ONE")
    run_updater(repo, repo["tmp"], health, releases=True)
    assert installed(repo) == ("ONE", None, first)
    released.add(repo, "1.0.0")
    # The same commit gets its number without a new installation
    _, status, restarts = run_updater(repo, repo["tmp"], health, releases=True)
    assert installed(repo) == ("ONE", "1.0.0", first) and len(restarts) == 1
    time.sleep(1.1)
    second = push_version(repo, "TWO")
    (repo["data"] / "update").mkdir()
    (repo["data"] / "update" / "source").write_text("main")
    run_updater(repo, repo["tmp"], health, releases=True)
    assert installed(repo) == ("TWO", None, second)
    # Back at released versions, the server never becomes older than its data
    (repo["data"] / "update" / "source").write_text("releases")
    _, status, _ = run_updater(repo, repo["tmp"], health, releases=True)
    assert "already newer than 1.0.0" in status["message"] and status["state"] == "success"
    assert installed(repo) == ("TWO", None, second)


def test_a_home_from_before_released_versions_does_not_become_older(repo, released, health):
    push_version(repo, "RELEASED")
    released.add(repo, "1.0.0")
    time.sleep(1.1)
    newer = push_version(repo, "NEWER")
    run_updater(repo, repo["tmp"], health)
    (repo["update"] / "installed_time").unlink()
    _, status, _ = run_updater(repo, repo["tmp"], health, releases=True)
    assert "already newer than 1.0.0" in status["message"] and installed(repo) == ("NEWER", None, newer)


def damage(folder):
    package = folder / "OnlyGuarder-Server.tar.gz"
    package.write_bytes(package.read_bytes() + b"x")


def lie(folder):
    facts = json.loads((folder / "release.json").read_text())
    (folder / "release.json").write_text(json.dumps({**facts, "commit": "$(touch /tmp/caught)"}))


@pytest.mark.parametrize("change", [damage, lie, shutil.rmtree])
def test_a_damaged_release_changes_nothing(repo, released, health, change):
    push_version(repo, "NEW")
    released.add(repo, "1.0.0", change)
    result, status, restarts = run_updater(repo, repo["tmp"], health, releases=True)
    assert result.returncode != 0 and "Nothing on the running server was changed" in status["message"]
    assert installed(repo) == ("OLD", None, repo["first"]) and restarts == []


def test_when_github_does_not_answer_the_newest_commit_is_not_taken_instead(repo, released, health):
    push_version(repo, "NEW")
    (released.folder / "releases").unlink()
    result, status, _ = run_updater(repo, repo["tmp"], health, releases=True)
    assert result.returncode != 0 and "Looking for the newest released version" in status["message"]
    assert installed(repo) == ("OLD", None, repo["first"])


def test_a_home_with_a_released_version_never_falls_back_to_commits(repo, released, health):
    (repo["update"] / "installed_version").write_text("1.0.0\n")
    push_version(repo, "NEW")
    result, status, _ = run_updater(repo, repo["tmp"], health, releases=True)
    assert result.returncode != 0 and installed(repo)[0] == "OLD"


def test_a_package_holds_what_a_home_needs_and_no_login(repo, released, tmp_path):
    import tarfile

    push_version(repo, "NEW")
    (repo["origin"] / "server" / "note.txt").write_text("not committed")
    released.add(repo, "1.0.0")
    with tarfile.open(released.folder / "download" / "server-v1.0.0" / "OnlyGuarder-Server.tar.gz") as package:
        names = {name.removeprefix("OnlyGuarder-Server/") for name in package.getnames()}
        about = json.load(package.extractfile("OnlyGuarder-Server/release.json"))
    assert {"LICENSE", "release.json", "server/app/main.py", "server/tests/test_version.py", "viewer/index.html", "introducer/src/index.js"} <= names
    assert not {name for name in names if name.startswith(("viewer/tests", "introducer/test")) or name == "server/note.txt"}
    assert about["version"] == "1.0.0" and about["repository"] == "https://github.com/someone/OnlyGuarder.git"


def test_the_source_is_chosen_where_an_old_updater_kept_its_code(tmp_path, admin):
    old = tmp_path / "update" / "source"
    (old / "server").mkdir(parents=True)
    (old / "server" / "update.sh").write_text("old")
    assert admin.get("/admin/update").json()["source"] == "releases"
    for source in ("main", "releases"):
        assert admin.put("/admin/update/source", json={"source": source}).json() == {"source": source}
        assert old.read_text() == source
    # Nothing was deleted
    (moved,) = (tmp_path / "update").glob("old-source-*")
    assert (moved / "server" / "update.sh").read_text() == "old"
