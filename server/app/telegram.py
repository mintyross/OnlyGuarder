"""
Telegram, the second way for alerts, and its setup.

An admin makes a bot in Telegram and gives its token to the server. The server then shows a link with a code that works
once. Whoever opens the link and presses Start sends the code to the bot, and that chat gets the alerts from then on.
Without the code, anybody who finds the bot could do this. The token is saved only when a first message has arrived, and
it is never shown or logged. Only text is sent this way, never footage.
"""

import json
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Callable, Optional

from app import keys

API = "https://api.telegram.org"
ANSWERS_S = 10
SETUP_S = 15 * 60
TOKEN_PATTERN = r"^\d{3,20}:[A-Za-z0-9_-]{30,100}$"
# Without letters and digits that look alike, because the code can also be typed
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
UPDATES_AT_ONCE = 100
NAME_LENGTH = 64

TOKEN, CHAT, BOT_NAME, CHAT_NAME = "telegram_bot_token", "telegram_chat_id", "telegram_bot_name", "telegram_chat_name"


class TelegramError(Exception):
    """code is the one of Telegram's answer, or 0 when there was no answer."""

    def __init__(self, code: int) -> None:
        super().__init__(f"Telegram answered with {code}" if code else "Telegram did not answer")
        self.code = code


class Refused(Exception):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


def call(token: str, method: str, **values: object) -> object:
    request = urllib.request.Request(
        f"{API}/bot{token}/{method}",
        data=json.dumps(values).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # The address holds the token, so no error of the request may be passed on
    try:
        with urllib.request.urlopen(request, timeout=ANSWERS_S) as reply:
            return json.load(reply)["result"]
    except urllib.error.HTTPError as error:
        code = error.code
    except (OSError, ValueError, KeyError, TypeError):
        code = 0
    raise TelegramError(code)


def send_telegram(bot_token: str, chat_id: str, text: str) -> None:
    call(bot_token, "sendMessage", chat_id=chat_id, text=text[:4000])


def plain(value: object) -> str:
    """Names come from Telegram, where everybody chooses their own."""
    text = "".join(letter for letter in str(value or "") if letter.isprintable())
    return text.strip()[:NAME_LENGTH]


def explain(error: TelegramError) -> str:
    return {
        0: "Telegram cannot be reached. Check the internet connection of the server.",
        400: "Telegram does not know the chat any more. Set up Telegram again.",
        401: "Telegram does not accept the bot any more. Set up Telegram again.",
        403: "The bot may not write to you. Open its chat in Telegram and press Start or Restart.",
        404: "Telegram does not accept the bot any more. Set up Telegram again.",
        409: "Another program uses this bot. Make a new bot, only for OnlyGuarder.",
        429: "Telegram asks to wait a little. Try again in a minute.",
    }.get(error.code, "Telegram did not accept the message. Try again later.")


@dataclass
class Setup:
    token: str
    bot: str
    code: str
    ends_at: float
    next_update: int = 0
    # Known when the code has arrived but the first message could not be sent yet
    chat: Optional[dict] = None
    problem: str = ""


class Telegram:
    """
    open_db opens the database and commits at its end. note_change tells all admins what one of them changed. send is
    the sender of the alerts.
    """

    def __init__(
        self,
        open_db: Callable[[], "AbstractContextManager[sqlite3.Connection]"],
        note_change: Callable[[str, str, str], object],
        send: Callable[[str, str, str], None],
    ) -> None:
        self.open_db = open_db
        self.note_change = note_change
        self.send = send
        self.lock = threading.Lock()
        self.setup: Optional[Setup] = None

    def saved(self) -> dict:
        with self.open_db() as db:
            return {name: keys.read_setting(db, name) or "" for name in (TOKEN, CHAT, BOT_NAME, CHAT_NAME)}

    def describe(self) -> dict:
        saved, setup = self.saved(), self.setup
        if setup is not None and time.time() > setup.ends_at:
            setup = None
        return {
            "is_on": bool(saved[TOKEN] and saved[CHAT]),
            "bot": saved[BOT_NAME],
            "chat": saved[CHAT_NAME],
            "setup": setup and {
                "bot": setup.bot, "code": setup.code, "seconds_left": int(setup.ends_at - time.time()), "problem": setup.problem,
            },
        }

    def start(self, token: str) -> None:
        """Checks the token with Telegram. A saved bot stays in use until the new one works."""
        try:
            me = call(token, "getMe")
            # A bot with such an address gives its messages to somebody else
            is_used = bool(call(token, "getWebhookInfo").get("url"))
            bot = me["username"]
        except TelegramError as error:
            if error.code in (400, 401, 404):
                raise Refused(400, "Telegram does not know this token. Copy the whole message of BotFather again.")
            raise Refused(502, explain(error))
        except (AttributeError, KeyError, TypeError):
            raise Refused(502, explain(TelegramError(-1)))
        if is_used:
            raise Refused(409, explain(TelegramError(409)))
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
        with self.lock:
            self.setup = Setup(token, plain(bot), code, time.time() + SETUP_S)

    def stop(self) -> None:
        with self.lock:
            self.setup = None

    def look(self, username: str) -> None:
        """The page asks for this every few seconds. Looks whether the code has reached the bot, and ends the setup then."""
        with self.lock:
            setup = self.setup
            if setup is None:
                return
            if time.time() > setup.ends_at:
                self.setup = None
                return
            try:
                setup.chat = self.find_chat(setup) or setup.chat
                if setup.chat is None:
                    setup.problem = ""
                    return
                chat_id, name = str(setup.chat["id"]), plain(setup.chat.get("first_name") or setup.chat.get("title"))
                self.send(setup.token, chat_id, "OnlyGuarder works here now.\nAn alert comes here when no phone has confirmed it.")
            except TelegramError as error:
                setup.problem = explain(error)
                return
            # Before anything is saved, so a changed chat cannot keep this message from arriving
            self.note_change(username, "Telegram set up", f"Alerts that no phone confirms go to {name or 'a chat'} in Telegram.")
            self.save({TOKEN: setup.token, CHAT: chat_id, BOT_NAME: setup.bot, CHAT_NAME: name})
            self.setup = None

    def find_chat(self, setup: Setup) -> Optional[dict]:
        """The chat that has sent the code. A bot that is not new can have many older messages."""
        wanted = re.compile(rf"(/start(@\w+)?\s+)?{setup.code}", re.IGNORECASE)
        while True:
            updates = call(
                setup.token, "getUpdates", offset=setup.next_update, limit=UPDATES_AT_ONCE, timeout=0, allowed_updates=["message"],
            )
            for update in updates:
                setup.next_update = update["update_id"] + 1
                message = update.get("message") or {}
                if wanted.fullmatch(str(message.get("text", "")).strip()):
                    return message["chat"]
            if len(updates) < UPDATES_AT_ONCE:
                return None

    def test(self) -> None:
        saved = self.saved()
        if not (saved[TOKEN] and saved[CHAT]):
            raise Refused(409, "Telegram is not set up.")
        try:
            self.send(saved[TOKEN], saved[CHAT], "This is a test of OnlyGuarder. Alerts reach you here.")
        except TelegramError as error:
            raise Refused(502, explain(error))

    def remove(self, username: str) -> None:
        self.stop()
        if any(self.saved().values()):
            self.note_change(username, "Telegram removed", "Alerts that no phone confirms are only shown in the viewer now.")
            self.save({TOKEN: "", CHAT: "", BOT_NAME: "", CHAT_NAME: ""})

    def save(self, values: dict) -> None:
        with self.open_db() as db:
            db.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", list(values.items()))
