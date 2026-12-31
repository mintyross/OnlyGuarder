"""
Tries video from outside with the real app, the real server with its line service, and the introducer's code.
    ../../server/.venv/Scripts/python outside.py SERIAL app-debug.apk USER@LINUX FOLDER [short|openings|live]
FOLDER is a temporary folder on that Linux computer. outside_home.py runs there with a throwaway database. It must hold
"packages", the packages of server/line/requirements.txt:
    python3 -m pip install --only-binary=:all: --require-hashes --target FOLDER/packages -r server/line/requirements.txt
HOME_PYTHON names a Python there that has the packages of the server. The installed server of that computer is not touched.
The introducer runs here. "At home" is the USB cable: when home stops listening there, only the line is left. With "short"
at the end, only the first login from outside is tried, with "openings" also twelve starts of the closed app, and with "live"
also the live video.
Only the test build dev.onlyguarder.viewer.test is touched, and its data is deleted first.
"""
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[2]
SERIAL, APK, LINUX, FOLDER = sys.argv[1:5]
PART = "".join(sys.argv[5:])
PYTHON = os.environ.get("HOME_PYTHON", "/opt/onlyguarder/venv/bin/python")
ADB = Path(os.environ.get("ANDROID_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk") / "platform-tools" / "adb"
APP, PASSWORD = "dev.onlyguarder.viewer.test", "only-for-this-test-server"
HOME, INTRODUCER, DEBUG = 8797, 8798, 9336
failed = []


def adb(*args):
    done = subprocess.run([str(ADB), "-s", SERIAL, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    return done.stdout


def shell(command):
    return adb("shell", command)


def report(name, ok, detail=""):
    print(f"{'ok    ' if ok else 'FAILED'}  {name}{f': {detail}' if detail != '' else ''}", flush=True)
    if not ok:
        failed.append(name)


def until(check, seconds=20.0, pause=0.1):
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if value := check():
            return value
        time.sleep(pause)
    return None


def nodes():
    page = shell("uiautomator dump /sdcard/u.xml >/dev/null 2>&1; cat /sdcard/u.xml; rm -f /sdcard/u.xml")
    # Some nodes of a web view have no text at all
    found = [(re.search(r' text="([^"]*)"', node), re.search(r'bounds="([^"]*)"', node), node) for node in re.findall(r"<node [^>]*>", page)]
    return [(text[1], [int(number) for number in re.findall(r"\d+", bounds[1])], node) for text, bounds, node in found if text and bounds]


def shows(words, seconds=15):
    return until(lambda: next((node for node in nodes() if words in node[0]), None), seconds)


def press(words):
    node = until(lambda: next((node for node in nodes() if node[0] == words), None))
    if node is None:
        raise SystemExit(f"no button \"{words}\" among {[text for text, _, _ in nodes() if text]}")
    a, b, c, d = node[1]
    shell(f"input tap {(a + c) // 2} {(b + d) // 2}")


def in_page(script, seconds=60):
    """Runs the script in the visible page and returns its value. The invisible page of the line is left alone."""
    process = shell(f"pidof {APP}").strip()
    adb("forward", f"tcp:{DEBUG}", f"localabstract:webview_devtools_remote_{process}")
    pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{DEBUG}/json", timeout=10))
    page = next(page for page in pages if "viewer.onlyguarder" in page["url"])
    with connect(page["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1"), max_size=None) as line:
        line.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": script, "awaitPromise": True, "returnByValue": True}}))
        reply = json.loads(line.recv(seconds))["result"]
        if "exceptionDetails" in reply:
            raise RuntimeError(reply["exceptionDetails"].get("exception", {}).get("description"))
        return reply["result"].get("value")


def try_page(script):
    """None while the page is just loading."""
    try:
        return in_page(script, 10)
    except Exception:
        return None


def open_app():
    shell(f"am start -W -n {APP}/dev.onlyguarder.viewer.MainActivity")


class Home:
    def __init__(self, folder):
        code = io.BytesIO()
        with tarfile.open(fileobj=code, mode="w:gz") as archive:
            for name in subprocess.run(
                ["git", "ls-files", "-co", "--exclude-standard", "server", "viewer", "introducer", "viewer-app/device-test"],
                cwd=ROOT, capture_output=True, text=True, check=True,
            ).stdout.splitlines():
                archive.add(ROOT / name, name)
        self.ssh(f"rm -rf {FOLDER}/code {FOLDER}/run && mkdir {FOLDER}/code {FOLDER}/run && tar xz -C {FOLDER}/code", code.getvalue())
        script = f"{FOLDER}/code/viewer-app/device-test/outside_home.py"
        self.program = subprocess.Popen(
            ["ssh", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-L", f"127.0.0.1:{HOME}:127.0.0.1:{HOME}",
             "-R", f"127.0.0.1:{INTRODUCER}:127.0.0.1:{INTRODUCER}", LINUX,
             f"{PYTHON} -B {script} {FOLDER}/run {FOLDER}/packages {HOME} {INTRODUCER}"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        )
        self.introducer = None
        first = self.do("begin")
        self.segment = first["id"]
        command = ["node", str(ROOT / "introducer" / "test" / "local.js"), first["public_key"], str(Path(folder) / "introducer"), str(INTRODUCER)]
        self.introducer = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.introducer.stdout.readline()
        assert self.do("finish")["status"] == 200

    def ssh(self, command, data=None):
        subprocess.run(["ssh", "-o", "BatchMode=yes", LINUX, command], input=data, check=True, timeout=60)

    def do(self, command):
        self.program.stdin.write(command + "\n")
        self.program.stdin.flush()
        answer = json.loads(self.program.stdout.readline())
        if "problem" in answer:
            raise RuntimeError(f"{command}: {answer['problem']}")
        return answer

    def end(self):
        if self.introducer is not None:
            self.introducer.stdin.close()
            self.introducer.wait(timeout=20)
        self.program.stdin.close()
        self.program.wait(timeout=60)
        self.ssh(f"rm -rf {FOLDER}/code {FOLDER}/run")


def leave_home(home):
    assert home.do("away")["ended"]
    shell("svc wifi disable")


def come_home(home):
    # The app looks for home again when the network changes, so the Wi-Fi must be new
    shell("svc wifi disable")
    home.do("near")
    time.sleep(3)
    shell("svc wifi enable")


STATUS = "fetch('/admin/status').then((reply) => reply.json())"


def is_outside(wanted, seconds=30):
    """Waits until the page itself runs in this place, with an open login or without."""
    script = f"document.body.classList.contains('outside') === {json.dumps(wanted)} && {STATUS}"
    return until(lambda: (status := try_page(script)) and status["outside"] is wanted and status, seconds, 0.3)


def log_in(home):
    script = """(async () => {
      const wait = async (find) => { for (let i = 0; i < 100; i++) { const it = find(); if (it) return it; await new Promise((r) => setTimeout(r, 100)); } throw new Error("not there"); };
      const type = (input, text) => { input.value = text; };
      type(await wait(() => document.querySelector("input[name=password]")), PASSWORD);
      document.querySelector(".login form button").click();
      const code = await wait(() => document.querySelector("#login-code"));
      type(code, CODE);
      document.querySelector(".login form button").click();
      await wait(() => document.body.classList.contains("signed-in"));
      return true;
    })()"""
    code = home.do("code")["code"]
    return in_page(script.replace("PASSWORD", json.dumps(PASSWORD)).replace("CODE", json.dumps(code)))


# A video element of its own in the page, which goes the same way as those of the viewer
PLAYER = """(async () => {
  document.querySelector("#trial")?.remove();
  const video = document.createElement("video");
  video.id = "trial"; video.muted = true; video.src = "/guards/hall/segments/ID/video?t=" + Date.now();
  video.style.cssText = "position:fixed;inset:auto 0 0 0;width:100%;z-index:99";
  window.trial = { pauses: 0, errors: 0 };
  video.addEventListener("waiting", () => window.trial.pauses++);
  video.addEventListener("error", () => window.trial.errors++);
  document.body.append(video);
  const began = performance.now();
  await video.play();
  while (video.currentTime === 0) await new Promise((r) => setTimeout(r, 20));
  window.trial.pauses = 0;
  return Math.round(performance.now() - began);
})()"""
JUMP = """(async () => {
  const video = document.querySelector("#trial"), began = performance.now();
  video.currentTime = TO;
  await new Promise((done, fail) => { video.addEventListener("seeked", done, { once: true }); setTimeout(() => fail(new Error("no picture")), 15000); });
  while (video.currentTime < TO + 0.2) await new Promise((r) => setTimeout(r, 20));
  return Math.round(performance.now() - began);
})()"""
TRIAL = "({ ...window.trial, at: document.querySelector('#trial')?.currentTime, ended: document.querySelector('#trial')?.ended })"


# Notes every picture that the page draws, and when it was made, see server/tests/live_viewer.py. Ten minutes become ten seconds
WATCHED = """(() => {
  window.drawn = [];
  const draw = CanvasRenderingContext2D.prototype.drawImage, later = window.setTimeout;
  CanvasRenderingContext2D.prototype.drawImage = function (...all) {
    draw.apply(this, all);
    if (this.canvas.width !== 640 || !this.canvas.closest(".live-view")) return;
    const now = Date.now(), row = this.getImageData(0, 240, 640, 1).data;
    let made = 0;
    for (let field = 0; field < 20; field++) if (row[(field * 32 + 16) * 4] > 127) made += 2 ** field;
    window.drawn.push([now, made]);
  };
  window.setTimeout = (work, wait, ...more) => later(work, wait > 500000 ? 10000 : wait, ...more);
  location.hash = "#/camera/hall";
  return true;
})()"""
VISIBLE = "(() => { const box = document.querySelector('.live-view'); return { asks: !box.querySelector('.live-question').hidden, video: !box.querySelector('canvas').hidden, drawn: window.drawn.length }; })()"


def clock_of(home):
    """How far the clock of the phone is ahead of the one at home, in milliseconds, and how exact this is."""
    found = []
    for _ in range(4):
        began = time.time() * 1000
        at_home = home.do("live")["time"]
        middle = time.time() * 1000
        on_phone = in_page("Date.now()")
        ended = time.time() * 1000
        found.append((ended - began, (on_phone - (middle + ended) / 2) - (at_home - (began + middle) / 2)))
    return min(found)


def videos(home, wanted, seconds=8):
    return until(lambda: home.do("live")["videos"] == wanted, seconds)


def moves(seconds=8):
    """Whether new pictures of the video arrive."""
    before = in_page("window.drawn.length")
    return bool(until(lambda: in_page("window.drawn.length") > before + 5, seconds))


def try_live(home):
    home.do("film")
    time.sleep(3)
    in_page("location.reload()")
    is_outside(True, 20)
    exact, ahead = clock_of(home)
    in_page(WATCHED)
    report("the live video begins", moves(12))
    time.sleep(1)
    in_page("window.drawn.length = 0")
    time.sleep(5)
    drawn = in_page("window.drawn")
    ages = sorted((at - ahead - made + 2 ** 19) % 2 ** 20 - 2 ** 19 for at, made in drawn)
    gaps = [b[0] - a[0] for a, b in zip(drawn, drawn[1:])]
    rate, late = len(drawn) / 5, ages[int(len(ages) * 0.95)]
    detail = f"{rate:.1f} a second, half within {ages[len(ages) // 2]:.0f} ms, 95% within {late:.0f} ms, longest stop {max(gaps)} ms, clocks exact to {exact / 2:.0f} ms"
    report("it is smooth and new", rate >= 12 and late < 700, detail)
    Path(tempfile.gettempdir(), "outside-live.png").write_bytes(screen())
    report("after the limit, the page asks whether anybody watches", bool(until(lambda: in_page(VISIBLE)["asks"], 12)))
    Path(tempfile.gettempdir(), "outside-question.png").write_bytes(screen())
    report("and the encoder ends", bool(videos(home, 0)))
    in_page("document.querySelector('.live-question button').click()")
    report("it goes on after the answer", moves())

    in_page("document.querySelector('.stage-bar .play').click()")
    report("a recording ends it", bool(videos(home, 0)))
    in_page("document.querySelector('.go-live').click()")
    report("and Live brings it back", moves())
    shell("input keyevent HOME")
    began = time.monotonic()
    report("leaving the app ends it", bool(videos(home, 0)), f"after {time.monotonic() - began:.0f} s")
    report("while the line is still there", len(home.do("state")["devices"]) == 1)
    open_app()
    report("it comes back with the app", moves(12))
    in_page("location.hash = '#/cameras'")
    report("leaving the page ends it", bool(videos(home, 0)))

    # A web view that cannot unpack videos
    in_page("""(() => {
      delete window.VideoDecoder;
      window.loaded = 0;
      document.addEventListener("load", (event) => { if (event.target.closest?.(".live-view")) window.loaded++; }, true);
      location.hash = "#/camera/hall";
    })()""")
    time.sleep(6)
    loaded, seen = in_page("window.loaded"), in_page(VISIBLE)
    report("without a decoder, single pictures are shown", loaded >= 5 and not seen["video"] and videos(home, 0), f"{loaded / 6:.1f} a second")
    in_page("location.hash = '#/cameras'")


def screen():
    return subprocess.run([str(ADB), "-s", SERIAL, "exec-out", "screencap", "-p"], capture_output=True).stdout


def pair(home):
    adb("install", "-r", "-g", APK)
    shell(f"pm clear {APP}")
    shell(f"pm grant {APP} android.permission.POST_NOTIFICATIONS")
    for port in (HOME, INTRODUCER):
        adb("reverse", f"tcp:{port}", f"tcp:{port}")
    for _ in range(3):
        time.sleep(1)
        open_app()
        if until(lambda: next((node for node in nodes() if node[0] == "Type the address"), None), 10):
            press("Type the address")
        field = until(lambda: next((node for node in nodes() if "EditText" in node[2]), None), 10)
        if field:
            break
    a, b, c, d = field[1]
    shell(f"input tap {(a + c) // 2} {(b + d) // 2}; input text 127.0.0.1:{HOME}; input keyevent BACK")
    press("Connect")
    report("the app opens at home", bool(is_outside(False)))
    log_in(home)
    code = until(lambda: (reply := home.do("pair"))["status"] == 200 and reply, 30, 1)
    in_page(f"OnlyGuarderApp.pair({json.dumps(code['link'])})")
    until(lambda: home.do(f"pairing {code['id']}")["state"] == "asked")
    report("the phone is paired", home.do(f"add {code['id']}")["status"] == 200)
    time.sleep(3)


def try_openings():
    """How long the closed app takes to show the first screen, again and again."""
    took = []
    for _ in range(12):
        shell(f"am force-stop {APP}")
        time.sleep(1)
        began = time.monotonic()
        open_app()
        took.append(round(time.monotonic() - began, 1) if is_outside(True, 40) else None)
        print(f"        {time.strftime('%X')} {took[-1]} s", flush=True)
    report("the closed app opens from outside every time", None not in took and max(took) < 8, f"{sorted(took, key=str)} s")


def run(home):
    pair(home)
    leave_home(home)
    report("while it is off, the app says so", bool(shows("Video from outside is turned off", 40)))
    report("the switch goes on", home.do("switch on")["status"] == 200)
    until(lambda: home.do("state")["state"] == "ready", 30, 0.5)
    asked = home.do("state")["at_home"]
    press("Try again")
    began = time.monotonic()
    status = is_outside(True, 40)
    report("the app opens from outside", bool(status), f"about {time.monotonic() - began:.1f} s")
    report("the login at home does not count there", status and not status["logged_in"])
    report("home counts the phone", len(home.do("state")["devices"]) == 1)
    report("the login with password and code works", log_in(home) is True)
    report("the guide knows it", home.do("state")["guide"] == "used", home.do("state")["guide"])
    if PART == "short":
        return
    if PART == "openings":
        return try_openings()
    try_live(home)
    if PART == "live":
        return

    player = PLAYER.replace("ID", str(home.segment))
    first = in_page(player)
    report("a recording plays", first < 6000, f"first picture after {first} ms")
    time.sleep(20)
    trial = in_page(TRIAL)
    report("20 seconds of 720p play without a pause", trial["pauses"] == 0 and trial["errors"] == 0 and trial["at"] > 18, json.dumps(trial))
    jumps = [in_page(JUMP.replace("TO", str(to))) for to in (100, 40, 80, 10)]
    report("jumps work", max(jumps) < 3000, f"{jumps} ms")
    script = f"""(async () => {{
      const began = performance.now();
      const picture = await new Promise((done) => {{ const video = document.createElement("video"); video.preload = "metadata";
        video.src = "/guards/hall/segments/{home.segment}/video?x=1"; video.onloadedmetadata = () => done(video.duration); video.onerror = () => done(0); }});
      return [picture, Math.round(performance.now() - began)];
    }})()"""
    duration, took = in_page(script)
    report("a second video loads beside it", 119 < duration < 121, f"{took} ms")
    more = home.do("state")["at_home"][len(asked):]
    report("nothing went through the address at home", not more, " ".join(more)[:300])
    refused = in_page(f"fetch('/admin/guards/hall/segments/{home.segment}', {{ method: 'DELETE' }}).then((reply) => reply.status)")
    report("deleting is refused", refused == 403)
    saved = shell("ls /sdcard/Download")
    in_page(f"(() => {{ const link = document.createElement('a'); link.href = '/guards/hall/segments/{home.segment}/video?download=1'; link.click(); }})()")
    report("a download arrives", bool(shows("Saved in Downloads", 60)))
    # The name begins with the test camera, so another download of the phone is never taken for this one
    new = [name for name in shell("ls /sdcard/Download").splitlines() if name.startswith("hall_") and name not in saved.splitlines()]
    size = shell(f"stat -c %s '/sdcard/Download/{new[0]}'").strip() if new else ""
    wanted = home.do("size")["bytes"]
    report("and is complete", size == str(wanted), f"{size} of {wanted} bytes")
    for name in new:
        shell(f"rm '/sdcard/Download/{name}'")

    # The line breaks in the middle of a video
    in_page(player)
    home.do("end_service")
    began = time.monotonic()
    time.sleep(1)
    until(lambda: home.do("state")["state"] == "ready", 40, 0.5)
    again = until(lambda: (status := try_page(STATUS)) and status["logged_in"], 60, 0.5)
    report("after the line broke, a new one opens and the login still counts", bool(again), f"after {time.monotonic() - began:.0f} s")
    report("a recording plays again", in_page(player) < 6000)

    # Another network without home: the emulator goes back to its Wi-Fi
    shell("svc wifi enable")
    time.sleep(6)
    status = until(lambda: try_page(STATUS), 40, 0.5)
    report("after a change of the network, the line comes back", bool(status) and status["outside"] and status["logged_in"])
    first = in_page(player)
    report("and a recording plays", first < 6000, f"{first} ms")

    # The app is left and opened again
    shell("input keyevent HOME")
    left = until(lambda: not home.do("state")["devices"], 90, 1)
    report("the line ends a minute after the app was left", bool(left))
    open_app()
    status = is_outside(True, 40)
    report("and opens again with the app", bool(status) and status["logged_in"])

    # Home again
    come_home(home)
    status = is_outside(False, 40)
    report("at home, the app uses the Wi-Fi again, with the login of there", bool(status) and status["logged_in"])
    report("the line has ended", bool(until(lambda: not home.do("state")["devices"], 40, 1)))

    # Somebody in the place of the home server
    home.do("impostor on")
    leave_home(home)
    report("a false server is refused", bool(shows("was not your home server", 60)))
    heard = home.do("impostor off")["heard"]
    report("and heard nothing", bool(heard) and not any(heard), json.dumps(heard)[:200])
    press("Try again")
    report("the real one is accepted again", bool(is_outside(True, 40)))

    report("the switch goes off", home.do("switch off")["status"] == 200)
    report("an open page says so", bool(shows("Video from outside is turned off", 60)))
    home.do("switch on")
    until(lambda: home.do("state")["state"] == "ready", 40, 0.5)
    home.do("remove")
    press("Try again")
    report("a removed phone hears it", bool(shows("This phone was removed", 60)))


had_wifi = shell("settings get global wifi_on").strip() != "0"
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    home = Home(folder)
    try:
        run(home)
    except BaseException:
        Path("outside-failed.png").write_bytes(screen())
        raise
    finally:
        shell(f"svc wifi {'enable' if had_wifi else 'disable'}")
        for port in (HOME, INTRODUCER):
            adb("reverse", "--remove", f"tcp:{port}")
        adb("forward", "--remove", f"tcp:{DEBUG}")
        home.end()
print("all of it works" if not failed else f"failed: {failed}")
sys.exit(bool(failed))
