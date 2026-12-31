"""
Proves on a real system that the separate service cannot reach the footage and leaves nothing behind, and that the line
service, which holds the connections with phones outside, reaches neither the footage nor the server past its entrance.

It installs OnlyGuarder with the real installer, changes users, sudo rules and services, and weakens the rights of the
data folder on purpose. So it runs only on a machine that is thrown away afterwards, such as one of GitHub Actions:
    sudo ONLYGUARDER_THROWAWAY_MACHINE=yes python3 server/tests/separation/prove.py
"""
import json
import os
import pwd
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPOSITORY = HERE.parents[2]
INSTALLED = Path("/opt/onlyguarder")
DATA = Path("/var/lib/onlyguarder")
CODE = Path("/var/lib/onlyguarder-introducer/code")
NAME = "onlyguarder-introducer"
UNIT = f"{NAME}.service"
UNIT_FILE = Path("/etc/systemd/system") / UNIT
RULE = Path("/etc/sudoers.d") / NAME
START = ["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", UNIT]
NODE = Path("/opt/node-for-the-proof")
LINE = "onlyguarder-line.service"
LOADER = "onlyguarder-line-packages.service"
LINE_FILE = UNIT_FILE.with_name(LINE)
LINE_RULE = RULE.with_name("onlyguarder-line")
LINE_PROGRAM = INSTALLED / "server" / "line" / "service.py"
LINE_PACKAGES = INSTALLED / "line-packages"
STUN = ("stun.cloudflare.com", 3478)

failures = []
passed = 0


def note(kind, title, text):
    for char, code in (("%", "%25"), ("\r", "%0D"), ("\n", "%0A")):
        title, text = title.replace(char, code), text.replace(char, code)
    title = title.replace(":", "%3A").replace(",", "%2C")
    print(f"::{kind} file=server/tests/separation/prove.py,title={title}::{text}", flush=True)


def check(name, good, reason=""):
    global passed
    print(f"{'ok     ' if good else 'FAILED '} {name}{'' if good or not reason else f'  ({reason})'}", flush=True)
    if good:
        passed += 1
    else:
        failures.append(f"{name}  ({str(reason)[-700:]})" if reason else name)


def finish(summary=""):
    # One message for all, because GitHub shows only ten for each step
    title = f"Separation with {run('systemctl', '--version').stdout.splitlines()[0]}"
    if failures:
        note("error", title, "\n".join(failures))
    note("notice", title, f"{passed} checks held, {len(failures)} failed.{summary}")
    sys.exit(1 if failures else 0)


def run(*words, **options):
    return subprocess.run([str(word) for word in words], capture_output=True, text=True, timeout=400, **options)


def must(*words, **options):
    try:
        done = run(*words, **options)
    except subprocess.TimeoutExpired as late:
        # The last lines tell where it stood, for example at a download. They are bytes here, also with text=True
        said = b"".join(part if isinstance(part, bytes) else part.encode() for part in (late.stdout, late.stderr) if part)
        check(f"{' '.join(str(word) for word in words)[:80]} ends within {late.timeout:.0f} seconds", False, said.decode(errors="replace"))
        finish()
    if done.returncode != 0:
        check(f"could run {' '.join(str(word) for word in words)[:80]}", False, done.stdout + done.stderr)
        finish()
    return done.stdout.strip()


def shown(unit, name):
    return must("systemctl", "show", f"--property={name}", "--value", unit)


def register(port=8000):
    script = INSTALLED / "server" / "introducer-service.sh"
    return run("bash", script, env={**os.environ, "ONLYGUARDER_PORT": str(port)})


def as_server(*words):
    return run("runuser", "-u", "onlyguarder", "--", *words)


def said(run_id, unit=UNIT):
    run("journalctl", "--sync")
    lines = run("journalctl", "-u", unit, "-o", "cat", "--no-pager").stdout.splitlines()
    found = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("run") == run_id:
            found.append(entry)
    return found


def wait_until(ready, seconds):
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if ready():
            return True
        time.sleep(0.3)
    return False


