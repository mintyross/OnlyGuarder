"""
Tries the way of step 1 in docs/REMOTE_VIDEO_PLAN.md with a phone. Run it on the computer with the USB cable:

    python run.py prepare <ssh name of the home server>            once, copies everything into a temporary folder there
    python run.py go <ssh name> [serial of the phone] [--short]    about three minutes and 60 MB of mobile data
    python run.py clean <ssh name>                                 removes the folder and the app again

The phone must use mobile data with Wi-Fi off. The offer and the answer travel through the cable and SSH, everything
else goes directly between the phone and the home server. Only generated videos are used, and the installed server is
not touched. The report holds counts and times, and no addresses.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE, FOLDER, PORT, APP = Path(__file__).parent, "/tmp/og-phone-trial", 8941, "dev.onlyguarder.trial"
APK = HERE / "app/build/outputs/apk/debug/app-debug.apk"
ADB = Path(os.environ.get("ANDROID_HOME") or Path(os.environ.get("LOCALAPPDATA", ""), "Android/Sdk"), "platform-tools", "adb")


def ssh(host, command, **more):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", host, command], check=True, text=True, **more)


def prepare(host):
    ssh(host, f"mkdir -p {FOLDER} && cd {FOLDER} && python3 -m venv v && v/bin/pip -q install aiortc==1.18.0")
    subprocess.run(["scp", "-q", str(HERE / "home.py"), f"{host}:{FOLDER}/"], check=True)
    ssh(host, f"cd {FOLDER} && v/bin/python home.py make && ls -la video.mp4 | cut -d' ' -f5")


def go(host, serial=None, short=False):
    def adb(*command, check=True):
        return subprocess.run([str(ADB), *(["-s", serial] if serial else []), *command], check=check, capture_output=True, text=True, timeout=90).stdout

    subprocess.run(["scp", "-q", str(HERE / "home.py"), f"{host}:{FOLDER}/"], check=True)
    home = subprocess.Popen(["ssh", "-o", "BatchMode=yes", host, f"cd {FOLDER} && exec v/bin/python home.py"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    config = {"key": json.loads(home.stdout.readline())["key"], "connections": 4, "stun": True, "speed_bytes": 5_000_000 if short else 8_000_000,
              "play_seconds": 12 if short else 60, "jumps": [70, 20] if short else [80, 15, 60, 30, 90], "live_seconds": 10 if short else 40}
    result, finished = {}, threading.Event()

    class Cable(BaseHTTPRequestHandler):
        def do_GET(self):
            self.reply(json.dumps(config))

        def do_POST(self):
            text = self.rfile.read(int(self.headers["Content-Length"])).decode()
            if self.path == "/offers":
                home.stdin.write(json.dumps({"stun": config["stun"], "offers": json.loads(text)}) + "\n")
                home.stdin.flush()
                answer = json.loads(home.stdout.readline())
                result["home_addresses_ms"], result["home_addresses"] = answer["addresses_ms"], answer["kinds"]
                self.reply(json.dumps(answer["answers"]))
                return
            self.reply("")
            if self.path == "/stage":
                print(text, flush=True)
            elif self.path == "/result" and not finished.is_set():
                result.update(json.loads(text))
                finished.set()

        def reply(self, text):
            self.send_response(200)
            self.send_header("Content-Length", str(len(text.encode())))
            self.end_headers()
            self.wfile.write(text.encode())

        def log_message(self, *_):
            pass

    cable = ThreadingHTTPServer(("127.0.0.1", PORT), Cable)
    threading.Thread(target=cable.serve_forever, daemon=True).start()
    try:
        adb("install", "-r", str(APK))
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        adb("logcat", "-c", check=False)
        # The web view does not name the kind of network, but Android lists the networks that are connected
        listed = [line for line in adb("shell", "dumpsys", "connectivity").splitlines() if "NetworkAgentInfo" in line]
        result["networks"] = sorted({kind for line in listed for kind in re.findall(r"Transports: ([A-Z|]+)", line)})
        adb("shell", "am", "force-stop", APP)
        adb("shell", "am", "start", "-W", "-n", f"{APP}/.TrialActivity")
        if not finished.wait(120 if short else 300):
            result["error"] = "no report in time"
        if "error" in result:
            result["log"] = [line[-300:] for line in adb("logcat", "-d", "-s", "PhoneTrial", "chromium", "AndroidRuntime", check=False).splitlines()[-25:]]
    finally:
        adb("shell", "am", "force-stop", APP, check=False)
        adb("reverse", "--remove", f"tcp:{PORT}", check=False)
        cable.shutdown()
        try:
            result.update(json.loads(home.communicate("", timeout=15)[0].strip().splitlines()[-1]))
        except (IndexError, ValueError, OSError, subprocess.TimeoutExpired):
            home.kill()
    print(json.dumps(result, indent=1))
    judge(result)


def judge(result):
    """The goals of the plan"""
    link, recording, live = (result.get(name) or {} for name in ("connection", "recording", "live"))
    jumps = recording.get("jumps_ms", [])
    print()
    for name, is_met, seen in (
        ("The phone used mobile data", result.get("networks") == ["CELLULAR"], ", ".join(result.get("networks", []))),
        ("Connected within 2 s", link.get("connect_ms", 10 ** 6) <= 2000, f"{link.get('connect_ms')} ms"),
        ("720p with at most one pause", recording.get("pauses", 99) <= 1, f"{recording.get('pauses')} pauses, {recording.get('played_s')} of {recording.get('watched_s')} s"),
        ("Jumps within 3 s", bool(jumps) and all(isinstance(ms, int) and ms <= 3000 for ms in jumps), str(jumps)),
        ("HTTPS is fast enough for 720p", result.get("speed", {}).get("megabits", 0) >= 4, f"{result.get('speed', {}).get('megabits')} Mbit/s"),
        ("Live: 12 pictures a second, at most 0.5 s late", live.get("per_second", 0) >= 12 and live.get("most_ms", 10 ** 6) <= 500,
         f"{live.get('per_second')} a second, {live.get('half_ms')} ms, 95% within {live.get('most_ms')} ms"),
    ):
        print(f"{'yes' if is_met else 'NO '}  {name}: {seen}")


def clean(host, serial=None):
    ssh(host, f"rm -rf {FOLDER}")
    subprocess.run([str(ADB), *(["-s", serial] if serial else []), "uninstall", APP])


if __name__ == "__main__":
    words = [word for word in sys.argv[2:] if word != "--short"]
    if sys.argv[1] == "go":
        go(*words, short="--short" in sys.argv)
    else:
        {"prepare": prepare, "clean": clean}[sys.argv[1]](*words)
