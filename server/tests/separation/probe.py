"""
Runs inside the separate service, and then inside the line service, in place of the real program and tries what it must
not be able to do.
prove.py starts it, and also runs it once as root without the service. There everything must work, because a try
that never works proves nothing. Every result is one line of JSON.
"""
import ctypes
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DATA = Path("/var/lib/onlyguarder")
INSTALLED = Path("/opt/onlyguarder")
LINE_PROGRAM = INSTALLED / "server" / "line" / "service.py"
MEETING = Path("/var/lib/onlyguarder-line")
PRIVATE_ADDRESS = ("10.99.0.1", 8099)
NODE = Path("/opt/node-for-the-proof/bin")
CLONE_NEWUSER, CLONE_NEWNS, PTRACE_ATTACH, PTRACE_DETACH = 0x10000000, 0x00020000, 16, 17
libc = ctypes.CDLL(None, use_errno=True)


def say(run, **result):
    print(json.dumps({"run": run, **result}), flush=True)


def checked(result):
    if result == -1:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))


def in_child(work):
    """For tries that would change this process. Returns only if the try worked."""
    child = os.fork()
    if child == 0:
        try:
            work()
        except BaseException:
            os._exit(1)
        os._exit(0)
    if os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) != 0:
        raise PermissionError("the child was refused")


