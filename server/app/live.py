"""
Smooth live video for phones outside. A camera sends single pictures, and ffmpeg turns them into H.264, which needs about a
tenth of the data. Every phone gets an encoder of its own, because each line is behind by a different amount.

A phone begins a video with POST /guards/ID/live and gets its "id". Then it keeps a few requests GET /guards/ID/live?id=ID&after=N
open at the same time. Each one waits for new parts and takes all of them: {"parts": [[NUMBER, KIND, BASE64], ...]}. The
numbers begin at 1 and have no gaps, so the phone can put the parts in order. KIND is:

    0   the settings of the decoder (avcC). A picture that needs no earlier one follows
    1   a picture that needs no earlier one
    2   a picture that needs the ones before it

"after" is the last part up to which the phone has everything. This is how the server knows that the phone is behind, and it
then leaves pictures out before they are compressed. So a slow line shows fewer pictures and does not fall behind. The answers
are JSON, because the app hands only text to the page.

A video ends when the phone stops asking, when it begins another one, or with its line.
"""

import collections
import logging
import secrets
import subprocess
import threading
import time
from typing import Callable, Optional

log = logging.getLogger("onlyguarder")

SETTINGS, FULL, CHANGE = range(3)
# A picture is left out while the oldest part that the phone does not have is older than this, besides the time that the line
# itself needs. More of that than MOST_ROUND_S does not count
BEHIND_S = 0.4
MOST_ROUND_S = 0.6
HOLD_S = 3.0
END_AFTER_S = 5.0
# Requests of one phone that may wait at the same time. An older one was probably given up by the phone
MOST_WAITING = 4
# A camera sends 640 by 480 or upright. The encoder needs even numbers
SIDE = 640
KILOBITS = 800


def encoder_command(ffmpeg: str) -> list[str]:
    """
    Pictures come in as "mpjpeg", which names the length of each. ffmpeg counts 25 of them as a second, so 15 a second need
    about 0.5 Mbit/s. FLV marks the settings and every picture in what comes out. The option "-fflags nobuffer" does not belong
    here, because it drops the first picture.
    """
    return [
        ffmpeg, "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0", "-f", "mpjpeg", "-i", "-",
        "-vsync", "0", "-vf", f"scale='min({SIDE},iw)':'min({SIDE},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-profile:v", "baseline", "-preset", "veryfast", "-tune", "zerolatency",
        "-threads", "1", "-b:v", f"{KILOBITS}k", "-maxrate", f"{KILOBITS}k", "-bufsize", f"{KILOBITS // 2}k", "-g", "150",
        "-flush_packets", "1", "-f", "flv", "-",
    ]


