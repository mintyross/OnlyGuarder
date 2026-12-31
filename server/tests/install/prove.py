"""
Proves on a real system that a home can be installed from a released package, that the Update button brings it to the next
version with everything it holds, and that a version that does not start is taken back.

It installs OnlyGuarder with the real installer and acts as the admin in the viewer. A small web server on this computer
stands in for GitHub. It changes users, sudo rules and services, so it runs only on a machine that is thrown away:
    sudo ONLYGUARDER_THROWAWAY_MACHINE=yes python3 server/tests/install/prove.py
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from functools import partial
from http.cookiejar import CookieJar
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[3]
WORK = Path("/tmp/onlyguarder-install-proof")
CLONE, GITHUB, UNPACKED = WORK / "clone", WORK / "github", WORK / "unpacked"
UPDATES = Path("/var/lib/onlyguarder-update")
INSTALLED = Path("/opt/onlyguarder")
SERVICE = "onlyguarder.service"
HOME = "http://127.0.0.1:8000"
PASSWORD = "proof-correct-horse-battery"

failures, released = [], []


def note(kind, text):
    for char, code in (("%", "%25"), ("\r", "%0D"), ("\n", "%0A")):
        text = text.replace(char, code)
    print(f"::{kind} file=server/tests/install/prove.py,title=Installation::{text}", flush=True)


def check(name, good, reason=""):
    print(f"{'ok     ' if good else 'FAILED '} {name}{'' if good else f'  ({reason})'}", flush=True)
    if not good:
        failures.append(f"{name}  ({str(reason)[-900:]})")


def finish():
    if failures:
        note("error", "\n".join(failures))
    note("notice", f"{len(failures)} checks failed.")
    sys.exit(1 if failures else 0)


def must(*words, **options):
    done = subprocess.run([str(word) for word in words], capture_output=True, text=True, timeout=900, **options)
    if done.returncode != 0:
        check(f"could run {' '.join(str(word) for word in words)[:80]}", False, done.stdout + done.stderr)
        finish()
    return done.stdout.strip()


def git(*words):
    return must("git", "-c", "user.name=proof", "-c", "user.email=proof@example.invalid", "-C", CLONE, *words)


def release(version):
    """Publishes what the clone holds now, the way server-release.yml does."""
    must(sys.executable, CLONE / "server" / "release.py", "build", version, GITHUB / "download" / f"server-v{version}")
    released.append({"tag_name": f"server-v{version}", "draft": False, "prerelease": False})
    (GITHUB / "releases").write_text(json.dumps(released))


browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))


def ask(method, path, body=None):
    request = urllib.request.Request(HOME + path, method=method, headers={"Content-Type": "application/json"},
                                     data=None if body is None else json.dumps(body).encode())
    try:
        with browser.open(request, timeout=20) as reply:
            return reply.status, json.loads(reply.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")


def code_of(secret):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    found = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    place = found[-1] & 15
    return f"{(struct.unpack('>I', found[place:place + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def update(seconds):
    """Presses Update server and waits as the viewer does, also while the server restarts."""
    status, told = ask("POST", "/admin/update")
    if status != 202:
        check("the button starts the updater", False, told)
        finish()
    ends, shown = time.monotonic() + seconds, {}
    while time.monotonic() < ends:
        time.sleep(1)
        try:
            status, shown = ask("GET", "/admin/update?logs=true")
        except OSError:
            continue
        if status == 200 and shown["state"] in ("success", "error"):
            return shown
    check("the update ends", False, shown)
    finish()


if os.environ.get("ONLYGUARDER_THROWAWAY_MACHINE") != "yes" or os.getuid() != 0:
    sys.exit("This changes the system. It runs only as root on a machine that is thrown away afterwards.")

(GITHUB / "download").mkdir(parents=True)
must("git", "-c", "safe.directory=*", "clone", "--quiet", "--no-hardlinks", REPOSITORY, CLONE)
git("remote", "set-url", "origin", "https://github.com/example/OnlyGuarder.git")

# A first installation from the package

release("0.0.1")
UNPACKED.mkdir()
must("tar", "-C", UNPACKED, "-xzf", GITHUB / "download" / "server-v0.0.1" / "OnlyGuarder-Server.tar.gz")
said = must("bash", UNPACKED / "OnlyGuarder-Server" / "server" / "install.sh")
check("the installer says that it is complete", "Installation complete" in said, said)
code = said.split("create the admin account: ")[-1].splitlines()[0].strip()
status, told = ask("POST", "/admin/setup", {"setup_code": code, "username": "admin", "password": PASSWORD})
check("the first account is created with the code that the installer shows", status == 200, told)
status, told = ask("POST", "/me/second-factor/setup", {"password": PASSWORD})
status, told = ask("POST", "/me/second-factor/confirm", {"code": code_of(told["secret"])})
check("the second factor is set up", status == 200, told)
status, told = ask("POST", "/admin/groups", {"name": "Family"})
check("something is saved", status in (200, 201), told)
_, shown = ask("GET", "/admin/update")
check("the installed version is known", (shown["installed_version"], shown["source"]) == ("0.0.1", "releases"), shown)

# The next version. Its tests run at home first, all of them, so this takes some minutes

server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(GITHUB)))
threading.Thread(target=server.serve_forever, daemon=True).start()
extra = Path("/etc/systemd/system/onlyguarder-update.service.d/proof.conf")
extra.parent.mkdir()
extra.write_text(f"[Service]\nEnvironment=ONLYGUARDER_RELEASES=http://127.0.0.1:{server.server_port}\n")
must("systemctl", "daemon-reload")

time.sleep(1.1)
with (CLONE / "viewer" / "index.html").open("a", encoding="utf-8") as page:
    page.write("<!-- the second version -->\n")
git("commit", "--quiet", "--all", "--message", "second")
release("0.0.2")
before = must("systemctl", "show", "--property=MainPID", "--value", SERVICE)
began = time.monotonic()
shown = update(1500)
print(f"           {round(time.monotonic() - began)} seconds", flush=True)
check("the button installs the next version", shown["state"] == "success" and shown["installed_version"] == "0.0.2", shown)
check("the server was started again", must("systemctl", "show", "--property=MainPID", "--value", SERVICE) != before)
with urllib.request.urlopen(HOME, timeout=20) as reply:
    check("the viewer is the new one", b"<!-- the second version -->" in reply.read())
status, groups = ask("GET", "/admin/groups")
check("the login and what was saved are still there", status == 200 and "Family" in json.dumps(groups), groups)
check("the tests do not stay in the home", not (INSTALLED / "server" / "tests").exists() and not (UPDATES / "package").exists())
others = must("find", INSTALLED / "server", INSTALLED / "viewer", INSTALLED / "introducer", UPDATES, "!", "-uid", "0")
check("only root owns what root runs", not others, others[:300])
shown = update(120)
check("a second press changes nothing", "Already up to date at 0.0.2" in shown["message"], shown)

# A version that passes its tests and does not start

time.sleep(1.1)
for test in (CLONE / "server" / "tests").glob("test_*.py"):
    if test.name != "test_stats.py":
        test.unlink()
(CLONE / "server" / "app" / "serve.py").write_text("raise SystemExit('this version does not start')\n", encoding="utf-8")
git("commit", "--quiet", "--all", "--message", "broken")
release("0.0.3")
shown = update(300)
check("a version that does not start is taken back", shown["state"] == "error" and "was restored and is running" in shown["message"], shown)
check("the version before it is shown", shown["installed_version"] == "0.0.2", shown)
status, groups = ask("GET", "/admin/groups")
check("everything is still there afterwards", status == 200 and "Family" in json.dumps(groups), groups)
finish()
