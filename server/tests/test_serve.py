from fastapi import FastAPI

from app import serve


def test_serve_listens_on_all_addresses_by_default(tmp_path, monkeypatch):
    started = {}

    def fake_run(app, host, port, ws):
        started.update(app=app, host=host, port=port)

    monkeypatch.setattr(serve.uvicorn, "run", fake_run)
    serve.main(["--data-dir", str(tmp_path)])
    assert isinstance(started["app"], FastAPI)
    assert started["host"] == "0.0.0.0"
    assert started["port"] == 8000


def test_serve_takes_port_from_arguments(tmp_path, monkeypatch):
    started = {}
    monkeypatch.setattr(serve.uvicorn, "run", lambda app, host, port, ws: started.update(port=port))
    serve.main(["--data-dir", str(tmp_path), "--port", "9000"])
    assert started["port"] == 9000


def test_serve_requires_a_data_folder(monkeypatch, capsys):
    monkeypatch.setattr(serve.uvicorn, "run", lambda *a, **k: None)
    try:
        serve.main([])
    except SystemExit as exit_info:
        assert exit_info.code == 2
    assert "--data-dir" in capsys.readouterr().err
