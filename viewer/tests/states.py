"""
Answers that a throwaway home cannot give by itself, because they need Cloudflare, Google, Telegram or a real phone.
draw puts them in the place of the real ones. test_the_drawn_answers_look_like_the_real_ones compares their names.
"""
import json
import math
import time

NOW = int(time.time())
OFF = {"state": "off", "since": None, "host": None}


def paired(number, name, state="", kind="phone"):
    alerts = {"state": state, "confirmed_at": NOW - 4000} if kind == "phone" else None
    return {"id": number, "name": name, "kind": kind, "paired_at": NOW - 900_000, "last_seen_at": NOW - 600, "alerts": alerts}


def days():
    for ago in reversed(range(30)):
        used = {"rows_written": 1500 + int(1200 * math.sin(ago)), "requests": 500 + 20 * ago} if ago < 26 else None
        yield {"day": time.strftime("%Y-%m-%d", time.gmtime(NOW - 86400 * ago)), "used": used}


def steps(**changes):
    states = {"factor": "on", "outside": "connected", "phone": "paired", "alerts": "off", "test": "none", "alarm": "none", "backup": "off", "remote": "off"}
    states.update(changes)
    done = {"on", "connected", "paired", "arrived", "watching", "ready", "used"}
    return {
        "steps": [{"id": name, "state": state, "done": state in done} for name, state in states.items()],
        "next": next((name for name, state in states.items() if state not in done), None), "phone": {"id": 1, "name": "Pixel 9"},
    }


STATES = {
    "/admin/outside": {
        "state": "connected", "since": NOW - 90_000, "host": "onlyguarder.example.workers.dev", "reason": None, "is_old": False,
        "needs_update": False, "can_set_up": True, "setup": None,
    },
    "/admin/remote": {"is_on": True, "state": "ready", "devices": [{"name": "Pixel 9", "username": "admin", "since": NOW - 700}]},
    "/admin/cloud-limits": {
        "state": "connected", "reported_at": NOW - 50, "limit": 100_000, "warn_at_percent": 70, "starts_again_at": NOW + 34_000,
        "today": {"rows_written": 75_000, "requests": 640}, "days": list(days()),
    },
    "/admin/offline-alarm": {
        "state": "watching", "watched": True, "wait_minutes": 5, "paused_until": None, "paused_by": None, "other_phones": [],
        "phones": [{"name": "Pixel 9", "username": "admin", "confirmed_at": NOW - 40_000, "missed": False, "test": None}],
        "silences": [{"since": NOW - 900_000, "until": NOW - 890_000, "cause": "The internet was gone.", "sent": True, "confirmed": True}],
    },
    "/admin/telegram": {"is_on": True, "bot": "my_home_bot", "chat": "Anna", "setup": None},
    "/admin/guide": steps(),
    "/admin/update": {
        "state": "idle", "message": "No update has run yet.", "installed_commit": "0123456789abcdef", "installed_version": "1.0.0", "source": "releases",
        "updated_at": NOW - 90_000,
    },
    "/admin/system": {
        "cpu_percent": 23, "cpu_cores": 4, "load_average": 0.6, "memory_total_bytes": 8e9, "memory_used_bytes": 7.6e9,
        "disk_total_bytes": 2.4e11, "disk_free_bytes": 9e10, "footage_bytes": 3e10, "temperature_c": 54, "uptime_s": 900_000, "app_uptime_s": 80_000,
        "history_s": 3600, "history": [[NOW - 3600 + 15 * n, 20 + 10 * math.sin(n / 9), 90 + n / 60] for n in range(240)],
    },
    "/me/second-factor": {"enabled": True, "since": NOW - 9_000_000, "recovery_codes_left": 2, "setup_needs_code": True},
    "/me/paired-devices": [paired(1, "Pixel 9", "on"), paired(2, "The old phone in the kitchen drawer", "silent"), paired(3, "Laptop", kind="computer")],
}


class Drawn:
    """state can be changed while the page is open, and sent holds what the page has sent."""

    def __init__(self, visit, names, changes):
        self.home = visit.home.url
        self.sent = []
        self.answers = {}
        self.state = {name: json.loads(json.dumps(STATES[name])) for name in names}
        for name, change in changes.items():
            self.change(name, **change)
        for name in self.state:
            visit.page.route(f"{visit.home.url}{name}", self.answer)
            visit.page.route(f"{visit.home.url}{name}/**", self.answer)
            visit.page.route(f"{visit.home.url}{name}?*", self.answer)

    def change(self, name, **values):
        self.state[name] = {**self.state[name], **values}

    def answer(self, route):
        path = route.request.url.removeprefix(self.home).partition("?")[0]
        if route.request.method == "GET" and path in self.state:
            route.fulfill(json=self.state[path])
            return
        self.sent.append((route.request.method, path, route.request.post_data_json))
        route.fulfill(json=self.answers.get((route.request.method, path), {}))


def draw(visit, *names, **changes):
    """The names of the answers to draw, all of them without a name. Changes are given as offline_alarm={"state": "paused"}."""
    paths = {name.partition("/")[2].partition("/")[2].replace("-", "_"): name for name in STATES}
    return Drawn(visit, names or STATES, {paths[name]: change for name, change in changes.items()})


def from_outside(visit):
    """The page as it is when the phone comes through the introducer."""
    def answer(route):
        reply = route.fetch()
        route.fulfill(json={**reply.json(), "outside": True})

    visit.page.route("**/admin/status", answer)
