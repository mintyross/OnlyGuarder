import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from contextlib import closing
from pathlib import Path

import pytest

from app.main import create_app

SERVER_DIR = Path(__file__).resolve().parents[1]
NEW_PACKAGES = ("cryptography", "websockets")

# Starts the real server in a process where the packages cannot be loaded, and notes every try to load one
SERVER_WITHOUT_PACKAGES = """
import sys
from pathlib import Path

names, notes, *arguments = sys.argv[1:]

class Missing:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in names.split(","):
            with open(notes, "a") as file:
                file.write(name + "\\n")
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)

sys.meta_path.insert(0, Missing())
from app import serve
serve.main(arguments)
"""


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def wait_for_server(process, url):
    for _ in range(300):
        assert process.poll() is None, "the server stopped"
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except OSError:
            time.sleep(0.1)
    pytest.fail("the server did not answer")


def upload(url):
    boundary = "part-of-the-upload"
    fields = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in (("started_at", "1000.0"), ("ended_at", "1060.0"))
    )
    file_head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="segment.mp4"\r\n'
        "Content-Type: video/mp4\r\n\r\n"
    )
    body = (fields + file_head).encode() + b"fake-mp4" + f"\r\n--{boundary}--\r\n".encode()
    headers = {"X-Guard-Token": "token-1", "Content-Type": f"multipart/form-data; boundary={boundary}"}
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=30) as reply:
        return reply.status


def test_server_starts_and_records_without_the_new_packages(tmp_path):
    data_dir = tmp_path / "server-data"
    create_app(data_dir=data_dir, guard_tokens={"guard-1": "token-1"})
    notes = tmp_path / "tried-to-load"
    port = free_port()
    with open(tmp_path / "output", "wb") as output:
        process = subprocess.Popen(
            [
                sys.executable, "-c", SERVER_WITHOUT_PACKAGES, ",".join(NEW_PACKAGES), str(notes),
                "--data-dir", str(data_dir), "--host", "127.0.0.1", "--port", str(port),
            ],
            cwd=SERVER_DIR, stdout=output, stderr=subprocess.STDOUT,
        )
        try:
            wait_for_server(process, f"http://127.0.0.1:{port}/admin/status")
            assert upload(f"http://127.0.0.1:{port}/guards/guard-1/segments") == 200
        finally:
            process.terminate()
            process.wait(timeout=10)
    with closing(sqlite3.connect(data_dir / "onlyguarder.sqlite3")) as db:
        assert db.execute("SELECT guard_id, started_at FROM segments").fetchall() == [("guard-1", 1000.0)]
    # They are loaded only when a feature uses them, so an installed but faulty package cannot stop the server
    assert not notes.exists(), notes.read_text()


@pytest.mark.needs_package("cryptography", "websockets")
def test_new_packages_can_be_loaded():
    import cryptography.hazmat.primitives.asymmetric.ec  # noqa: F401
    import websockets.asyncio.client  # noqa: F401


@pytest.mark.parametrize(
    "required, package, exit_code, outcome",
    [
        ("", "package_that_does_not_exist", 0, "1 skipped"),
        ("1", "package_that_does_not_exist", 1, "1 error"),
        ("1", "json", 0, "1 passed"),
    ],
)
def test_missing_package_skips_at_home_and_fails_in_ci(tmp_path, required, package, exit_code, outcome):
    test_file = tmp_path / "test_example.py"
    test_file.write_text(f"import pytest\n\n@pytest.mark.needs_package({package!r})\ndef test_example():\n    pass\n")
    environment = {
        **os.environ,
        "ONLYGUARDER_REQUIRE_PACKAGES": required,
        "PYTHONPATH": os.pathsep.join([str(SERVER_DIR), str(SERVER_DIR / "tests")]),
    }
    result = subprocess.run(
        [
            sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "conftest",
            "-c", str(SERVER_DIR / "pytest.ini"), "--rootdir", str(tmp_path),
            # Else pytest looks through the shared folder for temporary files, where other programs delete theirs
            "--confcutdir", str(tmp_path), str(test_file),
        ],
        cwd=tmp_path, env=environment, capture_output=True, text=True,
    )
    assert result.returncode == exit_code, result.stdout + result.stderr
    assert outcome in result.stdout


def test_ci_requires_the_packages():
    workflow = SERVER_DIR.parent / ".github" / "workflows" / "ci.yml"
    if (SERVER_DIR.parent / "release.json").exists():
        pytest.skip("the package of a release has no workflows")
    text = workflow.read_text(encoding="utf-8")
    server_job, introducer_job = text.split("\n  introducer:\n")
    assert 'ONLYGUARDER_REQUIRE_PACKAGES: "1"' in server_job
    assert 'ONLYGUARDER_REQUIRE_PACKAGES: "1"' in introducer_job
    assert 'ONLYGUARDER_REQUIRE_INTRODUCER: "1"' in introducer_job
