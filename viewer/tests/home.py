"""
A throwaway home for the tests of the viewer: the real server with drawn cameras, on a free port of this computer.

clip.webm is a drawn minute of video. Chromium for tests cannot play the H.264 of the phones, but it plays this one under the
same address and type. ffmpeg is not used, so the tests run the same on every computer.
"""
import io
import shutil
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx2 as httpx
import uvicorn
from PIL import Image, ImageDraw

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "server"))

from app import alerts, main  # noqa: E402

ADMIN, ADMIN_PASSWORD = "admin", "only-for-this-test-home"
VIEWER, VIEWER_PASSWORD = "anna", "only-for-this-test-viewer"
CAMERAS = {"cam-kitchen": "Kitchen camera", "cam-hallway": "Front door", "cam-garage": "Garage camera"}
CLIP = HERE / "clip.webm"
MINUTES = 3
JPEG = {"Content-Type": "image/jpeg"}

# Password checks are slow on purpose. Only this throwaway home makes them quick
main.PBKDF2_ITERATIONS = 1_000
main.UNUSED_PASSWORD_HASH = main.hash_password("unused")


def no_google(*_):
    raise AssertionError("a test wanted to reach Google")


alerts.post = no_google


def copy_clip(parts, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(parts[0].path, output)
    return [0.0] * len(parts)


def export_clip(parts, output, label, progress=None):
    return copy_clip(parts, output) is not None


main.copy_clip, main.export_clip = copy_clip, export_clip


def picture(color) -> bytes:
    image = Image.new("RGB", (320, 240), color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 180, 320, 240), fill=(92, 78, 62))
    draw.rectangle((210, 60, 270, 184), fill=(132, 92, 60))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG")
    return buffer.getvalue()


def noon_zone() -> str:
    """A time zone in which it is about noon now, so that no test runs across midnight."""
    ahead = 12 - datetime.now(timezone.utc).hour
    # The sign in these names is the other way round: Etc/GMT-2 is two hours ahead
    return "Etc/GMT" if ahead == 0 else f"Etc/GMT{-ahead:+d}"


class Home:
    def __init__(self, folder: Path, **options):
        self.updates_started = []
        self.app = main.create_app(
            data_dir=folder, guard_tokens={guard: f"token-{guard}" for guard in CAMERAS},
            update_starter=lambda: self.updates_started.append(time.time()),
            introducer_starter=lambda _: None, line_starter=lambda: None, **options,
        )
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=0, ws="none", log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        until = time.monotonic() + 20
        while not self.server.started:
            assert self.thread.is_alive() and time.monotonic() < until, "the server did not start"
            time.sleep(0.02)
        self.url = "http://127.0.0.1:%d" % self.server.servers[0].sockets[0].getsockname()[1]
        self.http = httpx.Client(base_url=self.url)

    def stop(self) -> None:
        self.http.close()
        self.server.should_exit = True
        self.thread.join(10)

    def ask(self, method: str, path: str, **options):
        reply = self.http.request(method, path, **options)
        assert reply.status_code < 300, f"{method} {path}: {reply.status_code} {reply.text}"
        return reply.json()

    def phone(self, guard: str, method: str, path: str, **options):
        headers = {"X-Guard-Token": f"token-{guard}", **options.pop("headers", {})}
        return self.ask(method, f"/guards/{guard}/{path}", headers=headers, **options)

    def event(self, guard: str, started_at: float, seconds: float = 10, score: float = 0.9) -> int:
        body = {"started_at": started_at, "ended_at": started_at + seconds, "score": score}
        event = self.phone(guard, "POST", "events", json=body)["id"]
        self.phone(guard, "POST", f"events/{started_at}/picture", content=picture((90, 90, 90)), headers=JPEG)
        return event

    def segment(self, guard: str, started_at: float) -> int:
        return self.phone(
            guard, "POST", "segments", data={"started_at": started_at, "ended_at": started_at + 60},
            files={"file": ("clip.mp4", CLIP.read_bytes(), "video/mp4")},
        )["id"]

    def furnish(self) -> "Home":
        """Two rooms, two cameras that are online, one that is not, footage, incidents and an account that only watches."""
        self.ask("POST", "/login", json={"username": ADMIN, "password": ADMIN_PASSWORD})
        self.kitchen = self.ask("POST", "/admin/rooms", json={"name": "Kitchen"})["id"]
        self.hallway = self.ask("POST", "/admin/rooms", json={"name": "Hallway"})["id"]
        rooms = {"cam-kitchen": self.kitchen, "cam-hallway": self.hallway, "cam-garage": None}
        for guard, label in CAMERAS.items():
            setup = {"label": label, "room_id": rooms[guard], "general_view": False}
            self.ask("PUT", f"/admin/guards/{guard}/setup", json=setup)
        for guard, color in (("cam-kitchen", (70, 110, 150)), ("cam-hallway", (120, 100, 140))):
            self.phone(guard, "POST", "heartbeat", json={"battery": 80, "queue_size": 0})
            self.phone(guard, "POST", "snapshot", content=picture(color), headers=JPEG)
        # Whole seconds, because the page shows them. Old enough for the clean-up, which leaves out the last ten minutes
        self.footage_from = float(int(time.time()) - 1800)
        self.segments = [self.segment("cam-kitchen", self.footage_from + 60 * n) for n in range(MINUTES)]
        self.incident_at = self.footage_from + 70
        self.incident = self.event("cam-kitchen", self.incident_at)
        self.weak_at = self.footage_from + 130
        self.event("cam-kitchen", self.weak_at, score=0.3)
        # Without footage
        self.event("cam-hallway", self.footage_from + 20, score=0.7)
        viewer = {"username": VIEWER, "password": VIEWER_PASSWORD, "is_admin": False}
        self.viewer = self.ask("POST", "/admin/users", json=viewer)["id"]
        self.group = self.ask("POST", "/admin/groups", json={"name": "Family"})["id"]
        group = {"name": "Family", "room_ids": [self.kitchen], "user_ids": [self.viewer]}
        self.ask("PUT", f"/admin/groups/{self.group}", json=group)
        return self
