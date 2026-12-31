"""
Makes the pictures of the README again, after a change of the design: python pictures.py ../../docs/images

Everything in them is drawn. No picture of a real home belongs into this project.
"""
import io
import random
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter
from playwright.sync_api import sync_playwright

import home

CAMERAS = {"cam-hallway": "Front door", "cam-kitchen": "Kitchen", "cam-garage": "Garage", "cam-garden": "Terrace"}
DAY = 86400

# It is about half past eight in the evening in the pictures, so that the day is full
AHEAD = 20 - datetime.now(timezone.utc).hour
AHEAD -= 24 if AHEAD > 14 else 0
NOW = time.time()
real_gmtime = time.gmtime
# The server writes the time into the pictures of the cameras
time.localtime = lambda moment=None: real_gmtime((time.time() if moment is None else moment) + AHEAD * 3600)


def scene(guard: str, person=None) -> bytes:
    """A drawn room, twice as large as needed and then made smaller, so that its lines are smooth."""
    image = Image.new("RGB", (1280, 960))
    draw = ImageDraw.Draw(image)
    box, shape = draw.rectangle, draw.polygon

    def shade(top, bottom, start, end):
        for y in range(start, end):
            part = (y - start) / max(1, end - start)
            draw.line((0, y, 1280, y), fill=tuple(round(a + (b - a) * part) for a, b in zip(top, bottom)))

    if guard == "cam-hallway":
        shade((206, 196, 178), (184, 172, 152), 0, 640)
        shade((132, 98, 68), (104, 74, 50), 640, 960)
        for x in range(-400, 1700, 130):
            draw.line((640 + (x - 640) * 0.5, 640, x, 960), fill=(92, 64, 43), width=3)
        box((470, 120, 790, 650), fill=(238, 233, 222))
        box((492, 142, 768, 650), fill=(58, 84, 92))
        box((530, 180, 730, 330), fill=(168, 196, 204))
        draw.line((630, 180, 630, 330), fill=(58, 84, 92), width=8)
        box((530, 370, 730, 610), outline=(44, 66, 73), width=6)
        draw.ellipse((736, 410, 758, 432), fill=(222, 190, 110))
        box((120, 230, 330, 246), fill=(110, 80, 56))
        for x, color in ((140, (150, 62, 54)), (200, (64, 82, 116)), (262, (196, 168, 104))):
            shape(((x, 246), (x + 50, 246), (x + 62, 500), (x - 12, 500)), fill=color)
        box((930, 470, 1180, 660), fill=(148, 110, 76))
        box((930, 470, 1180, 486), fill=(170, 130, 92))
        draw.ellipse((1010, 372, 1100, 470), fill=(94, 130, 84))
        shape(((470, 760), (800, 760), (860, 880), (410, 880)), fill=(120, 60, 54))
    elif guard == "cam-kitchen":
        shade((222, 218, 206), (204, 198, 184), 0, 620)
        shade((172, 166, 154), (146, 140, 128), 620, 960)
        box((420, 90, 760, 330), fill=(248, 246, 238))
        box((440, 110, 582, 310), fill=(156, 194, 214))
        box((598, 110, 740, 310), fill=(156, 194, 214))
        shape(((440, 310), (440, 260), (520, 228), (582, 262), (582, 310)), fill=(104, 142, 96))
        for x in (60, 230, 800, 970):
            box((x, 70, x + 156, 290), fill=(74, 104, 98))
            box((x + 130, 170, x + 138, 210), fill=(214, 206, 188))
        box((0, 470, 1030, 500), fill=(116, 84, 60))
        for x in range(0, 1020, 172):
            box((x + 4, 504, x + 166, 740), fill=(84, 116, 110))
            box((x + 60, 524, x + 110, 532), fill=(214, 206, 188))
        box((1060, 130, 1270, 760), fill=(208, 212, 212))
        draw.line((1060, 370, 1270, 370), fill=(160, 166, 166), width=5)
        box((300, 414, 400, 470), fill=(176, 58, 48))
        draw.arc((330, 380, 372, 430), 180, 360, fill=(70, 70, 70), width=7)
        draw.ellipse((830, 430, 910, 472), fill=(226, 166, 60))
        shape(((330, 800), (950, 800), (1060, 960), (220, 960)), fill=(166, 120, 80))
    elif guard == "cam-garage":
        shade((120, 122, 124), (98, 100, 102), 0, 600)
        shade((82, 82, 84), (62, 62, 64), 600, 960)
        for y in range(90, 560, 74):
            box((90, y, 640, y + 66), fill=(150, 154, 158))
        box((760, 130, 1200, 146), fill=(120, 86, 56))
        box((760, 300, 1200, 316), fill=(120, 86, 56))
        for x, y, w, h, color in ((780, 62, 90, 68, (150, 74, 46)), (890, 40, 70, 90, (60, 92, 124)), (990, 74, 120, 56, (122, 126, 84)), (800, 220, 130, 80, (92, 98, 106)), (970, 236, 80, 64, (178, 142, 62))):
            box((x, y, x + w, y + h), fill=color)
        shape(((250, 640), (330, 510), (690, 510), (800, 640)), fill=(60, 78, 96))
        shape(((350, 632), (396, 536), (500, 536), (500, 632)), fill=(150, 172, 184))
        shape(((520, 632), (520, 536), (660, 536), (738, 632)), fill=(150, 172, 184))
        draw.rounded_rectangle((170, 630, 930, 780), 40, fill=(66, 88, 108))
        for x in (260, 720):
            draw.ellipse((x, 700, x + 130, 830), fill=(26, 26, 28))
            draw.ellipse((x + 38, 738, x + 92, 792), fill=(134, 138, 142))
        box((880, 660, 930, 692), fill=(240, 226, 170))
    else:
        shade((96, 122, 156), (196, 176, 164), 0, 430)
        shade((86, 116, 74), (62, 90, 56), 430, 700)
        shade((158, 134, 108), (128, 106, 84), 700, 960)
        for x in range(0, 1280, 64):
            shape(((x, 460), (x, 300), (x + 28, 276), (x + 56, 300), (x + 56, 460)), fill=(136, 106, 78))
        draw.ellipse((60, 40, 420, 380), fill=(66, 98, 62))
        draw.ellipse((220, 120, 500, 380), fill=(78, 112, 70))
        box((236, 330, 268, 560), fill=(84, 62, 46))
        for y in range(700, 960, 52):
            draw.line((0, y, 1280, y), fill=(108, 88, 68), width=4)
        draw.ellipse((760, 640, 1100, 730), fill=(222, 214, 196))
        box((920, 700, 940, 860), fill=(120, 110, 96))
        for x in (680, 1120):
            box((x, 610, x + 26, 860), fill=(92, 70, 52))
            box((x - 30, 730, x + 70, 752), fill=(92, 70, 52))
    if person:
        x, y, size, color = person
        body = ImageDraw.Draw(image)
        body.ellipse((x - 0.13 * size, y - size, x + 0.13 * size, y - 0.74 * size), fill=(206, 164, 134))
        body.pieslice((x - 0.145 * size, y - 1.03 * size, x + 0.145 * size, y - 0.75 * size), 180, 360, fill=(66, 46, 36))
        body.rounded_rectangle((x - 0.2 * size, y - 0.73 * size, x + 0.2 * size, y - 0.3 * size), 0.09 * size, fill=color)
        for side in (-1, 1):
            body.line((x + side * 0.18 * size, y - 0.66 * size, x + side * 0.27 * size, y - 0.36 * size), fill=color, width=round(0.09 * size))
            body.line((x + side * 0.09 * size, y - 0.34 * size, x + side * 0.13 * size, y), fill=(48, 54, 70), width=round(0.12 * size))
    held = io.BytesIO()
    image.resize((640, 480), Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.4)).save(held, "JPEG", quality=92)
    return held.getvalue()


