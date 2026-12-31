"""
Tries the alerts with the real app, the real server and introducer code on this computer, and Google in between.
    ../../server/.venv/Scripts/python alerts.py SERIAL app-debug.apk [offline | asleep]
With "offline" it tries the offline alarm instead, with an introducer whose clock is quicker. "asleep" waits up to 50
minutes until the app finds a silent home by itself in deep sleep.
The phone needs the Google Play services. Only the test build dev.onlyguarder.viewer.test is touched, and its data
is deleted first. At the end the phone sleeps and wakes as before.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "server" / "tests")]

import uvicorn
from websockets.sync.client import connect

import app.main as main
from app import outside
from pairing_helpers import log_in_with_code

SERIAL, APK = sys.argv[1:3]
PART = "".join(sys.argv[3:])
ADB = Path(os.environ.get("ANDROID_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk") / "platform-tools" / "adb"
APP, PASSWORD = "dev.onlyguarder.viewer.test", "only-for-this-test-server"
HOME, INTRODUCER, DEBUG = 8797, 8798, 9336
backups, failed = [], []


def adb(*args):
    done = subprocess.run([str(ADB), "-s", SERIAL, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    return done.stdout


def shell(command):
    return adb("shell", command)


def report(name, ok, detail=""):
    print(f"{'ok    ' if ok else 'FAILED'}  {name}{f': {detail}' if detail else ''}", flush=True)
    if not ok:
        failed.append(name)


def until(check, seconds=20.0, pause=0.1):
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        value = check()
        if value:
            return value
        time.sleep(pause)
    return None


def nodes():
    page = shell("uiautomator dump /sdcard/u.xml >/dev/null 2>&1; cat /sdcard/u.xml; rm -f /sdcard/u.xml")
    return [(re.search(r'text="([^"]*)"', n)[1], [int(x) for x in re.findall(r"\d+", re.search(r'bounds="([^"]*)"', n)[1])], n)
            for n in re.findall(r"<node [^>]*>", page)]


def shows(words, seconds=15):
    return until(lambda: next((node for node in nodes() if words in node[0]), None), seconds)


def press(words):
    node = until(lambda: next((node for node in nodes() if node[0] == words), None))
    if node is None:
        raise SystemExit(f"no button \"{words}\" among {[text for text, _, _ in nodes() if text]}")
    a, b, c, d = node[1]
    shell(f"input tap {(a + c) // 2} {(b + d) // 2}")


def in_page(script):
    process = shell(f"pidof {APP}").strip()
    adb("forward", f"tcp:{DEBUG}", f"localabstract:webview_devtools_remote_{process}")
    pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{DEBUG}/json"))
    with connect(pages[0]["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")) as line:
        line.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": script}}))
        return line.recv(10)


def notifications():
    return shell(f"dumpsys notification --noredact | grep -A60 'pkg={APP} ' | grep -E 'android.(title|text)='")


def on_top():
    return shell("dumpsys activity activities | grep -m1 -i topResumedActivity")


def open_app():
    shell(f"am start -W -n {APP}/dev.onlyguarder.viewer.MainActivity")


def close_app():
    """Leaves the app and ends its process, as Android does when it needs the memory."""
    shell("input keyevent HOME")
    time.sleep(4)
    shell(f"am kill {APP}")
    return shell(f"pidof {APP}").strip() == ""


class Home:
    """The server, and what it knows about the phone."""

    def __init__(self, folder):
        self.database = Path(folder) / "onlyguarder.sqlite3"
        self.app = main.create_app(data_dir=Path(folder), admin_password=PASSWORD, admins_need_second_factor=False, local_introducer=True)
        self.alerts = self.app.state.phone_alerts
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=HOME, log_level="error"))
        threading.Thread(target=self.server.run, daemon=True).start()
        self.client = log_in_with_code(self.app, self.database, "admin", PASSWORD)

    def sql(self, text, *params):
        with sqlite3.connect(self.database, timeout=10) as db:
            rows = db.execute(text, params).fetchall()
        db.close()
        return rows

    def phone(self):
        columns = "push_address, push_confirmed_at, push_tested_at"
        return dict(zip(("address", "confirmed", "tested"), self.sql(f"SELECT {columns} FROM paired_devices")[0]))

    def alert(self, words):
        """Sends an alert and returns after how many seconds the phone has confirmed it, or None when the backup went out."""
        began, before = time.monotonic(), len(backups)
        self.alerts.submit(f"Motion: {words}", "Motion at 12:00")
        waits = lambda: any(words in entry[2].title for entry in list(self.alerts.waiting.values()))
        until(lambda: not waits(), 45, 0.02)
        took = time.monotonic() - began
        time.sleep(0.5)
        return None if any(words in text for text in backups[before:]) else took


def silent_home(home, is_silent):
    """Cuts the connection of the server to the introducer, or lets it come back."""
    connection = home.app.state.outside_connection
    if is_silent:
        def fail(host):
            raise OSError("cut off for this test")

        connection.connect_once = fail
    else:
        vars(connection).pop("connect_once", None)
    connection.address_changed()


def run_offline(home):
    alarm = home.app.state.home_alarm
    page = lambda: home.client.get("/admin/offline-alarm").json()
    tell = lambda name, seconds, check, words: report(name, bool(until(check, seconds, 0.5)), words())
    seen = lambda: " | ".join(line.split("=", 1)[1].strip() for line in notifications().splitlines())[:300]
    shows_note = lambda words: (lambda: words in notifications())

    def come_back(name, confirmed):
        known = len(page()["silences"])
        silent_home(home, False)
        until(lambda: len(page()["silences"]) > known, 30)
        silences = page()["silences"]
        report(name, len(silences) > known and silences[0]["confirmed"] is confirmed, json.dumps(silences[:1]))
        tell("the phone hears that home is back", 20, shows_note("Your home is back"), seen)
        tell("the notification about the silence is corrected", 20, shows_note("Your home was silent"), seen)
        until(lambda: page()["state"] == "watching", 20)
        time.sleep(2)

    shell(f"dumpsys deviceidle whitelist -{APP}")
    pair_and_turn_on(home)
    report("the app asks whether it may work in the background", bool(shows("look by itself", 10)))
    press("Allow")
    allow = until(lambda: next((node for node in nodes() if node[0] in ("Allow", "ALLOW")), None), 10)
    if allow:
        press(allow[0])
    tell("Android allows it", 10, lambda: APP in shell("dumpsys deviceidle whitelist"), lambda: "")
    tell("the introducer watches for this phone", 20, lambda: page()["state"] == "watching" and page()["watched"] == 1, lambda: page()["state"])
    report("the question every 15 minutes is planned", "SilenceJob" in shell(f"dumpsys jobscheduler {APP}"))
    report("and the one for deep sleep", "SilenceReceiver" in shell("dumpsys alarm"))

    report("the app is closed", close_app())
    home.client.post("/admin/offline-alarm/test")
    tell("a test through the introducer is confirmed by the closed app", 30, lambda: page()["phones"][0]["test"]["confirmed_at"], lambda: json.dumps(page()["phones"][0]["test"]))
    report("the test is shown", "Test of the offline alarm" in notifications())

    close_app()
    began = time.monotonic()
    silent_home(home, True)
    tell("a silent home sets off the alarm on the closed app", 60, shows_note("Your home has gone silent"), lambda: f"{time.monotonic() - began:.0f} s, due after 15 s")
    tell("the app adds the time from the introducer", 20, shows_note("Silent since"), seen)
    come_back("the introducer knew that the phone showed it", True)

    # The app asks by itself, when Google brings nothing
    close_app()
    real = alarm.seal
    alarm.seal = lambda *parts: {**(sealed := real(*parts)), "address": sealed["address"][:60] + "x" * 60}
    alarm.sync()
    silent_home(home, True)
    time.sleep(22)
    report("without Google there is no alarm yet", "Your home has gone silent" not in notifications(), seen())
    planned = shell(f"cmd jobscheduler run -f {APP} 4").strip()
    tell("the app's own question finds the silence", 30, shows_note("Your home has gone silent"), lambda: planned)
    alarm.seal = real
    come_back("home is back after that", False)

    close_app()
    shell("dumpsys battery unplug; input keyevent SLEEP")
    time.sleep(2)
    shell("dumpsys deviceidle force-idle deep")
    began = time.monotonic()
    silent_home(home, True)
    tell("the alarm arrives in deep sleep", 60, shows_note("Your home has gone silent"), lambda: f"{shell('dumpsys deviceidle get deep').strip()}, {time.monotonic() - began:.0f} s")
    tell("and is completed there", 20, shows_note("Silent since"), seen)
    shell("dumpsys deviceidle unforce; dumpsys battery reset; input keyevent WAKEUP; wm dismiss-keyguard")
    come_back("it was confirmed in deep sleep", True)

    home.client.post("/admin/offline-alarm/pause", json={"hours": 1})
    until(lambda: page()["state"] == "paused")
    time.sleep(2)
    close_app()
    silent_home(home, True)
    time.sleep(30)
    shell(f"cmd jobscheduler run -f {APP} 4")
    time.sleep(8)
    report("a pause holds the alarm back", "Your home has gone silent" not in notifications(), seen())
    silent_home(home, False)


def run_asleep(home):
    """Only the app's own question can find the silence, and the phone stays in deep sleep all the time."""
    page = lambda: home.client.get("/admin/offline-alarm").json()
    pair_and_turn_on(home)
    shell(f"dumpsys deviceidle whitelist +{APP}")
    close_app()
    open_app()
    until(lambda: "SilenceReceiver" in shell("dumpsys alarm"), 30, 1)
    until(lambda: page()["state"] == "watching", 20)
    alarm = home.app.state.home_alarm
    real = alarm.seal
    alarm.seal = lambda *parts: {**(sealed := real(*parts)), "address": sealed["address"][:60] + "x" * 60}
    alarm.sync()
    close_app()
    shell("dumpsys battery unplug; input keyevent SLEEP")
    time.sleep(2)
    shell("dumpsys deviceidle force-idle deep")
    began = time.monotonic()
    silent_home(home, True)
    found = until(lambda: "Your home has gone silent" in notifications(), 50 * 60, 20)
    report("the app finds the silence in deep sleep without Google", bool(found), f"{(time.monotonic() - began) / 60:.0f} min, {shell('dumpsys deviceidle get deep').strip()}")


