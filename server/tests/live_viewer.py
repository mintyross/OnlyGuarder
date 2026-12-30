"""
A camera and a viewer of its live video, for test_line.py, measure_live.py and viewer-app/device-test. Every picture carries
the time when it was made as a row of black and white fields, which survive the compression. So the viewer knows how old each
picture is that it shows. The viewer needs PyAV, which is one of the packages of the line service.
"""
import base64
import http.client
import io
import json
import random
import threading
import time

from PIL import Image, ImageDraw, ImageFilter

WIDTH, HEIGHT, RATE = 640, 480, 15
# The time in milliseconds, without the higher digits
FIELDS, FIELD = 20, 32
ROW = 224


def scenes(count=30):
    """A room with something that moves through it, and with the noise of a cheap camera."""
    chance = random.Random(1)
    room = Image.new("RGB", (WIDTH, HEIGHT), (96, 90, 84))
    draw = ImageDraw.Draw(room)
    for _ in range(150):
        x, y, shade = chance.randrange(WIDTH), chance.randrange(HEIGHT), chance.randrange(40, 220)
        draw.rectangle((x, y, x + chance.randrange(10, 120), y + chance.randrange(10, 90)), (shade, chance.randrange(40, 220), shade))
    room = room.filter(ImageFilter.GaussianBlur(1))
    made = []
    for number in range(count):
        picture = Image.blend(room, Image.effect_noise((WIDTH, HEIGHT), 60).convert("RGB"), 0.12)
        at = 40 + abs(number * 2 - count) * 480 // count
        ImageDraw.Draw(picture).ellipse((at, 280, at + 90, 440), (200, 60, 40))
        made.append(picture)
    return made


def with_time(scene):
    picture, draw_at = scene.copy(), int(time.time() * 1000) % (1 << FIELDS)
    draw = ImageDraw.Draw(picture)
    for field in range(FIELDS):
        shade = 255 if draw_at >> field & 1 else 0
        draw.rectangle((field * FIELD, ROW, (field + 1) * FIELD - 1, ROW + FIELD - 1), (shade,) * 3)
    file = io.BytesIO()
    picture.save(file, "JPEG", quality=80)
    return file.getvalue()


def age_of(frame):
    """The age of a decoded picture in seconds, from the brightness of the middle of each field."""
    plane = frame.planes[0]
    row = bytes(plane)[(ROW + FIELD // 2) * plane.line_size:]
    made = sum(1 << field for field in range(FIELDS) if row[field * FIELD + FIELD // 2] > 127)
    age = (int(time.time() * 1000) - made) % (1 << FIELDS)
    return (age - (1 << FIELDS) if age > 1 << (FIELDS - 1) else age) / 1000


class Camera:
    """Sends pictures as fast as the server wants them, like the Guard. send(picture) returns the wanted rate."""

    def __init__(self, send, begin_with=0):
        self.send, self.sent, self.stopping = send, 0, threading.Event()
        self.scenes = scenes()
        self.sent = begin_with
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stopping.is_set():
            began = time.monotonic()
            rate = self.send(with_time(self.scenes[self.sent % len(self.scenes)]))
            self.sent += 1
            self.stopping.wait(max(0, 1 / rate - (time.monotonic() - began)))

    def stop(self):
        self.stopping.set()
        self.thread.join(10)


class Viewer:
    """Asks for the live video like the page of the viewer. port and context belong to a phone with a line."""

    def __init__(self, port, context, cookies, guard, requests=3):
        self.port, self.context, self.guard, self.requests = port, context, guard, requests
        self.headers = {"Cookie": "; ".join(f"{name}={value}" for name, value in cookies.items())}
        self.lock = threading.Lock()
        self.early, self.complete, self.bytes = {}, 0, 0
        # When each picture was shown, and how old it was
        self.shown, self.problem = [], None
        self.decoder = None

    def connect(self):
        return http.client.HTTPSConnection("127.0.0.1", self.port, context=self.context, timeout=30)

    def ask(self, line, method, path):
        line.request(method, path, headers=self.headers)
        reply = line.getresponse()
        body = reply.read()
        assert reply.status == 200, (reply.status, body)
        return json.loads(body), len(body)

    def watch(self, seconds):
        line = self.connect()
        id = self.ask(line, "POST", f"/guards/{self.guard}/live")[0]["id"]
        line.close()
        ends = time.monotonic() + seconds
        workers = [threading.Thread(target=self.run, args=(id, ends)) for _ in range(self.requests)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        if self.problem:
            raise self.problem
        return self.shown

    def run(self, id, ends):
        line = self.connect()
        try:
            while time.monotonic() < ends and self.problem is None:
                answer, size = self.ask(line, "GET", f"/guards/{self.guard}/live?id={id}&after={self.complete}")
                with self.lock:
                    self.bytes += size
                    self.early.update({number: (kind, base64.b64decode(data)) for number, kind, data in answer["parts"]})
                    while self.complete + 1 in self.early:
                        self.complete += 1
                        self.show(*self.early.pop(self.complete))
        except Exception as problem:
            self.problem = problem
        finally:
            line.close()

    def show(self, kind, data):
        import av

        if kind == 0:
            self.decoder = av.CodecContext.create("h264", "r")
            self.decoder.extradata = data
            self.decoder.thread_count = 1
            return
        for frame in self.decoder.decode(av.Packet(data)):
            self.shown.append((time.monotonic(), age_of(frame)))


def summary(shown, seconds):
    ages, gaps = sorted(age for _, age in shown), [b[0] - a[0] for a, b in zip(shown, shown[1:])]
    if not gaps:
        return {"shown": len(shown)}
    return {
        "a_second": round(len(shown) / seconds, 1), "half_s": round(ages[len(ages) // 2], 2), "95%_s": round(ages[int(len(ages) * 0.95)], 2),
        "worst_s": round(ages[-1], 2), "stops_over_half_a_second": sum(gap > 0.5 for gap in gaps), "longest_stop_s": round(max(gaps), 2),
    }
