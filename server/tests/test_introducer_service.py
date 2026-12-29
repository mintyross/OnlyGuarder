"""
The part of the separate service that fetches the tools, introducer/service.py. What it hands over to, service.js, has its
tests in introducer/test/service.test.js, and tests/separation/prove.py runs both in the real service.
"""
import hashlib
import importlib.util
import io
import json
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from app import introducer_build

INTRODUCER = Path(__file__).resolve().parents[2] / "introducer"
CODE = "ABCD-EFGH-JKMN-PQRS"


@pytest.fixture
def service():
    spec = importlib.util.spec_from_file_location("introducer_service", INTRODUCER / "service.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.TOLD_EVERY_S = 0
    return module


@pytest.fixture
def home():
    """Plays the home server, and nodejs.org for a GET. answers is changed by the tests."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server.said.append((self.path, body))
            status, answer = server.answers.get(self.path, (200, {}))
            self.reply(status, json.dumps(answer).encode())

        def do_GET(self):
            self.reply(200, server.file)

        def reply(self, status, content):
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.said, server.file = [], b"a file"
    server.answers = {"/outside/begin": (200, {"ticket": "a ticket", "public_key": "key", "host": None})}
    server.address = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def folders(tmp_path, monkeypatch, home):
    (tmp_path / "login").mkdir()
    (tmp_path / "code").write_text(CODE + "\n")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("ONLYGUARDER_PORT", str(home.server_port))
    return tmp_path / "login", tmp_path / "tools"


def outcome(login):
    return json.loads((login / "outcome.json").read_text())


@pytest.mark.parametrize("text", ["", "root:x:0:0:root:/root:/bin/bash", "ABCD", "abcd-efgh", f"{CODE}\nmore", f"{CODE}é", "A" * 500])
def test_only_a_code_is_ever_sent(service, home, folders, tmp_path, text):
    # systemd reads the file as root, so another file in its place must not leave this computer
    (tmp_path / "code").write_text(text, encoding="utf-8")
    assert service.run(*folders) == 1
    assert home.said == [] and outcome(folders[0])["reason"] == "server"
    assert service.log_out(*folders) == 0 and home.said == []


def test_the_code_begins_the_setup(service, home):
    begun = service.Home(str(home.server_port)).begin(CODE)
    assert begun == {"server": home.address, "ticket": "a ticket", "public_key": "key", "host": None}
    assert home.said == [("/outside/begin", {"code": CODE})]


@pytest.mark.parametrize("answer", [(401, {"detail": "This code is wrong."}), (302, {}), (200, {}), (200, [])])
def test_a_server_that_refuses_ends_the_setup(service, home, folders, answer):
    home.answers["/outside/begin"] = answer
    assert service.run(*folders) == 1
    assert outcome(folders[0]) == {"step": "failed", "reason": "server"}
    assert [path for path, _ in home.said] == ["/outside/begin"]


def test_a_wrong_file_is_never_kept(service, home, tmp_path):
    target, right = tmp_path / "file", hashlib.sha256(b"a file").hexdigest()
    beats = []
    service.fetch(home.address, right, target, lambda: beats.append(1))
    assert target.read_bytes() == b"a file" and beats
    for sha256, most in ((right[:-1] + "x", 100), (right, 3)):
        service.MOST_BYTES = most
        with pytest.raises(service.Failed):
            service.fetch(home.address, sha256, target, lambda: None)
        assert not target.exists()


def test_a_wrong_checksum_ends_the_setup_before_anything_runs(service, home, folders, monkeypatch):
    monkeypatch.setattr(service, "NODE_ADDRESS", home.address)
    monkeypatch.setattr(service, "LEAST_FREE_BYTES", 0)
    monkeypatch.setattr(service, "unpack", lambda *_: pytest.fail("it was unpacked"))
    assert service.run(*folders) == 1
    assert outcome(folders[0]) == {"step": "failed", "reason": "tools"}
    # There was no login yet, so the end can be told without the tools
    assert service.log_out(*folders) == 0
    assert home.said[-1] == ("/outside/progress", {"ticket": "a ticket", "step": "failed", "logged_out": True, "reason": "tools"})


def test_too_little_space_is_noticed_before_the_download(service, home, folders, monkeypatch):
    monkeypatch.setattr(service, "LEAST_FREE_BYTES", 2**70)
    monkeypatch.setattr(service, "fetch", lambda *_: pytest.fail("it was downloaded"))
    assert service.run(*folders) == 1 and outcome(folders[0])["reason"] == "tools"


def test_a_stop_ends_the_preparation(service, home, folders, monkeypatch):
    home.answers["/outside/progress"] = (200, {"stop": True})
    monkeypatch.setattr(service, "prepare", lambda *_: pytest.fail("it went on"))
    assert service.run(*folders) == 1 and outcome(folders[0])["reason"] == "stopped"


def test_a_short_break_of_the_server_does_not_end_the_setup(service, home):
    talk = service.Home(str(home.server_port))
    home.answers["/outside/progress"] = (503, {})
    talk.tell("preparing")
    service.SERVER_AWAY_S = -1
    with pytest.raises(service.Failed):
        talk.tell("preparing")
    service.SERVER_AWAY_S = 60
    home.answers["/outside/progress"] = (401, {})
    with pytest.raises(service.Failed):
        talk.tell("preparing")


def test_a_killed_setup_is_told_as_interrupted(service, home, folders):
    login, tools = folders
    (login / "setup.json").write_text(json.dumps({"ticket": "a ticket"}))
    assert service.log_out(login, tools) == 0
    assert home.said == [("/outside/progress", {"ticket": "a ticket", "step": "failed", "logged_out": True, "reason": "interrupted"})]


def test_after_the_tools_only_they_can_end_the_login(service, home, folders, monkeypatch):
    login, tools = folders
    monkeypatch.setattr(service, "prepare", lambda *_: None)
    started = []
    monkeypatch.setattr(service.os, "execve", lambda program, command, environment: started.append((command, environment)))
    service.run(login, tools)
    [(command, environment)] = started
    assert command[1:] == [str(tools / "introducer" / "service.js"), "run"]
    # The place of the code is not passed on
    assert "CREDENTIALS_DIRECTORY" not in environment and environment["RUNTIME_DIRECTORY"] == str(login)
    monkeypatch.setattr(service.subprocess, "run", lambda command, **_: started.append(command) or type("Done", (), {"returncode": 0}))
    assert service.log_out(login, tools) == 0
    assert started[-1][1:] == [str(tools / "introducer" / "service.js"), "logout"]


def test_only_node_and_npm_are_unpacked(service, tmp_path):
    archive, target = tmp_path / "node.tar.xz", tmp_path / "node"
    with tarfile.open(archive, "w:xz") as file:
        for name in ("n/bin/node", "n/lib/node_modules/npm/bin/npm-cli.js", "n/README.md", "n/lib/node_modules/other/x"):
            member = tarfile.TarInfo(name)
            member.size, member.mode = 1, 0o755
            file.addfile(member, io.BytesIO(b"x"))
        link = tarfile.TarInfo("n/lib/node_modules/npm/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        file.addfile(link)
    service.unpack(archive, target)
    assert sorted(path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()) == [
        "bin/node", "lib/node_modules/npm/bin/npm-cli.js",
    ]
    assert not archive.exists()

    with tarfile.open(archive, "w:xz") as file:
        file.addfile(tarfile.TarInfo("n/lib/node_modules/npm/../../../../../outside"), io.BytesIO())
    with pytest.raises(tarfile.FilterError):
        service.unpack(archive, target)


def test_every_package_has_a_checksum_and_comes_from_the_registry():
    packages = json.loads((INTRODUCER / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    assert len(packages) > 50
    for name, package in packages.items():
        if name:
            assert package["integrity"].startswith("sha512-") and package["resolved"].startswith("https://registry.npmjs.org/"), name


def test_everything_that_the_program_needs_is_copied(service):
    assert all((INTRODUCER / name).exists() for name in service.PROGRAM_FILES)


def test_the_build_is_the_same_as_at_the_upload(tmp_path):
    example = json.loads((Path(__file__).parent / "build_example.json").read_text(encoding="utf-8"))
    for ending in ("\n", "\r\n"):
        folder = tmp_path / str(len(ending))
        for name, text in example["files"].items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(text.replace("\n", ending).encode())
        assert introducer_build.of_folder(folder) == example["checksum"]
    (folder / "src" / "new.js").write_text("")
    assert introducer_build.of_folder(folder) != example["checksum"]
    assert introducer_build.of_folder(tmp_path / "missing") is None
    assert introducer_build.read(introducer_build.of_folder(INTRODUCER))


@pytest.mark.parametrize("value", [None, 5, "", "x" * 16, "0" * 15, "0" * 17, ["0" * 16]])
def test_only_a_checksum_is_taken_from_an_introducer(value):
    assert introducer_build.read(value) is None
