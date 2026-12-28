"""Creates a one-time code for an admin who cannot log in: python -m app.recover --data-dir PATH."""

import argparse
import secrets
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Callable, Optional

from app.main import RECOVERY_CODE_TTL_S, hash_recovery_code

# Letters and digits that look alike are left out, because the code is typed by hand
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
CODE_GROUPS = 4
CODE_GROUP_LENGTH = 4


def admin_accounts(db: sqlite3.Connection) -> list:
    return db.execute("SELECT id, username FROM users WHERE is_admin = 1 ORDER BY username COLLATE NOCASE").fetchall()


def create_code(db: sqlite3.Connection, user_id: int) -> str:
    """Stores only the hash of the code. A new code replaces an older one of the same account."""
    code = "-".join(
        "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_GROUP_LENGTH)) for _ in range(CODE_GROUPS)
    )
    now = time.time()
    with db:
        db.execute("DELETE FROM admin_recovery WHERE user_id = ? OR expires_at <= ?", (user_id, now))
        db.execute(
            "INSERT INTO admin_recovery (code_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (hash_recovery_code(code), user_id, now + RECOVERY_CODE_TTL_S),
        )
    return code


def choose_account(accounts: list, ask: Callable[[str], str]) -> tuple:
    print("Admin accounts:")
    for number, (_, username) in enumerate(accounts, start=1):
        print(f"  {number}. {username}")
    while True:
        answer = ask(f"Which account do you want to recover? Type a number from 1 to {len(accounts)}: ").strip()
        if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(accounts):
            return accounts[int(answer) - 1]
        print("That is not one of the numbers.")


def recover(data_dir: Path, ask: Callable[[str], str] = input) -> int:
    path = data_dir / "onlyguarder.sqlite3"
    if not path.is_file():
        print(f"No OnlyGuarder database was found in {data_dir}.", file=sys.stderr)
        return 1
    with closing(sqlite3.connect(path)) as db:
        accounts = admin_accounts(db)
        if not accounts:
            print("There is no admin account yet. Open /admin in a browser and create it with the setup code.")
            return 1
        try:
            user_id, username = choose_account(accounts, ask)
        except (EOFError, KeyboardInterrupt):
            print("\nStopped. Nothing was changed.")
            return 1
        code = create_code(db, user_id)
    print()
    print(f"Recovery code for {username}: {code}")
    print(f"It works once, for {RECOVERY_CODE_TTL_S // 60} minutes.")
    print("In the viewer at home, open \"I can't log in\" below the login form and enter it there.")
    return 0


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="Create a one-time code for an admin who cannot log in.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder with the database")
    return recover(parser.parse_args(argv).data_dir)


if __name__ == "__main__":
    sys.exit(main())