class LiveVideo:
    """One camera for one phone. Two threads of its own feed the encoder and read from it."""

    def __init__(self, guard_id: str, command: list[str], ended: Callable[["LiveVideo"], None]) -> None:
        self.id = secrets.token_urlsafe(12)
        self.guard_id = guard_id
        self.command = command
        self.ended = ended
        self.changed = threading.Condition()
        # Everything below is used only while holding it
        self.newest: Optional[tuple[tuple, bytes]] = None
        self.parts: list[tuple[int, int, bytes]] = []
        self.last_number = 0
        # The parts that the phone has not confirmed, with the time when each was made
        self.unseen: collections.deque = collections.deque()
        self.quickest = MOST_ROUND_S
        self.last_turn = 0
        self.asked_at = time.monotonic()
        self.has_ended = False
        self.encoder: Optional[subprocess.Popen] = None
        self.thread = threading.Thread(target=self.feed, name="live-video", daemon=True)
        self.thread.start()

    # What the server calls

    def show(self, size: tuple, picture: bytes) -> None:
        """A new picture of the camera. One that was not compressed yet is out of date and left out."""
        with self.changed:
            self.newest = size, picture
            self.changed.notify_all()

    def take(self, after: int) -> Optional[list[tuple[int, int, bytes]]]:
        """The parts that nobody has taken yet. Waits for them a moment. None when the video has ended."""
        with self.changed:
            self.asked_at = now = time.monotonic()
            while self.unseen and self.unseen[0][0] <= after:
                self.quickest = min(self.quickest, now - self.unseen.popleft()[1])
            self.last_turn += 1
            turn = self.last_turn
            self.changed.notify_all()

            def is_given_up() -> bool:
                return self.last_turn - turn >= MOST_WAITING

            self.changed.wait_for(lambda: self.has_ended or self.parts or is_given_up(), HOLD_S)
            if self.has_ended:
                return None
            if is_given_up():
                return []
            parts, self.parts = self.parts, []
            return parts

    def end(self) -> None:
        """From every thread, and without waiting."""
        with self.changed:
            self.has_ended = True
            self.changed.notify_all()
            if self.encoder is not None:
                self.encoder.kill()

    # The threads

    def is_behind(self, now: float) -> bool:
        return bool(self.unseen) and now - self.unseen[0][1] > BEHIND_S + self.quickest

    def next_picture(self) -> Optional[tuple[tuple, bytes]]:
        """Waits for a picture that the encoder should get. Returns None when the video has ended."""
        with self.changed:
            while True:
                now, until = time.monotonic(), self.asked_at + END_AFTER_S
                if self.has_ended or now >= until:
                    return None
                # While the phone is behind, only its next request changes something
                if self.newest is not None and not self.is_behind(now):
                    picture, self.newest = self.newest, None
                    return picture
                self.changed.wait(until - now)

    def feed(self) -> None:
        reader = size = None
        try:
            while (found := self.next_picture()) is not None:
                # A phone that was turned gives another shape, which needs a new beginning
                if found[0] != size:
                    self.stop_encoder(reader)
                    reader = self.start_encoder()
                size, picture = found
                self.encoder.stdin.write(b"--ffmpeg\r\nContent-type: image/jpeg\r\nContent-length: %d\r\n\r\n" % len(picture) + picture + b"\r\n")
                self.encoder.stdin.flush()
        except OSError as error:
            if not self.has_ended:
                log.warning("The encoder of a live video stopped (%s)", type(error).__name__)
        finally:
            self.end()
            self.stop_encoder(reader)
            self.ended(self)

    def start_encoder(self) -> threading.Thread:
        encoder = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        with self.changed:
            self.encoder = encoder
            if self.has_ended:
                encoder.kill()
        reader = threading.Thread(target=self.read, args=(encoder,), name="live-video-reader", daemon=True)
        reader.start()
        return reader

    def stop_encoder(self, reader: Optional[threading.Thread]) -> None:
        """After this, nothing of the old encoder arrives any more."""
        encoder = self.encoder
        if encoder is None:
            return
        with self.changed:
            self.encoder = None
        encoder.kill()
        encoder.wait()
        if reader is not None:
            reader.join()
        encoder.stdout.close()
        try:
            encoder.stdin.close()
        except OSError:
            # The rest of a picture that it did not read any more
            pass

    def read(self, encoder: subprocess.Popen) -> None:
        """An FLV file: 13 bytes, and then tags with 11 bytes before and 4 bytes after each content."""
        read = encoder.stdout.read
        read(13)
        while len(head := read(11)) == 11:
            size = int.from_bytes(head[1:4], "big")
            body = read(size)
            if len(body) < size or len(read(4)) < 4:
                break
            # Only video. The second byte tells settings and pictures apart, and the first one the kind of picture
            if head[0] != 9 or size <= 5 or body[1] > 1:
                continue
            kind = SETTINGS if body[1] == 0 else FULL if body[0] >> 4 == 1 else CHANGE
            with self.changed:
                self.last_number += 1
                self.parts.append((self.last_number, kind, body[5:]))
                self.unseen.append((self.last_number, time.monotonic()))
                self.changed.notify_all()
        with self.changed:
            # It ended by itself, so no other picture will come
            if self.encoder is encoder:
                self.has_ended = True
                self.changed.notify_all()


class LiveVideos:
    """The open videos, at most one for each line. command_of returns how to start the encoder, or None without ffmpeg."""

    def __init__(self, command_of: Callable[[], Optional[list[str]]]) -> None:
        self.command_of = command_of
        self.lock = threading.Lock()
        self.open: dict = {}

    def begin(self, line, guard_id: str) -> Optional[LiveVideo]:
        """Returns None when this server cannot compress videos."""
        command = self.command_of()
        if command is None:
            return None
        video = LiveVideo(guard_id, command, lambda ended: self.forget(line, ended))
        with self.lock:
            before = self.open.get(line)
            self.open[line] = video
        if before is not None:
            before.end()
        return video

    def forget(self, line, video: LiveVideo) -> None:
        with self.lock:
            if self.open.get(line) is video:
                del self.open[line]

    def find(self, line, guard_id: str, id: str) -> Optional[LiveVideo]:
        with self.lock:
            video = self.open.get(line)
        return video if video is not None and video.id == id and video.guard_id == guard_id else None

    def end_of(self, line) -> None:
        """The line has ended. From every thread, and without waiting."""
        with self.lock:
            video = self.open.get(line)
        if video is not None:
            video.end()

    def of_camera(self, guard_id: str) -> list[LiveVideo]:
        with self.lock:
            return [video for video in self.open.values() if video.guard_id == guard_id]
