"""The setup of Telegram against a small Telegram of its own on this computer."""

import json
import logging
import sqlite3
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app import telegram
from app.main import create_app

ADMIN = "correct-horse-battery"
GOOD = "123456789:AAExampleExampleExampleExample_1234"
OTHER = "987654321:AAExampleExampleExampleExample_5678"
PATH = "/admin/telegram"


class PlayedTelegram:
    """Knows two bots, keeps the messages to them, and answers with an error where fails says so."""

    def __init__(self):
        self.bots = {GOOD: "my_home_bot", OTHER: "other_home_bot"}
        self.updates, self.sent, self.asked, self.fails, self.webhook = [], [], [], {}, ""
        played = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                values = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                token, method = self.path.removeprefix("/bot").split("/")
                code = played.fails.get(method) or (200 if token in played.bots else 401)
                body = {"ok": code == 200, "result": played.answer(token, method, values) if code == 200 else None}
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, token, method, values):
        self.asked.append(method)
        if method == "getMe":
            return {"username": self.bots[token]}
        if method == "getWebhookInfo":
            return {"url": self.webhook}
        if method == "getUpdates":
            return [update for update in self.updates if update["update_id"] >= values["offset"]][: values["limit"]]
        self.sent.append((token, values["chat_id"], values["text"]))
        return {}

    def says(self, text, chat=42, **names):
        message = {"text": text, "chat": {"id": chat, **(names or {"first_name": "Kim"})}}
        self.updates.append({"update_id": len(self.updates) + 1, "message": message})


@pytest.fixture
def played(monkeypatch):
    played = PlayedTelegram()
    monkeypatch.setattr(telegram, "API", played.address)
    yield played
    played.server.shutdown()
    played.server.server_close()


def build(folder, notify):
    app = create_app(data_dir=folder, admin_password=ADMIN, admins_need_second_factor=False, notify=notify)
    app.state.database = folder / "onlyguarder.sqlite3"
    return app


@pytest.fixture
def pushed():
    return []


@pytest.fixture
def app(tmp_path, pushed):
    return build(tmp_path, lambda title, message: pushed.append((title, message)))


@pytest.fixture
def admin(app):
    client = TestClient(app)
    assert client.post("/login", json={"username": "admin", "password": ADMIN}).status_code == 200
    return client


def query(app, sql, *values):
    with closing(sqlite3.connect(app.state.database)) as db, db:
        return db.execute(sql, values).fetchall()


def begin(admin, token=GOOD):
    reply = admin.post(f"{PATH}/setup", json={"token": token})
    assert reply.status_code == 200, reply.text
    return reply.json()["setup"]["code"]


def look(admin):
    return admin.post(f"{PATH}/setup/look").json()


def set_up(admin, played, **options):
    played.says(f"/start {begin(admin, **options)}")
    assert look(admin)["is_on"]


def test_the_way_to_a_working_telegram(app, admin, played, pushed):
    assert admin.get(PATH).json() == {"is_on": False, "bot": "", "chat": "", "setup": None}
    code = begin(admin)
    shown = admin.get(PATH).json()
    assert shown["setup"]["bot"] == "my_home_bot" and shown["setup"]["seconds_left"] > 800
    # Nobody has pressed Start yet
    assert look(admin)["setup"]["code"] == code
    played.says(f"/start {code}")
    assert look(admin) == {"is_on": True, "bot": "my_home_bot", "chat": "Kim", "setup": None}
    [(token, chat, text)] = played.sent
    assert (token, chat) == (GOOD, "42") and "OnlyGuarder works here now" in text
    assert [title for title, _ in pushed] == ["Telegram set up"]
    assert "Kim" in pushed[0][1] and "admin" in pushed[0][1]


@pytest.mark.parametrize("text", ["/start {}", "/start@my_home_bot {}", "{}", " {} "])
def test_the_code_can_come_from_the_link_or_be_typed(admin, played, text):
    played.says(text.format(begin(admin)).swapcase() if text == "{}" else text.format(begin(admin)))
    assert look(admin)["is_on"]


