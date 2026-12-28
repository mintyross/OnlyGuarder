import subprocess
import sys
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]


def test_real_passwords_keep_their_full_strength():
    """Asks a new Python process, because conftest.py makes the passwords quick in this one."""
    code = "from app import main; print(main.hash_password('any-password')); print(main.UNUSED_PASSWORD_HASH)"
    result = subprocess.run([sys.executable, "-c", code], cwd=SERVER_DIR, capture_output=True, text=True, check=True)
    strengths = [line.split("$")[:2] for line in result.stdout.split()]
    # The unused one must cost the same, or the time of an answer would reveal which names exist
    assert strengths == [["pbkdf2_sha256", "200000"]] * 2