def wait_for_end(seconds):
    """The service is started without waiting, so only a longer rest means that it has ended."""
    ends, rests_since = time.monotonic() + seconds, None
    while time.monotonic() < ends:
        if shown(UNIT, "ActiveState") not in ("inactive", "failed"):
            rests_since = None
        elif rests_since is None:
            rests_since = time.monotonic()
        elif time.monotonic() - rests_since > 2:
            return True
        time.sleep(0.3)
    return False


def leftovers(run_id):
    found = [str(path) for path in (Path("/run") / NAME, Path("/run/private") / NAME, Path("/run/credentials") / UNIT)
             if os.path.lexists(path)]
    found += must(
        "find", "/tmp", "/var/tmp", "/run", "/dev/shm", "/var/lib", "/opt", "/etc", "-name", f"left-{run_id}",
        "-not", "-path", "/run/user/*/doc/*",
    ).splitlines()
    found += run("grep", "-rl", "--", f"left-{run_id}", "/run/private", "/tmp", "/var/tmp").stdout.splitlines()
    if run("pgrep", "-f", "sleep 7777").returncode == 0:
        found.append("a running program")
    if run("getent", "passwd", NAME).returncode == 0:
        found.append("its user")
    return found


def service(mode, seconds=60, during=None):
    """Starts the service the way the server will, and returns what the probe said when all is over."""
    run_id = f"{mode}{time.time_ns()}"
    server, uid = shown("onlyguarder.service", "MainPID"), pwd.getpwnam("onlyguarder").pw_uid
    done = as_server("bash", "-c", f"printf '%s' '{mode} {run_id} {server} {uid}' > {CODE}")
    check(f"{mode}: the server can write the code", done.returncode == 0, done.stderr)
    done = as_server(*START)
    check(f"{mode}: the server can start the service", done.returncode == 0, done.stderr)
    if during:
        during(run_id)
    ended = wait_for_end(seconds)
    found = said(run_id)
    logout = [entry for entry in found if entry["kind"] == "logout"]
    if not ended or not logout:
        # Everything after this would only fail for the same reason
        log = run("journalctl", "-u", UNIT, "--no-pager", "-o", "cat", "-n", "12").stdout
        check(f"{mode}: the service runs and ends with the logout", False, log)
        finish()
    check(f"{mode}: the logout runs once and still has the tools", len(logout) == 1 and logout[0]["tools"], logout)
    left = leftovers(run_id)
    check(f"{mode}: nothing is left", not left, left)
    check(f"{mode}: the server kept running", shown("onlyguarder.service", "MainPID") == server)
    return found


# The home

if os.environ.get("ONLYGUARDER_THROWAWAY_MACHINE") != "yes" or os.getuid() != 0:
    sys.exit("This changes the system. It runs only as root on a machine that is thrown away afterwards.")

print(must("systemctl", "--version").splitlines()[0], flush=True)
must("bash", REPOSITORY / "server" / "install.sh")
check("the installer registers the service", UNIT_FILE.exists() and RULE.exists())
check("the installer registers the line service", LINE_FILE.exists() and LINE_RULE.exists())
program = INSTALLED / "introducer" / "service.py"
real_program = program.read_bytes()
program.unlink()
check("without the program nothing is registered",
      register().returncode == 0 and not UNIT_FILE.exists() and not RULE.exists())
owners = must("find", INSTALLED / "server", INSTALLED / "viewer", INSTALLED / "introducer", "!", "-uid", "0")
check("only root owns the installed files", not owners, owners[:300])

footage = DATA / "segments" / "proof" / "footage.mp4"
footage.parent.mkdir(parents=True, exist_ok=True)
footage.write_bytes(b"footage")
# Everybody may read the data here, so that the separation is tried and not only the rights of the files
must("chmod", "-R", "a+rX", DATA)
Path("/home/proof").mkdir(exist_ok=True)

listener = socket.create_server(("0.0.0.0", 8099))
must("ip", "link", "add", "proof0", "type", "dummy")
must("ip", "address", "add", "10.99.0.1/24", "dev", "proof0")
must("ip", "link", "set", "proof0", "up")