def pair_and_turn_on(home):
    adb("install", "-r", "-g", APK)
    shell(f"pm clear {APP}")
    shell(f"pm revoke {APP} android.permission.POST_NOTIFICATIONS 2>/dev/null")
    for port in (HOME, INTRODUCER):
        adb("reverse", f"tcp:{port}", f"tcp:{port}")
    # Clearing the data can still end the app after its first start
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
    until(lambda: not shows("Connecting", 1), 20)
    code = until(lambda: (reply := home.client.post("/admin/pairings")).status_code == 200 and reply.json(), 30)
    time.sleep(2)
    in_page(f"OnlyGuarderApp.pair({json.dumps(code['link'])})")
    asked = until(lambda: home.client.get(f"/admin/pairings/{code['id']}").json()["state"] == "asked")
    report("the phone asks to be paired", bool(asked))
    home.client.post(f"/admin/pairings/{code['id']}/add")
    # The app turns on its alerts by itself, and only the question of Android is left
    allow = until(lambda: next((node for node in nodes() if node[0] in ("Allow", "ALLOW")), None), 5)
    if allow:
        press(allow[0])
    began = time.monotonic()
    report("alerts are turned on after the first test has arrived", bool(shows("Alerts are on.", 60)), f"{time.monotonic() - began:.1f} s")
    report("home has the address and a confirmation", bool(until(lambda: home.phone()["confirmed"], 10)))