def test_only_the_code_chooses_the_chat(admin, played):
    played.says("/start", chat=1)
    code = begin(admin)
    for text in ("/start", "/start ABCDEFGH", f"/start {code}X", f"my code is {code}", ""):
        played.says(text, chat=2)
    played.updates.append({"update_id": len(played.updates) + 1, "message": {"chat": {"id": 3}, "photo": []}})
    assert not look(admin)["is_on"]
    played.says(f"/start {code}", chat=-100, title="Family")
    assert look(admin)["chat"] == "Family"
    assert [chat for _, chat, _ in played.sent] == ["-100"]


def test_the_code_is_found_behind_many_older_messages(admin, played):
    for _ in range(250):
        played.says("hello", chat=5)
    played.says(f"/start {begin(admin)}")
    assert look(admin)["is_on"]
    assert played.asked.count("getUpdates") == 3


def test_a_code_ends(admin, played, monkeypatch):
    monkeypatch.setattr(telegram, "SETUP_S", -1)
    begun = admin.post(f"{PATH}/setup", json={"token": GOOD})
    assert begun.json()["setup"] is None
    assert look(admin) == {"is_on": False, "bot": "", "chat": "", "setup": None}
    assert "getUpdates" not in played.asked


def test_stop_forgets_the_token(app, admin, played):
    code = begin(admin)
    assert admin.delete(f"{PATH}/setup").json()["setup"] is None
    played.says(f"/start {code}")
    assert not look(admin)["is_on"] and played.sent == []


@pytest.mark.parametrize("token", ["", "abc", "123456789", f"{GOOD} ", f"{GOOD}/getMe", f"{GOOD}?x", "x" * 200])
def test_only_a_token_is_put_into_the_address(admin, played, token):
    assert admin.post(f"{PATH}/setup", json={"token": token}).status_code == 422
    assert played.asked == []


def test_a_token_that_telegram_does_not_know(admin, played):
    reply = admin.post(f"{PATH}/setup", json={"token": GOOD.replace("1234", "9999")})
    assert reply.status_code == 400 and "does not know this token" in reply.json()["detail"]


def test_a_bot_of_another_program_is_not_taken(admin, played):
    played.webhook = "https://example.net/hook"
    reply = admin.post(f"{PATH}/setup", json={"token": GOOD})
    assert reply.status_code == 409 and "Make a new bot" in reply.json()["detail"]


def test_no_answer_from_telegram(admin, monkeypatch):
    monkeypatch.setattr(telegram, "API", "http://127.0.0.1:9")
    reply = admin.post(f"{PATH}/setup", json={"token": GOOD})
    assert reply.status_code == 502 and "cannot be reached" in reply.json()["detail"]


def test_a_problem_on_the_way_is_shown_and_passes(admin, played):
    code = begin(admin)
    played.fails["getUpdates"] = 502
    assert "did not accept" in look(admin)["setup"]["problem"]
    played.fails.clear()
    assert look(admin)["setup"]["problem"] == ""
    # Nothing is saved while no message has arrived
    played.says(f"/start {code}")
    played.fails["sendMessage"] = 403
    shown = look(admin)
    assert not shown["is_on"] and "press Start" in shown["setup"]["problem"]


def test_a_failed_first_message_is_tried_again(admin, played):
    code = begin(admin)
    played.says(f"/start {code}")
    played.fails["sendMessage"] = 500
    assert not look(admin)["is_on"]
    played.fails.clear()
    # Nobody has to press Start again
    assert look(admin)["is_on"]


def test_the_old_bot_works_until_the_new_one_does_and_is_told_first(tmp_path, played):
    saved_then = []
    saved = lambda: query(app, "SELECT value FROM settings WHERE key = ?", telegram.TOKEN)
    app = build(tmp_path, lambda *_: saved_then.append(saved()))
    admin = TestClient(app)
    admin.post("/login", json={"username": "admin", "password": ADMIN})
    set_up(admin, played)
    code = begin(admin, OTHER)
    assert admin.get(PATH).json()["bot"] == "my_home_bot" and saved() == [(GOOD,)]
    played.says(f"/start {code}", chat=43)
    assert look(admin)["bot"] == "other_home_bot" and saved() == [(OTHER,)]
    # What was saved when each message about a change left
    assert saved_then == [[], [(GOOD,)]]