def greet():
    while True:
        line, _ = listener.accept()
        with line:
            line.sendall(b"hello")


threading.Thread(target=greet, daemon=True).start()

shutil.copy(HERE / "probe.py", program)

# The registration

program.chmod(0o666)
done = register()
check("a program that others can change is refused",
      done.returncode != 0 and not UNIT_FILE.exists() and not RULE.exists(), done.stdout + done.stderr)
program.chmod(0o644)
done = register()
check("the service is registered", done.returncode == 0 and UNIT_FILE.exists() and RULE.exists(), done.stdout + done.stderr)
if not UNIT_FILE.exists():
    finish()
check("it can be registered again", register().returncode == 0)
check("it ends after 20 minutes", shown(UNIT, "RuntimeMaxUSec") == "20min", shown(UNIT, "RuntimeMaxUSec"))
check("it does not start with the system", run("systemctl", "is-enabled", UNIT).stdout.strip() == "static")

for words in (
    ["stop", UNIT], ["start", UNIT], ["start", "--no-block", "ssh.service"], ["start", "--no-block", UNIT, "ssh.service"],
    ["restart", UNIT], ["edit", UNIT], ["daemon-reload"],
):
    done = as_server("sudo", "-n", "-l", "/usr/bin/systemctl", *words)
    check(f"sudo refuses: systemctl {' '.join(words)}", done.returncode != 0, done.stdout)
for name, line in {
    "put a link in place of the code": f"ln -sfn /etc/shadow {CODE}",
    "move another file over the code": f"touch /tmp/other && mv -f /tmp/other {CODE}",
    "remove the code": f"rm -f {CODE}",
}.items():
    check(f"the server cannot {name}", as_server("bash", "-c", line).returncode != 0 and CODE.is_file() and not CODE.is_symlink())

# The separation

environment = {
    **os.environ, "PROOF_SERVER_PID": shown("onlyguarder.service", "MainPID"),
    "PROOF_SERVER_UID": str(pwd.getpwnam("onlyguarder").pw_uid),
}
outside = {}
for line in run("/usr/bin/python3", "-I", HERE / "probe.py", "outside", env=environment).stdout.splitlines():
    entry = json.loads(line)
    outside[entry["name"]] = entry
found = service("try", 120)
inside = {entry["name"]: entry for entry in found if entry["kind"] == "forbidden"}
check("every try was made inside and outside", len(outside) > 30 and outside.keys() == inside.keys(),
      sorted(outside.keys() ^ inside.keys()))
for name, entry in inside.items():
    check(f"inside it cannot {name}", not entry["worked"])
    print(f"           {entry.get('reason', '')}")
for name, entry in outside.items():
    check(f"outside, root can {name}", entry["worked"], entry.get("reason"))
needs = [entry for entry in found if entry["kind"] == "needed"]
check("everything the program needs was tried", len(needs) == 6, len(needs))
for entry in needs:
    check(f"inside it can {entry['name']}", entry["worked"], entry.get("reason"))
rights = next((entry for entry in found if entry["kind"] == "rights"), {})
check("it has no rights and gains none",
      all(int(rights.get(name, "1"), 16) == 0 for name in ("CapEff", "CapPrm", "CapBnd"))
      and rights.get("NoNewPrivs") == "1" and rights.get("Seccomp") == "2", rights)

# Every kind of end

service("end")
service("error")


def kill(run_id):
    check("hang: it is running", wait_until(lambda: any(e["kind"] == "ready" for e in said(run_id)), 30))
    must("systemctl", "kill", "--signal=KILL", UNIT)


service("hang", during=kill)
short = Path("/run/systemd/system") / f"{UNIT}.d" / "short.conf"
short.parent.mkdir(parents=True)
short.write_text("[Service]\nRuntimeMaxSec=5\nTimeoutStopSec=5\n")
must("systemctl", "daemon-reload")
began = time.monotonic()
service("hang")
check("hang: the time limit ended it", 5 <= time.monotonic() - began < 40)
check("a changed service is refused", register().returncode != 0 and not UNIT_FILE.exists() and not RULE.exists())
shutil.rmtree(short.parent)
check("it can be registered after a refusal", register().returncode == 0)

