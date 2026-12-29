import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from fastapi import FastAPI

from app import serve


def test_serve_listens_on_all_addresses_by_default(tmp_path, monkeypatch):
    started = {}

    def fake_run(app, host, port, **options):
        started.update(app=app, host=host, port=port)

    monkeypatch.setattr(serve.uvicorn, "run", fake_run)
    serve.main(["--data-dir", str(tmp_path)])
    assert isinstance(started["app"], FastAPI)
    assert started["host"] == "0.0.0.0"
    assert started["port"] == 8000


def test_serve_takes_port_from_arguments(tmp_path, monkeypatch):
    started = {}
    monkeypatch.setattr(serve.uvicorn, "run", lambda app, host, port, **options: started.update(port=port))
    serve.main(["--data-dir", str(tmp_path), "--port", "9000"])
    assert started["port"] == 9000


def test_serve_requires_a_data_folder(monkeypatch, capsys):
    monkeypatch.setattr(serve.uvicorn, "run", lambda *a, **k: None)
    try:
        serve.main([])
    except SystemExit as exit_info:
        assert exit_info.code == 2
    assert "--data-dir" in capsys.readouterr().err


def test_a_stalled_upload_does_not_keep_the_server_from_stopping(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    options = ["--data-dir", str(tmp_path), "--host", "127.0.0.1", "--port", str(port)]
    on_windows = sys.platform == "win32"
    process = subprocess.Popen(
        [sys.executable, "-c", f"from app import serve; serve.STOP_WITHIN_S = 1; serve.main({options!r})"],
        cwd=Path(__file__).parents[1], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if on_windows else 0,
    )
    try:
        ends = time.monotonic() + 60
        while True:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).close()
                break
            except OSError:
                assert process.poll() is None and time.monotonic() < ends, "the server did not start"
                time.sleep(0.1)
        with socket.create_connection(("127.0.0.1", port)) as upload:
            # The rest of the body never comes
            upload.sendall(b"POST /login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 1000\r\n\r\n{")
            time.sleep(0.5)
            process.send_signal(signal.CTRL_BREAK_EVENT if on_windows else signal.SIGTERM)
            process.wait(timeout=20)
    finally:
        process.kill()
        process.wait()
