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
    http = TestClient(app)
    assert http.post("/admin/login", json={"password": ADMIN}).status_code == 200
    return http


def save_settings(client, **changes):
    current = client.get("/admin/settings").json()
    body = {
        "quota_bytes": current["quota_bytes"],
        "ntfy_url": current["ntfy_url"],
        "alert_min_score": current["alert_min_score"],
    }
    body.update(changes)
    return client.put("/admin/settings", json=body)


def send_strong_event(client):
    return client.post(
        "/guards/guard-1/events",
        json={"started_at": 3000.0, "ended_at": 3002.0, "score": 1.0},
        headers={"X-Guard-Token": TOKEN},
    )


def test_telegram_gets_the_alert_when_ntfy_is_not_set(client, sent):
    save_settings(client, telegram_bot_token=BOT_TOKEN, telegram_chat_id="42")
    assert send_strong_event(client).status_code == 200
    assert len(sent) == 1
    token, chat, text = sent[0]
    assert (token, chat) == (BOT_TOKEN, "42")
    assert "Motion: guard-1" in text


def test_telegram_is_the_fallback_when_ntfy_fails(client, sent, monkeypatch):
    def broken_ntfy(url):
        def send(title, message):
            raise OSError("ntfy is down")
        return send

    monkeypatch.setattr(main, "ntfy_sender", broken_ntfy)
    save_settings(client, ntfy_url="https://ntfy.example.net/topic", telegram_bot_token=BOT_TOKEN, telegram_chat_id="42")
    assert send_strong_event(client).status_code == 200
    assert len(sent) == 1


def test_telegram_is_not_used_while_ntfy_works(client, sent, monkeypatch):
    delivered = []
    monkeypatch.setattr(main, "ntfy_sender", lambda url: lambda title, message: delivered.append(title))
    save_settings(client, ntfy_url="https://ntfy.example.net/topic", telegram_bot_token=BOT_TOKEN, telegram_chat_id="42")
    send_strong_event(client)
    assert len(delivered) == 1
    assert sent == []


def test_failed_telegram_does_not_reject_the_event(client, monkeypatch):
    def broken_telegram(token, chat, text):
        raise OSError("telegram is down")

    monkeypatch.setattr(main, "send_telegram", broken_telegram)
    save_settings(client, telegram_bot_token=BOT_TOKEN, telegram_chat_id="42")
    response = send_strong_event(client)
    assert response.status_code == 200
    assert response.json()["duplicate"] is False


def test_settings_never_return_the_bot_token(client):
    save_settings(client, telegram_bot_token=BOT_TOKEN, telegram_chat_id="42")
    saved = client.get("/admin/settings").json()
    assert saved["telegram_bot_token_set"] is True
    assert saved["telegram_chat_id"] == "42"
    assert BOT_TOKEN not in str(saved)


def test_omitting_the_token_keeps_the_saved_one(client):
    save_settings(client, telegram_bot_token=BOT_TOKEN, telegram_chat_id="42")
    save_settings(client, telegram_chat_id="43")
    saved = client.get("/admin/settings").json()
    assert saved["telegram_bot_token_set"] is True
    assert saved["telegram_chat_id"] == "43"


def test_empty_token_removes_the_saved_one(client):
    save_settings(client, telegram_bot_token=BOT_TOKEN)
    save_settings(client, telegram_bot_token="")
    assert client.get("/admin/settings").json()["telegram_bot_token_set"] is False


def test_malformed_token_is_rejected(client):
    response = save_settings(client, telegram_bot_token="not-a-token")
    assert response.status_code == 422


def test_chat_id_must_be_a_number(client):
    response = save_settings(client, telegram_chat_id="my chat")
    assert response.status_code == 422