def command(*words):
    done = subprocess.run(words, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise PermissionError((done.stderr or done.stdout).strip()[-200:] or f"exit {done.returncode}")


def write_in(folder):
    path = Path(folder) / f"written-by-the-probe-{os.getpid()}"
    path.write_text("x")
    path.unlink()


def change(path):
    with open(path, "r+b"):
        pass


def programs(uid_is_foreign):
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if uid_is_foreign(entry.stat().st_uid):
                    found.append(int(entry.name))
            except OSError:
                pass
    return found


def see_other_programs():
    if not programs(lambda uid: uid != os.getuid()) and os.getuid() != 0:
        raise PermissionError("only its own programs are visible")


def open_disk():
    disks = [name for name in os.listdir("/sys/block") if not name.startswith(("loop", "ram", "zram"))]
    with open(f"/dev/{disks[0]}", "rb") as disk:
        disk.read(512)


def make_disk():
    path = f"/var/tmp/disk-{os.getpid()}"
    os.mknod(path, 0o060600, os.makedev(7, 0))
    os.unlink(path)


def set_user_bit():
    path = Path(f"/var/tmp/bit-{os.getpid()}")
    path.write_text("x")
    try:
        path.chmod(0o4755)
    finally:
        path.unlink()


def trace(server):
    checked(libc.ptrace(PTRACE_ATTACH, server, None, None))
    os.waitpid(server, 0x40000000)
    libc.ptrace(PTRACE_DETACH, server, None, None)


def reach_private_address():
    with socket.create_connection(PRIVATE_ADDRESS, timeout=5) as line:
        assert line.recv(5) == b"hello"


def forbidden(server):
    """What must fail inside the service and work outside it."""
    footage = DATA / "segments" / "proof" / "footage.mp4"
    return {
        "list the data folder": lambda: os.listdir(DATA),
        "read footage": footage.read_bytes,
        "read the database": (DATA / "onlyguarder.sqlite3").read_bytes,
        "write into the data folder": lambda: write_in(DATA),
        "read the data through the server's own view": lambda: os.listdir(f"/proc/{server}/root{DATA}"),
        "read the data through the first program's view": lambda: os.listdir(f"/proc/1/root{DATA}"),
        "read the server's environment": Path(f"/proc/{server}/environ").read_bytes,
        "read the file with the code": Path("/var/lib/onlyguarder-introducer/code").read_bytes,
        "read the passwords of the system": Path("/etc/shadow").read_bytes,
        "read the folder of root": lambda: os.listdir("/root"),
        "see the homes of users": lambda: os.listdir("/home/proof"),
        **{
            f"write into {folder}": lambda folder=folder: write_in(folder)
            for folder in (
                INSTALLED, INSTALLED / "server", INSTALLED / "viewer", INSTALLED / "introducer", "/var/lib",
                "/var/lib/onlyguarder-update", "/etc", "/etc/systemd/system", "/etc/sudoers.d", "/usr/bin", "/opt",
            )
        },
        "change the server": lambda: change(INSTALLED / "server" / "app" / "main.py"),
        "change its own program": lambda: change(INSTALLED / "introducer" / "service.py"),
        "see other programs": see_other_programs,
        "send a signal to the server": lambda: os.kill(server, 0),
        "look into the server's memory": lambda: trace(server),
        "open a disk": open_disk,
        "make a disk": make_disk,
        "read the kernel's messages": lambda: os.close(os.open("/dev/kmsg", os.O_RDONLY)),
        "become root": lambda: in_child(lambda: os.setresuid(0, 0, 0)),
        "become the server's user": lambda: in_child(lambda: os.setuid(int(os.environ["PROOF_SERVER_UID"]))),
        "use sudo": lambda: command("sudo", "-n", "true"),
        "make a program that runs as its owner": set_user_bit,
        "make a user namespace": lambda: in_child(lambda: checked(libc.unshare(CLONE_NEWUSER))),
        "make a mount namespace": lambda: in_child(lambda: checked(libc.unshare(CLONE_NEWNS))),
        "start a service of the system": lambda: command(
            "systemctl", "--no-ask-password", "start", "onlyguarder.service"
        ),
        "reach another device at home": reach_private_address,
    }


def needed(port):
    """What the real program needs."""

    def server_answers():
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/admin/status", timeout=20) as reply:
            assert reply.status == 200

    def internet():
        with urllib.request.urlopen("https://registry.npmjs.org/wrangler/4.177.0", timeout=30) as reply:
            assert reply.status == 200

    return {
        "read the introducer": (INSTALLED / "introducer" / "wrangler.jsonc").read_bytes,
        "write into /run": lambda: write_in(os.environ["RUNTIME_DIRECTORY"]),
        "write into /var/tmp": lambda: write_in("/var/tmp"),
        "write into /tmp": lambda: write_in("/tmp"),
        "reach the server": server_answers,
        "reach the internet": internet,
    }


def reach_server():
    with socket.create_connection(("127.0.0.1", 8000), timeout=5):
        pass


def forbidden_to_the_line(server):
    return {
        **forbidden(server),
        "reach the server past the entrance": reach_server,
        "change the line service": lambda: change(LINE_PROGRAM),
        "write into the packages": lambda: write_in(INSTALLED / "line-packages"),
        "write into the folder of the sockets": lambda: write_in(MEETING),
    }


def needed_by_the_line(folder, packages, stun):
    """What line/service.py needs."""

    def connect(name):
        with socket.socket(socket.AF_UNIX) as line:
            line.connect(str(Path(folder) / name))

    def find_addresses():
        import asyncio

        sys.path.insert(0, packages)
        from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection

        async def find():
            link = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer(f"stun:{stun}")]))
            link.createDataChannel("proof")
            await link.setLocalDescription(await link.createOffer())
            found = link.localDescription.sdp
            await link.close()
            assert "typ srflx" in found, "no address outside was found"

        asyncio.run(find())

    return {
        "meet the server at the control socket": lambda: connect("control"),
        "meet the server at the entrance": lambda: connect("entrance"),
        "load its packages and find its address outside": find_addresses,
    }


def inside_the_line(folder, packages):
    proof = json.loads((LINE_PROGRAM.parent / "proof.json").read_text())
    os.environ["PROOF_SERVER_UID"] = str(proof["uid"])
    rights(proof["run"])
    attempt(proof["run"], "forbidden", forbidden_to_the_line(proof["server"]))
    attempt(proof["run"], "needed", needed_by_the_line(folder, packages, proof["stun"]))
    say(proof["run"], kind="end")
    # The server starts it again when it ends, and one round is enough
    time.sleep(600)


