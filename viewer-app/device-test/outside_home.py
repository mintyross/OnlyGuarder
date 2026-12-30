"""
The throwaway home for outside.py, which starts it over SSH on a Linux computer. It listens only on that computer itself.
    python outside_home.py FOLDER PACKAGES HOME_PORT INTRODUCER_PORT
Every line that it reads is a command, and it answers each with one line of JSON. It ends when its input is closed.
"""
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

FOLDER, PACKAGES = Path(sys.argv[1]), sys.argv[2]
HOME, INTRODUCER = map(int, sys.argv[3:5])
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "server" / "tests")]

import uvicorn

from fastapi.testclient import TestClient

import app.main as main
import live_viewer
from pairing_helpers import current_code, log_in_with_code, query

PASSWORD, TOKEN = "only-for-this-test-server", "only-for-this-test"
SECONDS = 120


class Home:
    def __init__(self):
        self.data, self.line_folder = FOLDER / "data", FOLDER / "data-line"
        self.line_folder.mkdir()
        self.database = self.data / "onlyguarder.sqlite3"
        self.service, self.asked = None, []
        self.app = main.create_app(
            data_dir=self.data, admin_password=PASSWORD, guard_tokens={"hall": TOKEN}, local_introducer=True, line_starter=self.start_service,
        )
        self.start_web()
        self.client = log_in_with_code(self.app, self.database, "admin", PASSWORD)
        self.camera = None

    def start_web(self):
        async def noted(scope, receive, send):
            # To see from the outside whether a request came through the line or not
            if scope["type"] == "http":
                self.asked.append(scope["path"])
            await self.app(scope, receive, send)

        self.server = uvicorn.Server(uvicorn.Config(noted, host="127.0.0.1", port=HOME, log_level="error"))
        self.web = threading.Thread(target=self.server.run, daemon=True)
        self.web.start()

    def start_service(self):
        # --local, because the phone of this test can be in the same network
        self.service = subprocess.Popen(
            [sys.executable, "-I", "-B", str(ROOT / "server" / "line" / "service.py"), str(self.line_folder), PACKAGES, "--local"],
        )

    def record(self):
        """One generated recording that ended a minute ago. The number in the picture tells the second."""
        video = FOLDER / "video.mp4"
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=1280x720:rate=15:duration={SECONDS},noise=alls=12:allf=t",
             "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "2500k", "-maxrate", "2500k", "-bufsize", "5000k", "-pix_fmt", "yuv420p",
             "-g", "30", "-movflags", "+faststart", str(video)], check=True,
        )
        ended = time.time() - 60
        with video.open("rb") as file:
            self.client.post(
                "/guards/hall/segments", headers={"X-Guard-Token": TOKEN}, files={"file": ("video.mp4", file, "video/mp4")},
                data={"started_at": str(ended - SECONDS), "ended_at": str(ended)},
            ).raise_for_status()
        return {"id": query(self.database, "SELECT id FROM segments")[0][0]}

    def size(self):
        """The server writes the time into the picture of a download, which makes a new file."""
        [(number,)] = query(self.database, "SELECT id FROM segments")
        return {"bytes": len(self.client.get(f"/guards/hall/segments/{number}/video?download=1").content)}

    def away(self):
        """Home stops answering in the Wi-Fi. This also ends the connections that the phone still has open."""
        self.server.should_exit = self.server.force_exit = True
        self.web.join(20)
        return {"ended": not self.web.is_alive()}

    def near(self):
        self.start_web()
        return {}

    def new_code(self):
        query(self.database, "UPDATE users SET totp_last_step = NULL")
        return current_code(self.database, "admin")

    # The commands

    def begin(self):
        code = self.client.post("/admin/outside/code").json()["code"]
        self.ticket = self.client.post("/outside/begin", json={"code": code}).json()
        return {"public_key": self.ticket["public_key"], **self.record()}

    def finish(self):
        reply = self.client.post("/outside/finish", json={"ticket": self.ticket["ticket"], "host": f"127.0.0.1:{INTRODUCER}"})
        return {"status": reply.status_code}

    def pair(self):
        reply = self.client.post("/admin/pairings", json={})
        return {"status": reply.status_code, **reply.json()}

    def pairing(self, number):
        return self.client.get(f"/admin/pairings/{number}").json()

    def add(self, number):
        return {"status": self.client.post(f"/admin/pairings/{number}/add").status_code}

    def code(self):
        return {"code": self.new_code()}

    def switch(self, on):
        reply = self.client.put("/admin/remote", json={"is_on": on == "on", "password": PASSWORD, "code": self.new_code()})
        return {"status": reply.status_code}

    def state(self):
        guide = {step["id"]: step["state"] for step in self.client.get("/admin/guide").json()["steps"]}
        return {**self.client.get("/admin/remote").json(), "guide": guide["remote"], "at_home": self.asked}

    def remove(self):
        [(row,)] = query(self.database, "SELECT id FROM paired_devices")
        return {"status": self.client.delete(f"/me/paired-devices/{row}").status_code}

    def film(self):
        """The camera begins to send live pictures that show when they were made. It is online for two minutes."""
        guard = TestClient(self.app, headers={"X-Guard-Token": TOKEN})
        query(self.database, "INSERT OR IGNORE INTO devices (guard_id) VALUES ('hall')")
        query(self.database, "UPDATE devices SET desired_preview_fps = ?", (live_viewer.RATE,))
        guard.post("/guards/hall/heartbeat", json={"battery": 90, "queue_size": 0}).raise_for_status()
        self.camera = self.camera or live_viewer.Camera(
            lambda picture: guard.post("/guards/hall/snapshot", content=picture).raise_for_status().json()["preview_fps"],
        )
        return {}

    def live(self):
        """How many live videos are made at the moment, and the time at home."""
        return {"videos": len(self.app.state.live_videos.open), "time": time.time() * 1000}

    def end_service(self):
        self.service.kill()
        return {}

    def impostor(self, on):
        """Another server with a key of its own takes the place of the entrance, as a line service that was taken over could."""
        real, away = self.line_folder / "entrance", self.line_folder / "real"
        if on == "off":
            self.false.close()
            real.unlink()
            away.rename(real)
            return {"heard": self.heard}
        key, certificate = FOLDER / "false-key.pem", FOLDER / "false.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-subj", "/CN=home",
             "-days", "2", "-keyout", str(key), "-out", str(certificate)], check=True, capture_output=True,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)
        real.rename(away)
        self.heard, self.false = [], socket.socket(socket.AF_UNIX)
        self.false.bind(str(real))
        os.chmod(real, 0o777)
        self.false.listen()

        def accept():
            while True:
                try:
                    service, _ = self.false.accept()
                except OSError:
                    return
                try:
                    service.recv(44, socket.MSG_WAITALL)
                    service.sendall(b"+")
                    with context.wrap_socket(service, server_side=True) as line:
                        self.heard.append(line.recv(1000).decode(errors="replace"))
                except OSError:
                    self.heard.append("")

        threading.Thread(target=accept, daemon=True).start()
        return {}

    def end(self):
        if self.camera is not None:
            self.camera.stop()
        self.app.state.remote_access.stop()
        self.app.state.outside_connection.stop()
        if self.service is not None:
            self.service.kill()


home = Home()
try:
    for line in sys.stdin:
        name, *words = line.split()
        try:
            answer = getattr(home, name)(*words)
        except Exception as error:
            answer = {"problem": repr(error)}
        print(json.dumps(answer), flush=True)
finally:
    home.end()
