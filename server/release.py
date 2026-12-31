"""
The released versions of the server: builds the package of one, and finds and loads the newest one.

A release has the tag server-vX.Y.Z and two files. OnlyGuarder-Server.tar.gz holds what a home needs, with its tests, and
release.json tells the version, the commit, its time and the checksum of the package.

    python release.py build 1.2.3 FOLDER          run by server-release.yml, in a clone of the repository
    python release.py newest REPOSITORY FOLDER    run by update.sh. Writes release.json there
    python release.py load REPOSITORY FOLDER      loads and checks the package that release.json there names

It needs nothing but Python, because the updater runs it as root before anything of the new version is trusted.
"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

PACKAGE = "OnlyGuarder-Server.tar.gz"
FACTS = "release.json"
FOLDER = "OnlyGuarder-Server"
NO_RELEASE = 3
MAX_FACTS = 100_000
MAX_LIST = 20_000_000
MAX_PACKAGE = 200_000_000
VERSION = re.compile(r"(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})")
GITHUB = re.compile(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?")
# What a home does not need, and what must never run on one
LEFT_OUT = ("viewer/tests/", "introducer/test/", "server/tests/separation/", "server/tests/install/")
PARTS = ("server", "viewer", "introducer", "LICENSE")


class Problem(Exception):
    pass


def places(repository: str) -> tuple[str, str] | None:
    """Where the list of releases is, and where their files are. The tests bring a place of their own."""
    own = os.environ.get("ONLYGUARDER_RELEASES")
    if own:
        return f"{own}/releases", f"{own}/download"
    found = GITHUB.fullmatch(repository)
    if found is None:
        return None
    owner, name = found.groups()
    return f"https://api.github.com/repos/{owner}/{name}/releases", f"https://github.com/{owner}/{name}/releases/download"


def read(address: str, limit: int) -> bytes:
    request = urllib.request.Request(address, headers={"User-Agent": "OnlyGuarder", "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(limit + 1)
    except (OSError, ValueError) as error:
        raise Problem(f"{address} could not be read: {error}") from None
    if len(content) > limit:
        raise Problem(f"{address} is larger than expected")
    return content


def order(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def newest_version(releases: str) -> str | None:
    versions = []
    # The apps have releases of their own in the same list, so the first page may not hold one of the server
    for page in range(1, 21):
        try:
            entries = json.loads(read(f"{releases}?per_page=100&page={page}", MAX_LIST))
        except ValueError:
            raise Problem("the list of releases cannot be read") from None
        if not isinstance(entries, list):
            raise Problem("the list of releases has an unknown form")
        for entry in entries:
            tag = str(entry.get("tag_name", ""))
            if tag.startswith("server-v") and VERSION.fullmatch(tag[8:]) and not entry.get("draft") and not entry.get("prerelease"):
                versions.append(tag[8:])
        if len(entries) < 100:
            break
    return max(versions, key=order, default=None)


def checked(content: bytes, version: str | None = None) -> dict:
    """The facts of a release. Only this exact form reaches the updater, which is a shell script."""
    try:
        facts = json.loads(content)
        good = (
            VERSION.fullmatch(facts["version"]) and version in (None, facts["version"])
            and re.fullmatch(r"[0-9a-f]{40}", facts["commit"]) and re.fullmatch(r"[0-9a-f]{64}", facts["sha256"])
            and type(facts["time"]) is int and 0 < facts["time"] < 10**11
        )
    except (ValueError, KeyError, TypeError):
        good = False
    if not good:
        raise Problem(f"{FACTS} of the release has an unknown form")
    return facts


def newest(repository: str, folder: Path) -> int:
    found = places(repository)
    version = found and newest_version(found[0])
    if not version:
        return NO_RELEASE
    facts = checked(read(f"{found[1]}/server-v{version}/{FACTS}", MAX_FACTS), version)
    (folder / FACTS).write_text(json.dumps(facts), encoding="utf-8")
    print(facts["version"], facts["commit"], facts["time"])
    return 0


def load(repository: str, folder: Path) -> int:
    facts = checked((folder / FACTS).read_bytes())
    content = read(f"{places(repository)[1]}/server-v{facts['version']}/{PACKAGE}", MAX_PACKAGE)
    if hashlib.sha256(content).hexdigest() != facts["sha256"]:
        raise Problem("the package does not have the checksum of its release")
    (folder / PACKAGE).write_bytes(content)
    return 0


def git(*words: str, root: Path) -> bytes:
    return subprocess.run(["git", "-C", str(root), *words], check=True, capture_output=True).stdout


def build(version: str, folder: Path, root: Path) -> int:
    if not VERSION.fullmatch(version):
        raise Problem("a version has the form 1.2.3")
    commit = git("rev-parse", "HEAD", root=root).decode().strip()
    facts = {"version": version, "commit": commit, "time": int(git("log", "-1", "--format=%ct", root=root))}
    address = git("remote", "get-url", "origin", root=root).decode().strip()
    # The installer reads this to know where updates come from. A clone may carry a login in its address
    inside = json.dumps({**facts, "repository": re.sub(r"//[^/@]*@", "//", address)}).encode()
    folder.mkdir(parents=True, exist_ok=True)
    # Only what is committed gets into a package, with the line endings that Linux needs also when it is built on Windows
    everything = tarfile.open(fileobj=io.BytesIO(git("-c", "core.autocrlf=false", "archive", "--format=tar", "HEAD", *PARTS, root=root)))
    with tarfile.open(folder / PACKAGE, "w:gz") as package:
        for entry in everything:
            if f"{entry.name}/".startswith(LEFT_OUT):
                continue
            content = everything.extractfile(entry) if entry.isfile() else None
            entry.name = f"{FOLDER}/{entry.name}"
            entry.uid = entry.gid = 0
            entry.uname = entry.gname = ""
            package.addfile(entry, content)
        about = tarfile.TarInfo(f"{FOLDER}/{FACTS}")
        about.size, about.mtime, about.mode = len(inside), facts["time"], 0o644
        package.addfile(about, io.BytesIO(inside))
    facts["sha256"] = hashlib.sha256((folder / PACKAGE).read_bytes()).hexdigest()
    (folder / FACTS).write_text(json.dumps(facts) + "\n", encoding="utf-8")
    return 0


def main(words: list[str]) -> int:
    match words:
        case ["build", version, folder]:
            return build(version, Path(folder), Path(__file__).resolve().parents[1])
        case ["newest", repository, folder]:
            return newest(repository, Path(folder))
        case ["load", repository, folder]:
            return load(repository, Path(folder))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Problem as problem:
        print(f"Problem: {problem}", file=sys.stderr)
        sys.exit(1)
