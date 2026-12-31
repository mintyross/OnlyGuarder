"""Prints the notes of one version from CHANGELOG.md, for the text of its release.

python .github/release_notes.py "Guard 1.0.0"

It fails when the version has no notes, so nothing is published without them.
"""
import pathlib
import re
import sys

CHANGELOG = pathlib.Path(__file__).parents[1] / "CHANGELOG.md"


def notes_of(text: str, version: str) -> str:
    """The lines below the heading of [version], up to the next version. The heading may go on after a comma."""
    found = re.search(rf"^## {re.escape(version)}(?:,[^\n]*)?\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not found or not found[1].strip():
        sys.exit(f"CHANGELOG.md has no notes for {version}")
    if "not released yet" in found[0].splitlines()[0]:
        sys.exit(f"CHANGELOG.md still says that {version} is not released yet")
    return found[1].strip() + "\n"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(notes_of(CHANGELOG.read_text(encoding="utf-8"), sys.argv[1]), end="")