# Cloudflare's real tool

use = {}
if (NODE / "bin" / "node").exists():
    steps = [entry for entry in service("tools", 600) if entry["kind"] == "tools"]
    check("the real tool was tried", len(steps) == 4, len(steps))
    for entry in steps:
        check(f"tools: {entry['name']}", entry["worked"], entry.get("reason"))
        print(f"           {entry}")
    use = steps[-1] if steps else {}
else:
    check("Node.js is there for the real tool", False, f"{NODE} is missing")

# The real program, with a home that is played here. It stops the setup when the login code is there, so nobody logs in
# at Cloudflare and nothing is uploaded

steps = []


class Played(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/outside/begin":
            good = body == {"code": "ABCD-EFGH-JKMN-PQRS"}
            reply = {"ticket": "a ticket", "public_key": "A" * 87, "host": None}
        else:
            good = self.path == "/outside/progress" and body.pop("ticket") == "a ticket"
            if not steps or steps[-1] != body:
                steps.append(body)
            reply = {"stop": body["step"] == "code"}
        answer = json.dumps(reply).encode()
        self.send_response(200 if good else 400)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *_):
        pass


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 8098), Played).serve_forever, daemon=True).start()
program.write_bytes(real_program)
check("the real program is registered", register(8098).returncode == 0)
as_server("bash", "-c", f"printf ABCD-EFGH-JKMN-PQRS > {CODE}")
began = time.monotonic()
as_server(*START)
ended = wait_for_end(240)
log = run("journalctl", "-u", UNIT, "--no-pager", "-o", "cat", "-n", "15").stdout
check("the real program ends", ended, log)
names = [step["step"] for step in steps]
check("the real program gets the tools and a login code, and stops when it is told to",
      names == ["preparing", "code", "logging_out", "failed"], f"{names} {log}")
check("it tells the end", steps[-1:] == [{"step": "failed", "logged_out": True, "reason": "stopped"}], steps[-1:])
left = must("find", "/tmp", "/var/tmp", "/run", "-name", "onlyguarder-introducer", "-o", "-name", "node.tar.xz")
check("the real program leaves nothing", not left, left)
print(f"           {round(time.monotonic() - began)} seconds")
steps.clear()
as_server("bash", "-c", f"printf 'root:x:0:0' > {CODE}")
as_server(*START)
check("something that is not a code is sent nowhere", wait_for_end(60) and not steps, steps)

# The line service. The server starts it by itself while the switch is on

done = register()
check("the line service is still registered", LINE_FILE.exists() and LINE_RULE.exists(), done.stdout + done.stderr)


def packages_are_ready():
    try:
        return json.loads((LINE_PACKAGES / "status.json").read_text())["state"] == "ready"
    except (OSError, ValueError):
        return False


log = lambda unit: run("journalctl", "-u", unit, "--no-pager", "-o", "cat", "-n", "15").stdout  # noqa: E731
check("its packages are loaded", wait_until(packages_are_ready, 240), log(LOADER))
check("only its packages start with the system",
      [run("systemctl", "is-enabled", unit).stdout.strip() for unit in (LINE, LOADER)] == ["static", "enabled"])
check("it does not run while the switch is off", shown(LINE, "ActiveState") == "inactive")
for words in (["stop", LINE], ["start", LINE], ["start", "--no-block", LOADER], ["start", "--no-block", LINE, "ssh.service"]):
    done = as_server("sudo", "-n", "-l", "/usr/bin/systemctl", *words)
    check(f"sudo refuses: systemctl {' '.join(words)}", done.returncode != 0, done.stdout)
for path in (LINE_PROGRAM, LINE_PACKAGES / "status.json"):
    path.chmod(0o666)
    done = register()
    check(f"a changeable {path.name} is refused, and the other service stays",
          done.returncode == 0 and not LINE_FILE.exists() and not LINE_RULE.exists() and RULE.exists(), done.stdout + done.stderr)
    path.chmod(0o644)