PEOPLE = {
    "cam-hallway": [(640, 850, 560, (178, 72, 58)), (560, 800, 500, (62, 92, 132)), (700, 830, 540, (214, 180, 96))],
    "cam-kitchen": [(700, 880, 600, (62, 92, 132)), (420, 860, 580, (178, 72, 58))],
    "cam-garage": [(1050, 850, 540, (92, 110, 78))],
    "cam-garden": [(590, 830, 420, (178, 72, 58)), (420, 800, 400, (92, 110, 78))],
}


def furnish(here: home.Home, folder: Path) -> None:
    here.ask("POST", "/login", json={"username": home.ADMIN, "password": home.ADMIN_PASSWORD})
    rooms = {name: here.ask("POST", "/admin/rooms", json={"name": name})["id"] for name in ("Hallway", "Kitchen", "Garage", "Garden")}
    chance = random.Random(4)
    day = NOW + AHEAD * 3600 - (NOW + AHEAD * 3600) % DAY - AHEAD * 3600
    lively = {"cam-hallway": 11, "cam-kitchen": 14, "cam-garage": 4, "cam-garden": 6}
    with closing(sqlite3.connect(folder / "onlyguarder.sqlite3")) as db, db:
        for guard in CAMERAS:
            moment = NOW - 120 - 60 * 2100
            while moment < NOW - 120:
                # Files are only needed where something is played, and none is played here
                if not (guard == "cam-garage" and day + 9 * 3600 < moment < day + 9.6 * 3600):
                    db.execute(
                        "INSERT INTO segments (guard_id, started_at, ended_at, size_bytes, path, uploaded_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (guard, moment, moment + 60, 19_500_000, str(home.CLIP), moment + 62),
                    )
                moment += 60
    for (guard, label), room in zip(CAMERAS.items(), rooms.values()):
        here.ask("PUT", f"/admin/guards/{guard}/setup", json={"label": label, "room_id": room, "general_view": False})
        for start in (day - DAY, day):
            hours = [chance.triangular(6.6, 22.5, 18) for _ in range(lively[guard])]
            for hour in sorted(hours):
                moment = round(start + hour * 3600, 1)
                if moment > NOW - 300 or NOW - moment > 60 * 2000:
                    continue
                seconds, score = chance.randrange(6, 48), round(chance.uniform(0.35, 0.95), 2)
                here.phone(guard, "POST", "events", json={"started_at": moment, "ended_at": moment + seconds, "score": score})
                here.phone(guard, "POST", f"events/{moment}/picture", content=scene(guard, chance.choice(PEOPLE[guard])), headers=home.JPEG)
    here.ask("PUT", "/admin/settings", json={**here.ask("GET", "/admin/settings"), "quota_bytes": 400 * 10**9})
    report(here)


