"""
The home side of the trial, in a temporary folder on the home server. run.py copies and starts it.

    python home.py make     makes the generated videos and a key
    python home.py          the line: reads the offers as one line of JSON, prints the key and the answers

The line holds the connections and passes the bytes of each stream to the server, a process of its own behind a local
socket. HTTPS ends in that server, so the line cannot read anything. Both end when the input ends.
"""
import asyncio
import hashlib
import json
import re
import ssl
import struct
import subprocess
import sys
import time
from pathlib import Path

DATA, CLOSE, ALLOW = 0, 1, 2
HEAD = struct.Struct(">BII")
PIECE = 16_000
# How much may wait in each connection, so that a jump takes effect soon
WAITING = 64_000
# How much one stream may send before the phone has used it
AHEAD = 1_000_000
RATE, BEHIND_S = 15, 0.4
SOCKET = "home.sock"


def make():
    run = lambda *command: subprocess.run(command, check=True, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Like the recordings of the Guard: H.264 with sound, and the index at the end of the file
    run("ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25,noise=alls=20:allf=t", "-f", "lavfi", "-i", "sine=frequency=300",
        "-t", "100", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "50", "-b:v", "2550k", "-minrate", "2550k",
        "-maxrate", "2550k", "-bufsize", "2550k", "-nal-hrd", "cbr", "-c:a", "aac", "-b:a", "64k", "video.mp4")
    Path("live").mkdir(exist_ok=True)
    run("ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc2=size=640x480:rate={RATE},noise=alls=12:allf=t", "-t", "20", "-q:v", "6", "live/%04d.jpg")
    run("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "30",
        "-subj", "/CN=home", "-keyout", "key.pem", "-out", "cert.pem")


def known_key():
    public = subprocess.run("openssl x509 -in cert.pem -pubkey -noout | openssl pkey -pubin -outform DER", shell=True, check=True, capture_output=True)
    return hashlib.sha256(public.stdout).hexdigest()


# The server

async def live(write, drain, waiting, is_gone, seconds):
    encoder = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0", "-fflags", "nobuffer", "-f", "mpjpeg", "-i", "-",
        "-vsync", "0", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-profile:v", "baseline", "-preset", "veryfast", "-tune", "zerolatency", "-threads", "1",
        "-b:v", "800k", "-maxrate", "800k", "-bufsize", "400k", "-g", "150", "-flush_packets", "1", "-f", "flv", "-",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    made = []

    async def forward():
        read, number = encoder.stdout.readexactly, 0
        await read(13)
        while True:
            head = await read(11)
            body = await read(int.from_bytes(head[1:4], "big"))
            await read(4)
            if head[0] != 9 or body[1] > 1:
                continue
            kind = 0 if body[1] == 0 else 1 if body[0] >> 4 == 1 else 2
            write(struct.pack(">IBd", len(body) - 5, kind, made[number] * 1000 if kind else 0) + body[5:])
            number += kind > 0

    forwarding = asyncio.create_task(forward())
    pictures = [path.read_bytes() for path in sorted(Path("live").glob("*.jpg"))]
    began, free_at = time.monotonic(), time.monotonic()
    try:
        for count in range(seconds * RATE):
            await asyncio.sleep(max(0, began + count / RATE - time.monotonic()))
            if is_gone():
                break
            # Left out before the compression while earlier pictures still wait here
            if not waiting():
                free_at = time.monotonic()
            elif time.monotonic() - free_at > BEHIND_S:
                continue
            await drain()
            picture = pictures[count % len(pictures)]
            made.append(time.time())
            encoder.stdin.write(b"--ffmpeg\r\nContent-type: image/jpeg\r\nContent-length: %d\r\n\r\n" % len(picture) + picture + b"\r\n")
        await asyncio.sleep(1)
    finally:
        forwarding.cancel()
        encoder.kill()
        await encoder.wait()


async def serve(reader, writer):
    try:
        asked = (await reader.readuntil(b"\r\n\r\n")).decode()
        path, query = [*asked.split(" ")[1].split("?"), ""][:2]

        # After a jump nobody reads the rest, and asyncio does not stop the writing
        def is_gone():
            return reader.at_eof() or writer.is_closing()

        def head(status, kind, size=None, more=""):
            length = f"Content-Length: {size}\r\n" if size is not None else ""
            writer.write(f"HTTP/1.1 {status}\r\nContent-Type: {kind}\r\n{length}{more}Connection: close\r\n\r\n".encode())

        if path == "/time":
            text = str(time.time() * 1000).encode()
            head("200 OK", "text/plain", len(text))
            writer.write(text)
        elif path == "/bytes":
            left = min(int(query.split("=")[1]), 50_000_000)
            head("200 OK", "application/octet-stream", left)
            block = Path("video.mp4").read_bytes()[1000:101_000]
            while left > 0 and not is_gone():
                writer.write(block[:left])
                left -= len(block)
                await writer.drain()
        elif path == "/live":
            head("200 OK", "application/octet-stream")
            await live(writer.write, writer.drain, writer.transport.get_write_buffer_size, is_gone, min(int(query.split("=")[1]), 600))
        elif path == "/video.mp4":
            size = Path("video.mp4").stat().st_size
            match = re.search(r"\r\nRange: bytes=(\d+)-(\d*)", asked, re.I)
            start, end = (int(match[1]), min(int(match[2] or size - 1), size - 1)) if match else (0, size - 1)
            head("206 Partial Content", "video/mp4", end - start + 1, f"Accept-Ranges: bytes\r\nContent-Range: bytes {start}-{end}/{size}\r\n")
            with open("video.mp4", "rb") as file:
                file.seek(start)
                while start <= end and not is_gone():
                    part = file.read(min(65536, end - start + 1))
                    writer.write(part)
                    start += len(part)
                    await writer.drain()
        else:
            head("404 Not Found", "text/plain", 0)
        await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError, ssl.SSLError):
        pass
    finally:
        writer.close()


