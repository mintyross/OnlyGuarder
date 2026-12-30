"""
Live video without a video track: the server compresses the pictures of a camera with ffmpeg and sends them through
TLS, which ends in the viewer and not in the line service. The pieces travel over several connections.

    python live.py make                                  makes 20 seconds of moving test pictures
    python live.py view <connections> <seconds> <kilobits>

Home skips a picture before it is compressed while the viewer is behind, so a slow line shows fewer pictures.
Both ends use the same clock, so the delay runs from the finished JPEG to the complete picture at the viewer.
Prints one line of JSON.
"""
import asyncio
import json
import resource
import ssl
import struct
import subprocess
import sys
import time
from pathlib import Path

RATE, PIECE = 15, 1100
# A picture is skipped while the oldest one that was sent and has not arrived is older than this.
# ffmpeg gives out each picture only when it gets the next one, so a picture inside ffmpeg does not count
BEHIND_S = 0.4


def make():
    Path("live").mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=size=640x480:rate={RATE},noise=alls=12:allf=t",
                    "-t", "20", "-q:v", "6", "live/%04d.jpg"], check=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2",
                    "-subj", "/CN=home", "-keyout", "live/key.pem", "-out", "live/cert.pem"], check=True, capture_output=True)


class Tunnel:
    """TLS over several channels. The pieces are numbered and put in order again before TLS sees them."""

    def __init__(self, sends, is_home):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if is_home else ssl.PROTOCOL_TLS_CLIENT)
        if is_home:
            context.load_cert_chain("live/cert.pem", "live/key.pem")
        else:
            context.check_hostname = False
            context.load_verify_locations("live/cert.pem")
        self.inside, self.outside = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = context.wrap_bio(self.inside, self.outside, server_side=is_home)
        self.sends, self.number, self.next, self.early = sends, 0, 0, {}
        self.is_ready, self.text = asyncio.Event(), bytearray()

    def flush(self):
        data = self.outside.read()
        for at in range(0, len(data), PIECE):
            self.sends[self.number % len(self.sends)](struct.pack(">I", self.number) + data[at:at + PIECE])
            self.number += 1

    def step(self):
        try:
            if not self.is_ready.is_set():
                self.tls.do_handshake()
                self.is_ready.set()
            while data := self.tls.read(65536):
                self.text += data
        except ssl.SSLWantReadError:
            pass
        self.flush()

    def take(self, piece):
        self.early[struct.unpack_from(">I", piece)[0]] = piece[4:]
        while self.next in self.early:
            self.inside.write(self.early.pop(self.next))
            self.next += 1
        self.step()

    def write(self, data):
        self.tls.write(data)
        self.flush()

    def messages(self):
        while len(self.text) >= 4 and len(self.text) >= 4 + (size := struct.unpack_from(">I", self.text)[0]):
            yield bytes(self.text[4:4 + size])
            del self.text[:4 + size]


def pack(data):
    return struct.pack(">I", len(data)) + data


