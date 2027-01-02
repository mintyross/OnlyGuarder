"""
Uses the fingerprint in both apps, with the real question of Android, on an emulator. A real phone cannot be touched from here.
    ../../server/.venv/Scripts/python finger.py <serial> <viewer.apk> <guard.apk>
It starts a throwaway home server on this computer, deletes the data of both test builds, and takes about five minutes.
The emulator needs no lock of its own, or the code 1111. Start it with -read-only, and it forgets the finger and the code.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from http.cookiejar import CookieJar
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "viewer" / "tests"))

import home as throwaway

SERIAL, VIEWER_APK, GUARD_APK = sys.argv[1:4]
VIEWER, GUARD = "dev.onlyguarder.viewer.test", "dev.onlyguarder.guard.test"
CODE, LOCK = "1111", "guard-test-1"
SDK = Path(os.environ.get("ANDROID_HOME") or Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk")
failed = []


def adb(*words: str) -> str:
    done = subprocess.run([str(SDK / "platform-tools" / "adb"), "-s", SERIAL, *words], capture_output=True)
    return done.stdout.decode("utf-8", "replace").replace("\r", "")


def shell(command: str) -> str:
    return adb("shell", command)


def screen() -> list[tuple[str, tuple[int, ...], str]]:
    """Every text on the screen with its place and its kind. Android cannot always answer while something moves."""
    for _ in range(5):
        shell("uiautomator dump /sdcard/window.xml")
        answer = shell("cat /sdcard/window.xml; rm /sdcard/window.xml")
        if answer.startswith("<?xml"):
            return [
                (node.get("text") or node.get("content-desc") or "", tuple(map(int, re.findall(r"\d+", node.get("bounds")))),
                 node.get("class").split(".")[-1]) for node in ET.fromstring(answer).iter("node")
            ]
        time.sleep(0.3)
    return []


def find(text: str, kind: str = "", seconds: float = 12, whole: bool = False):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        for words, place, what in screen():
            if (text == words if whole else text in words) and kind in what:
                return place
        time.sleep(0.2)
    return None


def report(name: str, ok: bool) -> None:
    print(f"{'ok    ' if ok else 'FAILED'}  {name}", flush=True)
    if not ok:
        failed.append(name)
        print("        on the screen:", [words for words, _, _ in screen() if words])


def sees(name: str, text: str) -> None:
    report(name, find(text) is not None)


def tap(text: str, kind: str = "", seconds: float = 12) -> None:
    place = find(text, kind, seconds, whole=True)
    if not place:
        raise SystemExit(f"{text!r} is not on the screen: {[words for words, _, _ in screen() if words]}")
    shell(f"input tap {(place[0] + place[2]) // 2} {(place[1] + place[3]) // 2}")


def fill(number: int, text: str) -> None:
    until, fields = time.monotonic() + 12, []
    while len(fields) <= number and time.monotonic() < until:
        fields = [place for _, place, kind in screen() if kind == "EditText"]
    left, top, right, bottom = fields[number]
    shell(f"input tap {(left + right) // 2} {(top + bottom) // 2}")
    time.sleep(0.5)
    shell(f"input text {text}; input keyevent 111")
    time.sleep(0.4)


def finger(number: int) -> None:
    time.sleep(0.8)
    adb("emu", "finger", "touch", str(number))
    time.sleep(0.3)
    adb("emu", "finger", "remove")


def open_app(app: str) -> None:
    shell(f"am start -n {app}/{app.removesuffix('.test')}.MainActivity")


def add_finger(number: int) -> None:
    before = shell("dumpsys fingerprint")
    shell("am start -a android.settings.FINGERPRINT_ENROLL")
    time.sleep(2)
    for _ in range(12):
        words = [text for text, _, _ in screen()]
        button = next((text for text in ("MORE", "I AGREE") if text in words), None)
        if any("PIN" in text for text in words):
            shell(f"input text {CODE}; input keyevent 66")
            time.sleep(1.5)
        elif button:
            tap(button)
            time.sleep(1)
        elif "DONE" in words:
            break
        else:
            finger(number)
    shell("am force-stop com.android.settings")
    count = [re.search(r'"count":(\d+)', text) for text in (before, shell("dumpsys fingerprint"))]
    if not all(count) or int(count[1][1]) <= int(count[0][1]):
        raise SystemExit("the emulator has not learned the finger")


def pairing_code(url: str) -> str:
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    for path, body in (
        ("/login", {"username": throwaway.ADMIN, "password": throwaway.ADMIN_PASSWORD}), ("/admin/pairing-codes", {"guard_id": "guard-1"}),
    ):
        ask = urllib.request.Request(url + path, json.dumps(body).encode(), {"Content-Type": "application/json", "Origin": url})
        answer = json.load(browser.open(ask))
    return answer["code"]


def try_viewer(address: str) -> None:
    switch, question = "Fingerprint on this phone", "Log in to OnlyGuarder"
    open_app(VIEWER)
    tap("Type the address")
    time.sleep(1)
    fill(0, address)
    tap("Connect")
    find("Username")
    fill(1, throwaway.ADMIN_PASSWORD)
    tap("Log in", "Button")
    tap("Not now")
    tap("Settings")
    tap("Security")
    tap(switch, "Switch")
    sees("Viewer: Android asks before it is turned on", "Turn on the fingerprint login")
    finger(1)
    time.sleep(1.5)
    tap("Back to the settings")
    tap("Log out")
    sees("Viewer: after logging out, the login offers the finger", "Use your fingerprint")
    shell(f"am force-stop {VIEWER}")
    open_app(VIEWER)
    sees("Viewer: the app asks at once when it starts", question)
    finger(7)
    time.sleep(1)
    sees("Viewer: a strange finger does not log in", question)
    finger(1)
    sees("Viewer: the finger logs in", "Set up your second factor")
    tap("Not now")
    tap("Settings")
    tap("Log out")


def try_guard(address: str, code: str) -> None:
    question, locked = "Unlock OnlyGuarder", "Recording goes on."
    open_app(GUARD)
    find("Protect this app")
    fill(0, LOCK)
    fill(1, LOCK)
    tap("Set password")
    # The test build has a low number, so it may offer the newest release
    if find("Close", seconds=4, whole=True):
        tap("Close")
    find("Pair this phone")
    for number, text in enumerate((address, "guard-1", code)):
        fill(number, text)
    tap("Continue")
    find("2 of 3")
    fill(0, "Desk")
    tap("Continue")
    tap("Save")
    sees("Guard: it records", "Pause recording")
    tap("Device")
    for _ in range(4):
        if find("Fingerprint", seconds=1, whole=True):
            break
        shell("input swipe 540 1700 540 900 300")
    tap("Fingerprint")
    sees("Guard: Android asks before it is turned on", "Turn on the fingerprint")
    finger(1)
    time.sleep(1.5)
    # After a short absence, Android has only paused the app and not stopped it
    for name, seconds in (("a short", 0.3), ("a long", 3)):
        shell("input keyevent 3")
        time.sleep(seconds)
        open_app(GUARD)
        sees(f"Guard: it asks after {name} absence", question)
        finger(7)
        time.sleep(1)
        sees("Guard: a strange finger does not open it", question)
        finger(1)
        sees("Guard: the finger opens it", "Phone")
    shell("input keyevent 3")
    time.sleep(2)
    open_app(GUARD)
    tap("Use the password", "Button")
    sees("Guard: the password is still there", locked)


def try_another_finger() -> None:
    add_finger(int(re.search(r'"count":(\d+)', shell("dumpsys fingerprint"))[1]) + 1)
    open_app(VIEWER)
    tap("Use your fingerprint")
    sees("Viewer: a new finger on the phone ends it", "The fingerprints of this phone have changed")
    shell("input keyevent 3")
    time.sleep(2)
    open_app(GUARD)
    sees("Guard: a new finger on the phone ends it", "The fingerprints of this phone have changed")
    sees("Guard: it stays locked", "Recording goes on.")


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    server = throwaway.Home(Path(folder) / "data", admin_password=throwaway.ADMIN_PASSWORD, admins_need_second_factor=False).furnish()
    try:
        for app, apk in ((VIEWER, VIEWER_APK), (GUARD, GUARD_APK)):
            adb("uninstall", app)
            adb("install", "-g", apk)
        shell(f"locksettings set-pin {CODE}; input keyevent 224; wm dismiss-keyguard")
        time.sleep(1)
        if "mDreamingLockscreen=true" in shell("dumpsys window"):
            shell(f"input text {CODE}; input keyevent 66")
        shell("input keyevent 3")
        if '"count":0' in shell("dumpsys fingerprint"):
            add_finger(1)
        address = f"http://10.0.2.2:{server.url.rsplit(':', 1)[1]}"
        try_viewer(address)
        try_guard(address, pairing_code(server.url))
        try_another_finger()
        report("no app ended by itself", not shell("logcat -d -s AndroidRuntime:E | grep onlyguarder"))
    finally:
        for app in (VIEWER, GUARD):
            shell(f"pm clear {app}")
        server.stop()
sys.exit(bool(failed))