async def server():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("cert.pem", "key.pem")
    listening = await asyncio.start_unix_server(serve, SOCKET, ssl=context)
    print("ready", flush=True)
    await listening.serve_forever()


# The line

class Line:
    def __init__(self):
        self.channels, self.streams, self.room = [], {}, asyncio.Event()
        self.carried = 0

    def add(self, channel):
        self.channels.append(channel)
        channel.bufferedAmountLowThreshold = WAITING // 2
        channel.on("bufferedamountlow", self.room.set)
        channel.on("message", self.take)

    def take(self, message):
        kind, id, number = HEAD.unpack_from(message)
        if kind == CLOSE:
            if stream := self.streams.pop(id, None):
                stream["task"].cancel()
            return
        stream = self.streams.get(id)
        if stream is None:
            if kind == ALLOW:
                return
            stream = self.streams[id] = {"early": {}, "next": 0, "arrived": asyncio.Queue(), "allowed": AHEAD, "more": asyncio.Event()}
            stream["task"] = asyncio.create_task(self.carry(id, stream))
        if kind == ALLOW:
            stream["allowed"] += struct.unpack_from(">I", message, HEAD.size)[0]
            stream["more"].set()
            return
        stream["early"][number] = message[HEAD.size:]
        while stream["next"] in stream["early"]:
            stream["arrived"].put_nowait(stream["early"].pop(stream["next"]))
            stream["next"] += 1

    async def send(self, message):
        while True:
            channel = min((channel for channel in self.channels if channel.readyState == "open"), key=lambda channel: channel.bufferedAmount, default=None)
            if channel is None:
                raise ConnectionError("the phone has gone")
            if channel.bufferedAmount < WAITING:
                channel.send(message)
                self.carried += len(message)
                return
            self.room.clear()
            await self.room.wait()

    async def carry(self, id, stream):
        # A small buffer, so that the server notices soon when the line is slow
        reader, writer = await asyncio.open_unix_connection(SOCKET, limit=32_768)

        async def upwards():
            while True:
                writer.write(await stream["arrived"].get())

        up, number = asyncio.create_task(upwards()), 0
        try:
            while data := await reader.read(PIECE):
                while stream["allowed"] <= 0:
                    stream["more"].clear()
                    await stream["more"].wait()
                stream["allowed"] -= len(data)
                await self.send(HEAD.pack(DATA, id, number) + data)
                number += 1
            await self.send(HEAD.pack(CLOSE, id, number))
        except ConnectionError:
            pass
        finally:
            up.cancel()
            writer.close()


async def main():
    from aioice.ice import Connection
    from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

    # The library asks through every network card and waits five seconds for those without internet
    Connection.get_component_candidates.__defaults__ = (1,)
    Path(SOCKET).unlink(missing_ok=True)
    behind = await asyncio.create_subprocess_exec(sys.executable, "home.py", "server", stdout=asyncio.subprocess.PIPE)
    await behind.stdout.readline()
    try:
        print(json.dumps({"key": known_key()}), flush=True)
        request = json.loads(await asyncio.to_thread(sys.stdin.readline))
        line, links, began = Line(), [], time.monotonic()

        async def link(offer):
            pc = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer("stun:stun.cloudflare.com:3478")] if request["stun"] else []))
            links.append(pc)
            pc.on("datachannel", line.add)
            await pc.setRemoteDescription(RTCSessionDescription(**offer))
            await pc.setLocalDescription(await pc.createAnswer())
            return {"type": "answer", "sdp": pc.localDescription.sdp}

        answers = await asyncio.gather(*map(link, request["offers"]))
        kinds = re.findall(r" typ (\w+)", answers[0]["sdp"])
        print(json.dumps({"answers": answers, "addresses_ms": round(1000 * (time.monotonic() - began)),
                          "kinds": {kind: kinds.count(kind) for kind in kinds}}), flush=True)
        await asyncio.to_thread(sys.stdin.read)
        print(json.dumps({"carried_megabytes": round(line.carried / 1e6, 1)}), flush=True)
        for pc in links:
            await pc.close()
    finally:
        behind.kill()
        await behind.wait()
        Path(SOCKET).unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["make"]:
        make()
    else:
        asyncio.run(server() if sys.argv[1:] == ["server"] else main())
