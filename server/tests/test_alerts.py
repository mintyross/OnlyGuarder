import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.main import create_app

TOKEN = "alert-test-token"
ADMIN = "correct-horse-battery"
BOT_TOKEN = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdef"


@pytest.fixture
def sent(monkeypatch):
    """Records what the Telegram sender would send, without any network call."""
    calls = []
    monkeypatch.setattr(main, "send_telegram", lambda token, chat, text: calls.append((token, chat, text)))
    return calls


@pytest.fixture
def client(tmp_path):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False)
    app.state.database = tmp_path / "onlyguarder.sqlite3"
    http = TestClient(app)
    assert http.post("/admin/login", json={"password": ADMIN}).status_code == 200
    return http


def set_up_telegram(app):
    with closing(sqlite3.connect(app.state.database)) as db, db:
        rows = [("telegram_bot_token", BOT_TOKEN), ("telegram_chat_id", "42")]
        db.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", rows)


def send_strong_event(client):
    return client.post(
        "/guards/guard-1/events",
        json={"started_at": 3000.0, "ended_at": 3002.0, "score": 1.0},
        headers={"X-Guard-Token": TOKEN},
    )


def test_telegram_gets_the_alert_when_no_phone_can(client, sent):
    set_up_telegram(client.app)
    assert send_strong_event(client).status_code == 200
    assert len(sent) == 1
    token, chat, text = sent[0]
    assert (token, chat) == (BOT_TOKEN, "42")
    assert "Motion: guard-1" in text


def test_nothing_is_sent_without_telegram(client, sent):
    assert send_strong_event(client).status_code == 200
    assert sent == []


def test_failed_telegram_does_not_reject_the_event(client, monkeypatch):
    def broken_telegram(token, chat, text):
        raise OSError("telegram is down")

    monkeypatch.setattr(main, "send_telegram", broken_telegram)
    set_up_telegram(client.app)
    response = send_strong_event(client)
    assert response.status_code == 200
    assert response.json()["duplicate"] is False


def test_the_settings_neither_show_nor_change_telegram(client):
    set_up_telegram(client.app)
    # A page from before this version still sends these
    old = {"ntfy_url": "https://ntfy.example.net/x", "telegram_chat_id": "", "telegram_bot_token": ""}
    saved = client.put("/admin/settings", json={"alert_min_score": 0.5, **old})
    assert saved.status_code == 200
    assert "ntfy" not in saved.text and BOT_TOKEN not in saved.text
    assert client.get("/admin/telegram").json()["is_on"] is True