async def home(seconds, kilobits):
    from aiortc import RTCPeerConnection, RTCSessionDescription

    links, channels, early, sent = [], {}, [], {}
    tunnel = None

    def take(piece):
        if tunnel is None:
            early.append(piece)
            return
        tunnel.take(piece)
        for message in tunnel.messages():
            sent.pop(struct.unpack(">I", message)[0], None)

    def opened(channel):
        # At once, because the first message can follow immediately
        channel.on("message", take)
        channels[int(channel.label)] = channel

    for offer in json.loads(sys.stdin.readline()):
        pc = RTCPeerConnection()
        pc.on("datachannel", opened)
        await pc.setRemoteDescription(RTCSessionDescription(**offer))
        await pc.setLocalDescription(await pc.createAnswer())
        links.append(pc)
    print(json.dumps([{"type": "answer", "sdp": pc.localDescription.sdp} for pc in links]), flush=True)
    while len(channels) < len(links):
        await asyncio.sleep(0.01)
    tunnel = Tunnel([channels[n].send for n in range(len(links))], True)
    for piece in early:
        take(piece)
    await tunnel.is_ready.wait()

    encoder = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0", "-fflags", "nobuffer", "-f", "mpjpeg", "-i", "-",
        "-vsync", "0", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-threads", "1", "-b:v", f"{kilobits}k",
        "-maxrate", f"{kilobits}k", "-bufsize", f"{kilobits // 2}k", "-g", "150", "-flush_packets", "1", "-f", "flv", "-",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    made, compressing, total = [], [], 0

    async def forward():
        nonlocal total
        read, number = encoder.stdout.readexactly, 0
        await read(13)
        while True:
            head = await read(11)
            body = await read(int.from_bytes(head[1:4], "big"))
            await read(4)
            # Only pictures: a video tag whose second byte says so
            if head[0] == 9 and body[1] == 1:
                compressing.append(time.monotonic() - made[number])
                sent[number] = time.monotonic()
                tunnel.write(pack(struct.pack(">Id", number, made[number]) + body))
                number, total = number + 1, total + len(body)

    forwarding = asyncio.create_task(forward())
    pictures = [path.read_bytes() for path in sorted(Path("live").glob("*.jpg"))]
    began, skipped = time.monotonic(), 0
    for count in range(seconds * RATE):
        await asyncio.sleep(max(0, began + count / RATE - time.monotonic()))
        now = time.monotonic()
        if sent and now - min(sent.values()) > BEHIND_S:
            skipped += 1
            continue
        picture = pictures[count % len(pictures)]
        made.append(now)
        encoder.stdin.write(b"--ffmpeg\r\nContent-type: image/jpeg\r\nContent-length: %d\r\n\r\n" % len(picture) + picture + b"\r\n")
    await asyncio.sleep(2)
    encoder.stdin.close()
    forwarding.cancel()
    await encoder.wait()
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    print(json.dumps({"pictures": len(made), "skipped": skipped, "megabits": round(total * 8 / 1e6 / seconds, 2),
                      "compress_ms": round(1000 * sorted(compressing)[len(compressing) // 2]) if compressing else None,
                      "ffmpeg_cpu_percent": round(100 * (used.ru_utime + used.ru_stime) / seconds)}), flush=True)
    await asyncio.to_thread(sys.stdin.read)


async def view(connections, seconds, kilobits):
    import webrtc

    process = await asyncio.create_subprocess_exec(sys.executable, "live.py", "home", str(seconds), str(kilobits),
                                                   stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=1 << 20)
    out, delays, times, links, channels = {"connections": connections, "kilobits": kilobits}, [], [], [], []
    try:
        for number in range(connections):
            links.append(webrtc.RTCPeerConnection())
            channels.append(links[-1].create_data_channel(str(number)))
        tunnel = Tunnel([channel.send for channel in channels], False)

        def take(event):
            tunnel.take(event.data)
            for message in tunnel.messages():
                number, made = struct.unpack_from(">Id", message)
                assert number == len(delays), "a picture is missing"
                times.append(time.monotonic())
                delays.append(times[-1] - made)
                tunnel.write(pack(struct.pack(">I", number)))

        are_open = [asyncio.Event() for _ in channels]
        for channel, is_open in zip(channels, are_open):
            channel.on("open", lambda event, is_open=is_open: is_open.set())
            channel.on("message", take)
        for pc in links:
            await pc.set_local_description(await pc.create_offer())
        while any(pc.ice_gathering_state != webrtc.RTCIceGatheringState.complete for pc in links):
            await asyncio.sleep(0.01)
        process.stdin.write(json.dumps([{"type": "offer", "sdp": pc.local_description.sdp} for pc in links]).encode() + b"\n")
        for pc, answer in zip(links, json.loads(await asyncio.wait_for(process.stdout.readline(), 15))):
            await pc.set_remote_description(webrtc.RTCSessionDescriptionInit(type="answer", sdp=answer["sdp"]))
        for is_open in are_open:
            await asyncio.wait_for(is_open.wait(), 15)
        began = time.monotonic()
        tunnel.step()
        await asyncio.wait_for(tunnel.is_ready.wait(), 15)
        out["tls_s"] = round(time.monotonic() - began, 2)
        out.update(json.loads(await asyncio.wait_for(process.stdout.readline(), seconds + 25)))
        ordered = sorted(delays)
        out["arrived"] = len(delays)
        out["delay_ms"] = {name: round(1000 * ordered[min(len(ordered) - 1, int(len(ordered) * part))])
                           for name, part in (("half", 0.5), ("95%", 0.95), ("99%", 0.99), ("worst", 1))}
        gaps = [b - a for a, b in zip(times, times[1:])]
        out["gaps_over_half_a_second"], out["longest_gap_ms"] = sum(gap > 0.5 for gap in gaps), round(1000 * max(gaps))
    except Exception as problem:
        out["error"] = f"{type(problem).__name__}: {problem}"
    print(json.dumps(out), flush=True)
    for pc in links:
        pc.close()
    process.kill()
    await process.wait()


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make()
    elif sys.argv[1] == "home":
        asyncio.run(home(int(sys.argv[2]), int(sys.argv[3])))
    else:
        asyncio.run(view(*map(int, sys.argv[2:5])))
