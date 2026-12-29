"""
The short checksum of the introducer's code, which tells whether the one at Cloudflare is older than this server's copy.

introducer/steps.js makes the same checksum for the upload, and the introducer reports it with every connection. Line
endings do not count, because a copy on Windows has different ones. Both are tested with tests/build_example.json.
"""
import hashlib
import re
from pathlib import Path
from typing import Optional

FORM = re.compile(r"[0-9a-f]{16}")


def checksum(files: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for name in sorted(files):
        text = files[name].replace("\r\n", "\n").encode()
        digest.update(f"{name}\n{len(text)}\n".encode() + text)
    return digest.hexdigest()[:16]


def of_folder(folder: Path) -> Optional[str]:
    """None when there is no complete copy, for example after an update from a version that did not copy it."""
    try:
        paths = [folder / "wrangler.jsonc", *(path for part in ("src", "page") for path in (folder / part).iterdir())]
        # Bytes, because reading as text would change single line endings too
        return checksum({path.relative_to(folder).as_posix(): path.read_bytes().decode() for path in paths})
    except (OSError, UnicodeDecodeError):
        return None


def read(value: object) -> Optional[str]:
    """What an introducer reports, if it is a checksum."""
    return value if isinstance(value, str) and FORM.fullmatch(value) else None
