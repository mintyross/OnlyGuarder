"""
The setup of the introducer inside the separate service of the home server (server/introducer-service.sh).

    service.py run      fetches Node.js and Cloudflare's tool, and hands over to service.js
    service.py logout   the last command, after every kind of end: ends the login at Cloudflare and tells the result

It uses only what Python brings along. Node.js is used only when it has the checksum below, and the packages have their
checksums in package-lock.json. Their install scripts stay off. Everything is removed by systemd when the service ends.
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

NODE_VERSION = "v24.24.0"
# From https://nodejs.org/dist/v24.24.0/SHASUMS256.txt
NODE_SHA256 = {
    "x64": "e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17",
    "arm64": "1d72b6c0f94bed300f455af7a57c373b1b899cf6768c51176b336a200db5de31",
}
NODE_ADDRESS = "https://nodejs.org/dist/{version}/{name}.tar.xz"
NODE_PARTS = ("bin/node", "lib/node_modules/npm/")
MOST_BYTES = 100 * 2**20
# The tools need about 300 MB
LEAST_FREE_BYTES = 800 * 2**20
PROGRAM_FILES = (
    "package.json", "package-lock.json", "wrangler.jsonc", "service.js", "steps.js", "src", "page",
)
CODE = re.compile(r"[0-9A-Z]{4}(-[0-9A-Z]{4}){1,7}")
TOLD_EVERY_S = 2
SERVER_AWAY_S = 60


class Failed(Exception):
    def __init__(self, reason: str, text: str) -> None:
        super().__init__(text)
        self.reason = reason


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Home:
    """The home server, on this computer. Proxies from the environment are not used for it."""

    def __init__(self, port: str) -> None:
        self.address = f"http://127.0.0.1:{int(port)}"
        self.ticket = None
        self.heard_at = time.monotonic()
        self.told_at = 0.0
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)

    def post(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(
            self.address + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        with self.opener.open(request, timeout=20) as reply:
            answer = json.loads(reply.read(65536))
        return answer if isinstance(answer, dict) else {}

    def begin(self, code: str) -> dict:
        try:
            begun = self.post("/outside/begin", {"code": code})
            self.ticket = begun["ticket"]
            return {
                "server": self.address, "ticket": begun["ticket"], "public_key": begun["public_key"], "host": begun["host"],
            }
        except (OSError, ValueError, KeyError) as error:
            raise Failed("server", f"the home server did not begin the setup ({type(error).__name__})") from error

    def tell(self, step: str, **more) -> None:
        """At most every two seconds, so it can be called often."""
        if time.monotonic() - self.told_at < TOLD_EVERY_S and not more:
            return
        self.told_at = time.monotonic()
        try:
            answer = self.post("/outside/progress", {"ticket": self.ticket, "step": step, **more})
        except (OSError, ValueError) as error:
            refused = isinstance(error, urllib.error.HTTPError) and error.code < 500
            if refused or time.monotonic() - self.heard_at > SERVER_AWAY_S:
                raise Failed("server", "the home server does not answer") from error
            return
        self.heard_at = time.monotonic()
        if answer.get("stop") is True:
            raise Failed("stopped", "stopped in the viewer")


def read_code(folder: str) -> str:
    """systemd has read the file as root, so nothing is sent anywhere unless it looks like a code."""
    with open(Path(folder) / "code", encoding="ascii", errors="replace") as file:
        text = file.read(200).strip()
    if not CODE.fullmatch(text):
        raise Failed("server", "there is no code for this setup")
    return text


def fetch(address: str, sha256: str, target: Path, alive) -> None:
    """Keeps the file only if it is the expected one."""
    digest, size = hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(address, timeout=30) as reply, open(target, "wb") as file:
            while part := reply.read(2**16):
                size += len(part)
                if size > MOST_BYTES:
                    raise Failed("tools", "the file is too large")
                digest.update(part)
                file.write(part)
                alive()
        if digest.hexdigest() != sha256:
            raise Failed("tools", "the file has a wrong checksum")
    except OSError as error:
        target.unlink(missing_ok=True)
        raise Failed("tools", f"the download did not work ({type(error).__name__})") from error
    except Failed:
        target.unlink(missing_ok=True)
        raise


def unpack(archive: Path, target: Path) -> None:
    """Only Node.js itself and npm, without the first folder of the archive."""

    def wanted(member: tarfile.TarInfo, path: str):
        member.name = member.name.partition("/")[2]
        return tarfile.data_filter(member, path) if member.name.startswith(NODE_PARTS) and member.isfile() else None

    with tarfile.open(archive) as file:
        file.extractall(target, filter=wanted)
    archive.unlink()


def node_name() -> str:
    machine = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())
    if machine is None:
        raise Failed("tools", "there is no Node.js for this computer")
    return machine


def environment(tools: Path) -> dict:
    """Nothing from the service itself, such as the place of the code, is given to other programs."""
    return {
        "PATH": f"{tools / 'node' / 'bin'}:/usr/bin:/bin", "HOME": str(tools / "home"), "LANG": "C.UTF-8",
        "npm_config_cache": str(tools / "cache"), "npm_config_update_notifier": "false",
    }


def install(tools: Path, alive) -> None:
    source = Path(__file__).resolve().parent
    program = tools / "introducer"
    program.mkdir()
    for name in PROGRAM_FILES:
        (shutil.copytree if (source / name).is_dir() else shutil.copyfile)(source / name, program / name)
    node = tools / "node"
    process = subprocess.Popen(
        [
            node / "bin" / "node", node / "lib/node_modules/npm/bin/npm-cli.js", "ci",
            "--ignore-scripts", "--no-audit", "--no-fund",
        ],
        cwd=program, env=environment(tools), stdin=subprocess.DEVNULL,
    )
    try:
        while process.poll() is None:
            alive()
            time.sleep(0.2)
    finally:
        # Children of it end with the service
        process.kill()
        process.wait()
    if process.returncode != 0:
        raise Failed("tools", "the packages could not be installed")


def prepare(tools: Path, alive) -> None:
    tools.mkdir()
    if shutil.disk_usage(tools).free < LEAST_FREE_BYTES:
        raise Failed("tools", "there is too little free space")
    machine = node_name()
    name = f"node-{NODE_VERSION}-linux-{machine}"
    fetch(NODE_ADDRESS.format(version=NODE_VERSION, name=name), NODE_SHA256[machine], tools / "node.tar.xz", alive)
    unpack(tools / "node.tar.xz", tools / "node")
    install(tools, alive)


def write(path: Path, content: dict) -> None:
    path.write_text(json.dumps(content))


def program_command(tools: Path, action: str) -> list:
    return [str(tools / "node" / "bin" / "node"), str(tools / "introducer" / "service.js"), action]


def run(login: Path, tools: Path) -> int:
    try:
        home = Home(os.environ["ONLYGUARDER_PORT"])
        write(login / "setup.json", home.begin(read_code(os.environ["CREDENTIALS_DIRECTORY"])))
        home.tell("preparing")
        prepare(tools, lambda: home.tell("preparing"))
    except Failed as problem:
        print(f"The setup ended: {problem}", flush=True)
        write(login / "outcome.json", {"step": "failed", "reason": problem.reason})
        return 1
    # From here on there can be a login at Cloudflare
    write(login / "tools.json", {"are_ready": True})
    # service.js takes the place of this program, so the service ends with it
    os.execve(program_command(tools, "run")[0], program_command(tools, "run"), {**environment(tools), "RUNTIME_DIRECTORY": str(login)})


def log_out(login: Path, tools: Path) -> int:
    if not (login / "setup.json").is_file():
        # The home server did not begin a setup, so there is nobody to tell
        return 0
    if (login / "tools.json").is_file():
        return subprocess.run(
            program_command(tools, "logout"), env={**environment(tools), "RUNTIME_DIRECTORY": str(login)},
            stdin=subprocess.DEVNULL,
        ).returncode
    # Without the tools there was no login yet
    home = Home(os.environ["ONLYGUARDER_PORT"])
    home.ticket = json.loads((login / "setup.json").read_text())["ticket"]
    try:
        outcome = json.loads((login / "outcome.json").read_text())
    except (OSError, ValueError):
        outcome = {"step": "failed", "reason": "interrupted"}
    try:
        home.tell(outcome.pop("step"), logged_out=True, **outcome)
    except Failed as problem:
        print(problem, flush=True)
    return 0


if __name__ == "__main__":
    action = {"run": run, "logout": log_out}[sys.argv[1]]
    sys.exit(action(Path(os.environ["RUNTIME_DIRECTORY"]), Path("/var/tmp/onlyguarder-introducer")))