def run(home):
    pair_and_turn_on(home)
    took = home.alert("Open")
    report("an alert while the app is open is confirmed", took is not None, took and f"{took:.2f} s")

    # The button for the setup of the introducer. The app opens only the pages that it knows itself
    in_page("OnlyGuarderApp.openCloudflare('https://example.net')")
    time.sleep(2)
    report("the page cannot open another address", APP in on_top())
    in_page("OnlyGuarderApp.openCloudflare('approval')")
    report("the page of Cloudflare opens in the browser", bool(until(lambda: APP not in on_top(), 10)) and "dat=https://dash.cloudflare.com/" in shell("dumpsys activity activities"))
    # The browser can still open a page of its own, and then the start of the app never reports its end
    time.sleep(4)
    open_app()
    # The same for the setup of Telegram
    in_page("OnlyGuarderApp.openTelegram('example.net/x_bot', 'ABCD2345')")
    time.sleep(2)
    report("the page cannot open another chat address", APP in on_top())
    in_page("OnlyGuarderApp.openTelegram('BotFather', '')")
    report("BotFather opens outside the app", bool(until(lambda: APP not in on_top(), 10)) and "dat=https://t.me/" in shell("dumpsys activity activities"))
    time.sleep(4)
    open_app()

    report("the app is closed", close_app())
    took = home.alert("Closed")
    report("an alert wakes the closed app and is confirmed", took is not None, took and f"{took:.2f} s")
    report("the notification shows it", "Motion: Closed" in notifications())

    began = len(home.alerts.sent_ids)
    for number in range(3):
        home.alerts.submit(f"Motion: Quick {number}", "Motion at 12:00")
    report("three quick alerts are confirmed", bool(until(lambda: not home.alerts.waiting, 20)) and not any("Quick" in text for text in backups))

    close_app()
    shell("dumpsys battery unplug; input keyevent SLEEP")
    time.sleep(2)
    shell("dumpsys deviceidle force-idle deep")
    state = shell("dumpsys deviceidle get deep").strip()
    took = home.alert("Asleep")
    report("an alert in deep sleep is confirmed", took is not None and state == "IDLE", f"{state}, {took:.2f} s" if took else state)
    shell("dumpsys deviceidle unforce; dumpsys battery reset; input keyevent WAKEUP; wm dismiss-keyguard")

    # The address is lost at home. Opening the app brings a new one
    old = home.phone()["address"]
    home.sql("UPDATE paired_devices SET push_address = NULL")
    open_app()
    report("opening the app renews a lost address", bool(until(lambda: home.phone()["address"] not in (None, old), 60)))
    time.sleep(3)
    took = home.alert("Renewed")
    report("alerts arrive at the new address", took is not None, took and f"{took:.2f} s")

    # Nothing from home for more than 36 hours, found by the daily check of the closed app
    close_app()
    old = home.phone()["address"]
    file = f"/data/data/{APP}/shared_prefs/alerts.xml"
    shell(f"run-as {APP} sed -i 's/name=\"heard_at\" value=\"[0-9]*\"/name=\"heard_at\" value=\"1000\"/' {file}")
    planned = shell(f"cmd jobscheduler run -f {APP} 3").strip()
    report("the daily check of the phone renews the address", bool(until(lambda: home.phone()["address"] not in (None, old), 60)), planned)
    time.sleep(3)
    report("alerts arrive after the check", home.alert("Checked") is not None)

    # The words of a tapped alert, where the viewer cannot be reached
    close_app()
    adb("reverse", "--remove", f"tcp:{HOME}")
    id = re.findall(r"&quot;id&quot;:&quot;([^&]+)&quot;,&quot;title&quot;:&quot;Motion: Checked", shell(f"run-as {APP} cat {file}"))
    shell(f"am start -W -n {APP}/dev.onlyguarder.viewer.MainActivity --es alert {id[0] if id else 'none'}")
    report("a tapped alert is shown away from home", bool(shows("Motion: Checked", 40)))
    adb("reverse", f"tcp:{HOME}", f"tcp:{HOME}")

    # Like the first start after an update from a version without alerts
    close_app()
    settings = f"/data/data/{APP}/shared_prefs"
    shell(f"run-as {APP} cp {settings}/alerts.xml {settings}/kept; run-as {APP} rm {settings}/alerts.xml")
    shell(f"run-as {APP} sed -i '/offered_alerts/d' {settings}/home.xml")
    open_app()
    report("a paired phone is asked once", bool(shows("can now reach this phone", 10)))
    close_app()
    open_app()
    report("and not again", not shows("can now reach this phone", 5))
    close_app()
    shell(f"run-as {APP} mv {settings}/kept {settings}/alerts.xml")

    # Last, because it ends the process
    shell(f"pm revoke {APP} android.permission.POST_NOTIFICATIONS")
    began = time.monotonic()
    took = home.alert("Not allowed")
    report("without permission nothing is confirmed and the backup goes out", took is None, f"{time.monotonic() - began:.0f} s")
    report("the backup says so", any("Not allowed" in text and "No phone has confirmed" in text for text in backups))


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    main.send_telegram = lambda token, chat, text: backups.append(text)
    home = Home(folder)
    home.sql("INSERT OR REPLACE INTO settings (key, value) VALUES ('telegram_bot_token', '1:x'), ('telegram_chat_id', '42')")
    setup = home.client.post("/outside/begin", json={"code": home.client.post("/admin/outside/code").json()["code"]}).json()
    command = ["node", str(ROOT / "introducer" / "test" / "local.js"), setup["public_key"], str(Path(folder) / "introducer"), str(INTRODUCER)]
    if PART:
        command.append("test/quick.js")
        outside.ALIVE_EVERY_S = 1
    introducer = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        introducer.stdout.readline()
        home.client.post("/outside/finish", json={"ticket": setup["ticket"], "host": f"127.0.0.1:{INTRODUCER}"})
        {"": run, "offline": run_offline, "asleep": run_asleep}[PART](home)
    finally:
        shell("dumpsys deviceidle unforce; dumpsys battery reset")
        home.app.state.outside_connection.stop()
        introducer.stdin.close()
        introducer.wait(timeout=20)
print("all of it works" if not failed else f"failed: {failed}")
sys.exit(bool(failed))