done = register()
check("the line service is registered again", done.returncode == 0 and LINE_FILE.exists() and LINE_RULE.exists(), done.stderr)
wait_until(lambda: shown(LOADER, "ActiveState") == "inactive", 60)


def line_runs():
    """The same process for five seconds, so not one that ends and is started again."""
    if not wait_until(lambda: shown(LINE, "ActiveState") == "active", 90):
        return False
    first = shown(LINE, "MainPID")
    time.sleep(5)
    return first != "0" and shown(LINE, "MainPID") == first


# The switch in the viewer needs an account with a second factor, so it is turned here
must("systemctl", "stop", "onlyguarder.service")
with sqlite3.connect(DATA / "onlyguarder.sqlite3") as db:
    db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('remote_access', '1')")
db.close()
must("chown", "-R", "onlyguarder:", DATA)
must("systemctl", "start", "onlyguarder.service")
check("the server starts the line service, and it stays", line_runs(), log(LINE) + log("onlyguarder.service"))

server = shown("onlyguarder.service", "MainPID")
real_program = LINE_PROGRAM.read_bytes()
shutil.copy(HERE / "probe.py", LINE_PROGRAM)
stun = socket.getaddrinfo(*STUN, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
proof = {"run": "line", "server": int(server), "uid": pwd.getpwnam("onlyguarder").pw_uid, "stun": f"{stun[0]}:{stun[1]}"}
(LINE_PROGRAM.parent / "proof.json").write_text(json.dumps(proof))
must("chmod", "-R", "a+rX", DATA)
must("systemctl", "stop", LINE)
ended = wait_until(lambda: any(entry["kind"] == "end" for entry in said("line", LINE)), 180)
check("the server starts it again, and the tries are made in it", ended, log(LINE))
environment["PROOF_SERVER_PID"] = server
outside = {}
for line in run("/usr/bin/python3", "-I", HERE / "probe.py", "outside the line", env=environment).stdout.splitlines():
    entry = json.loads(line)
    outside[entry["name"]] = entry
found = said("line", LINE)
inside = {entry["name"]: entry for entry in found if entry["kind"] == "forbidden"}
check("line: every try was made inside and outside", len(outside) > 34 and outside.keys() == inside.keys(),
      sorted(outside.keys() ^ inside.keys()))
for name, entry in inside.items():
    check(f"line: inside it cannot {name}", not entry["worked"])
    print(f"           {entry.get('reason', '')}")
for name, entry in outside.items():
    check(f"line: outside, root can {name}", entry["worked"], entry.get("reason"))
needs = [entry for entry in found if entry["kind"] == "needed"]
check("line: everything the program needs was tried", len(needs) == 3, len(needs))
for entry in needs:
    check(f"line: inside it can {entry['name']}", entry["worked"], entry.get("reason"))
rights = next((entry for entry in found if entry["kind"] == "rights"), {})
check("line: it has no rights and gains none",
      all(int(rights.get(name, "1"), 16) == 0 for name in ("CapEff", "CapPrm", "CapBnd"))
      and rights.get("NoNewPrivs") == "1" and rights.get("Seccomp") == "2", rights)
LINE_PROGRAM.write_bytes(real_program)
# Its rights can be wider than an update accepts
(LINE_PROGRAM.parent / "proof.json").unlink()
must("systemctl", "stop", LINE)
check("the real line service runs again", line_runs(), log(LINE))
check("the server kept running", shown("onlyguarder.service", "MainPID") == server)
done = register()
check("an update accepts the loaded packages", LINE_FILE.exists() and LINE_RULE.exists(), done.stdout + done.stderr)
must("systemctl", "stop", "onlyguarder.service")
check("it ends with the server", wait_until(lambda: shown(LINE, "ActiveState") in ("inactive", "failed"), 20))

finish(f" The real tool used {use.get('memory_mb')} MB of memory and {use.get('disk_mb')} MB of disk." if use else "")