def test_the_test_message(admin, played):
    assert admin.post(f"{PATH}/test").status_code == 409
    set_up(admin, played)
    assert admin.post(f"{PATH}/test").json()["is_on"]
    assert "This is a test" in played.sent[-1][2]
    for code, words in ((401, "Set up Telegram again"), (403, "press Start"), (429, "wait")):
        played.fails["sendMessage"] = code
        reply = admin.post(f"{PATH}/test")
        assert reply.status_code == 502 and words in reply.json()["detail"]


def test_removing_it(app, admin, played, pushed):
    set_up(admin, played)
    pushed.clear()
    assert admin.delete(PATH).json() == {"is_on": False, "bot": "", "chat": "", "setup": None}
    assert [title for title, _ in pushed] == ["Telegram removed"]
    assert GOOD not in str(query(app, "SELECT * FROM settings"))
    # Nothing is left to remove, so nobody is told again
    admin.delete(PATH)
    assert len(pushed) == 1


def test_the_token_is_never_shown_or_logged(app, admin, played, caplog):
    caplog.set_level(logging.DEBUG)
    secret = GOOD.split(":")[1]
    replies = [admin.post(f"{PATH}/setup", json={"token": GOOD})]
    played.fails["getUpdates"] = 500
    replies.append(admin.post(f"{PATH}/setup/look"))
    played.fails.clear()
    played.says(f"/start {replies[0].json()['setup']['code']}")
    replies += [admin.post(f"{PATH}/setup/look"), admin.get(PATH), admin.get("/admin/settings"), admin.get("/notifications")]
    played.fails["sendMessage"] = 401
    replies.append(admin.post(f"{PATH}/test"))
    assert query(app, "SELECT value FROM settings WHERE key = ?", telegram.TOKEN) == [(GOOD,)]
    assert all(secret not in reply.text for reply in replies)
    assert secret not in caplog.text


def test_names_from_telegram_are_plain_and_short(admin, played):
    played.says(f"/start {begin(admin)}", first_name="Kim\n\u202e" + "x" * 200)
    assert look(admin)["chat"] == ("Kim" + "x" * 200)[: telegram.NAME_LENGTH]


def test_only_admins_with_a_recent_check(app, admin, played):
    set_up(admin, played)
    admin.post("/admin/users", json={"username": "guest", "password": "viewer-password-1"})
    guest = TestClient(app)
    assert guest.post("/login", json={"username": "guest", "password": "viewer-password-1"}).status_code == 200
    requests = [
        ("GET", PATH, None), ("POST", f"{PATH}/setup", {"token": OTHER}), ("POST", f"{PATH}/setup/look", None),
        ("DELETE", f"{PATH}/setup", None), ("POST", f"{PATH}/test", None), ("DELETE", PATH, None),
    ]
    for method, path, body in requests:
        assert guest.request(method, path, json=body).status_code == 403
        assert TestClient(app).request(method, path, json=body).status_code == 401
    query(app, "UPDATE sessions SET verified_at = 1")
    assert admin.post(f"{PATH}/setup", json={"token": OTHER}).status_code == 428
    assert admin.delete(PATH).status_code == 428
    assert admin.get(PATH).json()["bot"] == "my_home_bot"


# The end of ntfy


def save_ntfy(app):
    query(app, "INSERT OR REPLACE INTO settings (key, value) VALUES ('ntfy_url', 'https://ntfy.example.net/x')")


def test_the_end_of_ntfy_is_told_once_when_nothing_is_left(app, admin, pushed):
    app.state.end_ntfy()
    assert pushed == []
    save_ntfy(app)
    app.state.end_ntfy()
    app.state.end_ntfy()
    [(title, message)] = pushed
    assert title == "Alerts have no second way" and "Set up Telegram" in message
    assert query(app, "SELECT * FROM settings WHERE key = 'ntfy_url'") == []


def test_the_end_of_ntfy_is_quiet_when_telegram_is_set_up(app, admin, played, pushed):
    set_up(admin, played)
    pushed.clear()
    save_ntfy(app)
    app.state.end_ntfy()
    assert pushed == []
    assert query(app, "SELECT * FROM settings WHERE key = 'ntfy_url'") == []