def report(here: home.Home) -> None:
    for number, guard in enumerate(CAMERAS):
        here.phone(guard, "POST", "heartbeat", json={"battery": 100 - 4 * number, "queue_size": 0, "recording": True, "moving": False})
        here.phone(guard, "POST", "snapshot", content=scene(guard, PEOPLE[guard][0] if guard == "cam-hallway" else None), headers=home.JPEG)


def main(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    home.CAMERAS.clear()
    home.CAMERAS.update(CAMERAS)
    zone = "Etc/GMT" if AHEAD == 0 else f"Etc/GMT{-AHEAD:+d}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as kept, sync_playwright() as playwright:
        here = home.Home(Path(kept), admin_password=home.ADMIN_PASSWORD, admins_need_second_factor=False, startup_grace_s=3600)
        furnish(here, Path(kept))
        browser = playwright.chromium.launch()

        def take(shots, **options):
            context = browser.new_context(base_url=here.url, timezone_id=zone, locale="en-GB", reduced_motion="reduce", **options)
            page = context.new_page()
            context.request.post("/login", data={"username": home.ADMIN, "password": home.ADMIN_PASSWORD})
            page.goto("/")
            context.request.post("/notifications/seen")
            page.get_by_role("button", name="Not now").click()
            for name, address in shots:
                report(here)
                page.goto(address)
                page.wait_for_timeout(1500)
                page.screenshot(path=target / f"{name}.png")
            context.close()

        large = {"viewport": {"width": 1280, "height": 800}, "device_scale_factor": 1.25}
        small = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "has_touch": True, "is_mobile": True}
        take(
            [("dashboard", "/#/dashboard"), ("camera-timeline", "/#/camera/cam-hallway"), ("cameras", "/#/cameras"), ("events", "/#/events"), ("settings", "/#/settings/storage")],
            color_scheme="dark", **large,
        )
        take([("dashboard-light", "/#/dashboard")], color_scheme="light", **large)
        take([("phone-dashboard", "/#/dashboard"), ("phone-camera", "/#/camera/cam-hallway"), ("phone-events", "/#/events")], color_scheme="dark", **small)
        browser.close()
        here.stop()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
