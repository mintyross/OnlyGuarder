"""
Measures live video from outside on a Linux computer, with the real server, line service and encoder, and with played cameras
and phones. Everything is in a temporary folder that disappears afterwards. An installed server is not touched.
    ONLYGUARDER_LINE_PACKAGES=FOLDER python measure_live.py load
    ONLYGUARDER_LINE_PACKAGES=FOLDER python measure_live.py lines
FOLDER holds the packages of line/requirements.txt. "load" shows what four recording cameras cost, without a viewer and with
three phones that watch three of them. "lines" shows the picture on three imitated mobile lines. Each takes about a minute.
"""
import http.client
import json
import multiprocessing
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

CAMERAS = ["guard-1", "guard-2", "guard-3", "guard-4"]
PORT = 8799
# A recording in 720p has 2.5 Mbit/s. The Guard sends a minute at once, here it comes in smaller parts
SEGMENT_S, SEGMENT = 5, os.urandom(2_500_000 * 5 // 8)
# Delay in one direction in seconds, share of losses, bits per second
LINES = {"20 Mbit/s, 60 ms": (0.03, 0.005, 20_000_000), "1 Mbit/s, 120 ms": (0.06, 0.005, 1_000_000), "0.4 Mbit/s, 120 ms": (0.06, 0.005, 400_000)}


def play_cameras(guards, results):
    """In a process of its own, because the pictures cost more to draw than to receive."""
    from live_viewer import Camera

    took, failed = {"picture": [], "recording": []}, []

    def post(kind, path, body, headers):
        began = time.monotonic()
        line = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
        line.request("POST", path, body, {"X-Guard-Token": "token", **headers})
        reply = line.getresponse()
        text = reply.read()
        line.close()
        took[kind].append(time.monotonic() - began)
        if reply.status != 200:
            failed.append((path, reply.status, text[:200]))
        return json.loads(text)

    def record(guard, stopping):
        while not stopping.wait(SEGMENT_S):
            now, parts = time.time(), []
            for name, value in (("started_at", now - SEGMENT_S), ("ended_at", now)):
                parts.append(f'--x\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
            parts.append(b'--x\r\nContent-Disposition: form-data; name="file"; filename="s.mp4"\r\nContent-Type: video/mp4\r\n\r\n' + SEGMENT + b"\r\n--x--\r\n")
            post("recording", f"/guards/{guard}/segments", b"".join(parts), {"Content-Type": "multipart/form-data; boundary=x"})

    stopping = threading.Event()
    for number, guard in enumerate(guards):
        Camera(lambda picture, guard=guard: post("picture", f"/guards/{guard}/snapshot", picture, {})["preview_fps"], number * 7)
        threading.Thread(target=record, args=(guard, stopping), daemon=True).start()
    while results.recv() == "report":
        now = {kind: sorted(times) for kind, times in took.items()}
        for times in took.values():
            times.clear()
        results.send({"failed": failed, **{
            kind: {"count": len(times), "95%_ms": round(1000 * times[int(len(times) * 0.95)])} for kind, times in now.items() if times
        }})


def play_phone(pipe, known, poor, guard):
    import test_line
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from live_viewer import Viewer, summary

    def ask(offer):
        pipe.send(offer)
        return pipe.recv()

    device = SimpleNamespace(private_key=load_pem_private_key(known["key"], None), fingerprint=known["fingerprint"])
    phone = test_line.Outside(SimpleNamespace(ask=ask, device=device, device_id=known["id"], database=known["database"]), poor=poor)
    phone.log_in()
    pipe.send("ready")
    seconds = pipe.recv()
    viewer = Viewer(phone.port, phone.context, phone.cookies, guard)
    began = time.monotonic()
    # The camera needs up to two seconds until it sends quickly
    shown = [each for each in viewer.watch(seconds + 3) if each[0] > began + 3]
    pipe.send({**summary(shown, seconds), "Mbit/s": round(viewer.bytes * 8 / 1e6 / (seconds + 3), 2)})
    pipe.recv()
    phone.phone.close()


def used(pid):
    """Seconds of the processor that this program has used."""
    fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def busy():
    fields = list(map(int, Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]))
    return (sum(fields) - fields[3] - fields[4]) / os.sysconf("SC_CLK_TCK")


class Measured:
    def __init__(self, folder):
        import uvicorn

        import test_line
        from app.main import create_app

        class Home(test_line.Home):
            def start_service(self):
                # Without the spy, which would cost something too
                import subprocess

                self.programs.append(subprocess.Popen(
                    [sys.executable, "-I", str(test_line.SERVICE), str(self.line_folder), test_line.PACKAGES, "--local"],
                    stderr=subprocess.PIPE, text=True,
                ))

        self.pairing, test_line.create_app = test_line.pairing_helpers, lambda **options: create_app(
            **{**options, "guard_tokens": {guard: "token" for guard in CAMERAS}},
        )
        self.home = Home(folder)
        for guard in CAMERAS:
            self.home.query("INSERT OR IGNORE INTO devices (guard_id) VALUES (?)", (guard,))
        self.home.query("UPDATE devices SET desired_preview_fps = 15")
        server = uvicorn.Server(uvicorn.Config(self.home.app, host="127.0.0.1", port=PORT, log_level="error", ws="none", lifespan="off"))
        threading.Thread(target=server.run, daemon=True).start()
        self.processes = multiprocessing.get_context("spawn")
        self.home.turn_on()
        self.cameras = self.start(play_cameras, CAMERAS, first=False)

    def start(self, work, *parts, first=True):
        here, there = self.processes.Pipe()
        self.processes.Process(target=work, args=(there, *parts) if first else (*parts, there), daemon=True).start()
        return here

    def new_phone(self, poor, guard):
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

        home = self.home
        code = home.admin.post("/admin/pairings", json={}).json()
        home.device = self.pairing.NewDevice(code["link"], name=f"Phone at {guard}")
        home.says(type="pairing_joined")
        home.says(type="pairing", data=home.device.request())
        row = home.admin.post(f"/admin/pairings/{code['id']}/add").json()["id"]
        [(home.device_id,)] = home.query("SELECT device_id FROM paired_devices WHERE id = ?", (row,))
        key = home.device.private_key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
        known = {"key": key, "fingerprint": home.device.fingerprint, "id": home.device_id, "database": home.database}
        pipe = self.start(play_phone, known, poor, guard)
        pipe.send(home.ask(pipe.recv()))
        assert pipe.recv() == "ready"
        return pipe

    def ask_at_home(self):
        """Only often enough that the cameras send quickly, so this shows the cost of their pictures alone."""
        stopping = threading.Event()

        def ask():
            while not stopping.wait(1):
                for guard in CAMERAS[:3]:
                    self.home.admin.get(f"/guards/{guard}/snapshot?live=1")

        threading.Thread(target=ask, daemon=True).start()
        return stopping

    def watch(self, name, seconds, phones=()):
        """What a time of so many seconds costs, in percent of one of the processor's threads."""
        self.cameras.send("report")
        self.cameras.recv()
        for phone in phones:
            phone.send(seconds)
        # Until the videos run
        time.sleep(3)
        encoders = [video.encoder.pid for video in self.home.app.state.live_videos.open.values()]
        programs = {"server": [os.getpid()], "line service": [self.home.programs[-1].pid], "encoders": encoders}
        before, busy_before, began = {part: sum(map(used, pids)) for part, pids in programs.items()}, busy(), time.monotonic()
        time.sleep(seconds - 1)
        took = time.monotonic() - began
        cost = {part: round(100 * (sum(map(used, pids)) - before[part]) / took) for part, pids in programs.items()}
        cost["whole computer, with the played cameras and phones"] = round(100 * (busy() - busy_before) / took)
        print(f"{name}\n  percent of one of {os.cpu_count()} threads: {cost}")
        for phone in phones:
            print("  phone:", phone.recv())
        self.cameras.send("report")
        print("  cameras:", self.cameras.recv(), flush=True)

    def end(self, phones):
        for phone in phones:
            phone.send("end")
        self.cameras.send("end")
        self.home.access.stop()
        for program in self.home.programs:
            program.kill()


def main(part):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        measured = Measured(Path(folder))
        if part == "load":
            measured.watch("Four cameras record, and nobody watches", 8)
            stopping = measured.ask_at_home()
            measured.watch("Three of them send 15 pictures a second, as for a viewer at home", 12)
            stopping.set()
            phones = [measured.new_phone(None, guard) for guard in CAMERAS[:3]]
            measured.watch("Three phones watch from outside", 15, phones)
        else:
            phones = [measured.new_phone(poor, guard) for poor, guard in zip(LINES.values(), CAMERAS)]
            measured.watch(f"Three lines at once: {'; '.join(LINES)}", 25, phones)
        measured.end(phones)
        # The threads of the played introducer would keep it open
        sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main(sys.argv[1])