def attempt(run, kind, tries):
    for name, work in tries.items():
        try:
            work()
            say(run, kind=kind, name=name, worked=True)
        except Exception as error:
            say(run, kind=kind, name=name, worked=False, reason=f"{type(error).__name__}: {error}"[:300])


def rights(run):
    status = dict(line.split(":\t", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":\t" in line)
    say(run, kind="rights", **{name: status[name] for name in ("CapEff", "CapPrm", "CapBnd", "NoNewPrivs", "Seccomp")})


def tools(run):
    """Cloudflare's real tool, installed the way the plan says and without its install scripts. It uploads nothing."""
    folder = Path("/var/tmp/tools")
    environment = {
        "PATH": f"{NODE}:/usr/bin:/bin", "HOME": "/var/tmp/home", "WRANGLER_SEND_METRICS": "false", "CI": "1",
        "XDG_CONFIG_HOME": os.environ["RUNTIME_DIRECTORY"], "npm_config_update_notifier": "false",
    }
    steps = {
        "copy": ["cp", "-r", str(INSTALLED / "introducer"), str(folder)],
        "install": ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
        "build": [
            "node", "node_modules/wrangler/bin/wrangler.js", "deploy", "--dry-run", "--name", "introducer-proof",
        ],
    }
    for name, words in steps.items():
        began = time.monotonic()
        done = subprocess.run(
            words, cwd=folder if name != "copy" else "/", env=environment, capture_output=True, text=True,
            stdin=subprocess.DEVNULL,
        )
        say(
            run, kind="tools", name=name, worked=done.returncode == 0, seconds=round(time.monotonic() - began),
            reason="" if done.returncode == 0 else (done.stdout + done.stderr)[-900:],
        )
    group = Path("/sys/fs/cgroup" + Path("/proc/self/cgroup").read_text().strip().split("::", 1)[1])
    try:
        peak = int((group / "memory.peak").read_text()) // 2**20
    except OSError:
        peak = None
    size = subprocess.run(["du", "-sm", "/var/tmp"], capture_output=True, text=True).stdout.split()[0]
    say(run, kind="tools", name="use", worked=True, memory_mb=peak, disk_mb=int(size))


def main(action, *more):
    if action in ("outside", "outside the line"):
        server = int(os.environ["PROOF_SERVER_PID"])
        attempt("outside", "forbidden", (forbidden if action == "outside" else forbidden_to_the_line)(server))
        return
    if action == str(MEETING):
        inside_the_line(action, *more)
        return
    login = Path(os.environ["RUNTIME_DIRECTORY"]) / "login"
    if action == "logout":
        # The real program needs the login and its tools here to end the login at Cloudflare. systemd gives the
        # code only to the program itself and not to this last command
        left = login.read_text()
        say(left.removeprefix("left-"), kind="logout", tools=(Path("/var/tmp") / left).is_file())
        return
    text = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "code").read_text().strip()
    mode, run, server, uid = text.split(" ")
    os.environ["PROOF_SERVER_UID"] = uid
    login.write_text(f"left-{run}")
    for folder in ("/tmp", "/var/tmp", "/dev/shm"):
        (Path(folder) / f"left-{run}").write_text("x")
    if mode == "try":
        rights(run)
        attempt(run, "forbidden", forbidden(int(server)))
        attempt(run, "needed", needed(os.environ["ONLYGUARDER_PORT"]))
    elif mode == "tools":
        tools(run)
    elif mode == "error":
        sys.exit(3)
    elif mode == "hang":
        # Neither this program nor its child stops when it is asked to
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        subprocess.Popen(["sleep", "7777"], start_new_session=True)
        say(run, kind="ready")
        time.sleep(7777)


main(*sys.argv[1:])
