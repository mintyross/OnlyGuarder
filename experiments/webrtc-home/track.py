"""
The other way through WebRTC: a video track, as in a video call. Lost packets are repeated, and the speed stays the same.

    python track.py make <kilobits>            makes a moving test picture of 20 seconds with ffmpeg
    python track.py <kilobits> [seconds] [aiortc]   sends it to Chrome's engine in real time, otherwise with libdatachannel

VP8 is used because Chrome's engine brings no H.264 for Linux. The way of the packets is the same for both.
Prints one line of JSON. A freeze is what Chrome counts as one.
"""
import asyncio
import json
import re
import struct
import subprocess
import sys
import time

RATE, PACKET = 25, 1100


def make(kilobits):
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=size=640x480:rate={RATE},noise=alls=40:allf=t", "-t", "20",
        "-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-g", str(RATE * 2),
        "-b:v", f"{kilobits}k", "-minrate", f"{kilobits}k", "-maxrate", f"{kilobits}k", "-bufsize", f"{kilobits}k", f"track-{kilobits}.ivf"], check=True)


def frames(path):
    data, at = open(path, "rb").read(), 32
    while at < len(data):
        size = struct.unpack_from("<I", data, at)[0]
        yield data[at + 12:at + 12 + size]
        at += 12 + size


async def send(kilobits, seconds):
    """The home side. Reads the offer and prints the answer, then sends the pictures at their own speed."""
    import libdatachannel as rtc

    loop, gathered, is_open = asyncio.get_running_loop(), asyncio.Event(), asyncio.Event()
    offer = json.loads(sys.stdin.readline())["sdp"]
    kind, mid = int(re.search(r"a=rtpmap:(\d+) VP8/90000", offer)[1]), re.search(r"a=mid:(\S+)", offer)[1]
    config = rtc.Configuration()
    config.disable_auto_negotiation = True
    pc = rtc.PeerConnection(config)
    video = rtc.Description.Video(mid, rtc.Description.Direction.SendOnly)
    video.add_vp8_codec(kind)
    video.add_ssrc(4242, "home", "home", "video")
    track = pc.add_track(video)
    track.set_media_handler(rtc.RtcpNackResponder(2048))
    track.on_open(lambda: loop.call_soon_threadsafe(is_open.set))
    pc.on_gathering_state_change(lambda state: state == rtc.PeerConnection.GatheringState.Complete and loop.call_soon_threadsafe(gathered.set))
    pc.set_remote_description(rtc.Description(offer, "offer"))
    pc.set_local_description(rtc.Description.Type.Answer)
    await gathered.wait()
    print(json.dumps({"type": "answer", "sdp": str(pc.local_description())}), flush=True)
    await is_open.wait()
    began, number, sent = time.monotonic(), 0, 0
    for count, frame in enumerate(list(frames(f"track-{kilobits}.ivf"))[:seconds * RATE]):
        parts = [frame[at:at + PACKET] for at in range(0, len(frame), PACKET)]
        for which, part in enumerate(parts):
            # Spread over the time of the frame, so that a large picture does not fill the line at once
            await asyncio.sleep(max(0, began + (count + 0.8 * which / len(parts)) / RATE - time.monotonic()))
            last = 0x80 if which == len(parts) - 1 else 0
            head = struct.pack(">BBHII", 0x80, last | kind, number & 0xFFFF, count * 90000 // RATE, 4242)
            track.send(head + (b"\x10" if which == 0 else b"\x00") + part)
            number, sent = number + 1, sent + len(part)
    print(json.dumps({"frames": count + 1, "megabits": round(sent * 8 / 1e6 / seconds, 2)}), flush=True)
    await asyncio.to_thread(sys.stdin.read)


async def send_with_aiortc(kilobits, seconds):
    from aiortc import RTCPeerConnection, RTCSessionDescription
    from aiortc.contrib.media import MediaPlayer

    is_open, pc = asyncio.Event(), RTCPeerConnection()
    pc.on("connectionstatechange", lambda: pc.connectionState == "connected" and is_open.set())
    await pc.setRemoteDescription(RTCSessionDescription(json.loads(sys.stdin.readline())["sdp"], "offer"))
    # The pictures are passed on as they are, without a new compression
    pc.addTrack(MediaPlayer(f"track-{kilobits}.ivf", decode=False).video)
    await pc.setLocalDescription(await pc.createAnswer())
    print(json.dumps({"type": "answer", "sdp": pc.localDescription.sdp}), flush=True)
    await is_open.wait()
    await asyncio.sleep(seconds)
    print(json.dumps({"frames": f"about {seconds * RATE}"}), flush=True)
    await asyncio.to_thread(sys.stdin.read)


async def view(kilobits, seconds, library):
    import webrtc

    home = await asyncio.create_subprocess_exec(sys.executable, "track.py", "send", str(kilobits), str(seconds), library,
                                                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=1 << 20)
    pc, out, tasks = webrtc.RTCPeerConnection(), {"kilobits": kilobits, "library": library}, []

    async def watch(track):
        while True:
            await track.recv()

    pc.on("track", lambda event: tasks.append(asyncio.ensure_future(watch(event.track))) if hasattr(event.track, "recv") else None)
    pc.add_transceiver("video", webrtc.RTCRtpTransceiverInit(direction="recvonly"))
    try:
        await pc.set_local_description(await pc.create_offer())
        while pc.ice_gathering_state != webrtc.RTCIceGatheringState.complete:
            await asyncio.sleep(0.01)
        home.stdin.write(json.dumps({"sdp": pc.local_description.sdp}).encode() + b"\n")
        answer = json.loads(await asyncio.wait_for(home.stdout.readline(), 15))
        await pc.set_remote_description(webrtc.RTCSessionDescriptionInit(type="answer", sdp=answer["sdp"]))
        out["sent"] = json.loads(await asyncio.wait_for(home.stdout.readline(), seconds + 20))
        await asyncio.sleep(1)
        seen = next(value for value in (await pc.get_stats()).values() if getattr(value, "frames_decoded", None) is not None)
        for name in ("frames_received", "frames_decoded", "frames_dropped", "freeze_count", "total_freezes_duration", "packets_received", "packets_lost", "nack_count"):
            out[name] = getattr(seen, name, None)
        out["delay_s"] = round(seen.jitter_buffer_delay / max(1, seen.jitter_buffer_emitted_count), 2)
    except Exception as problem:
        out["error"] = f"{type(problem).__name__}: {problem}"
    print(json.dumps(out), flush=True)
    for task in tasks:
        task.cancel()
    pc.close()
    home.kill()
    await home.wait()


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(int(sys.argv[2]))
    elif sys.argv[1] == "send":
        asyncio.run((send_with_aiortc if sys.argv[4] == "aiortc" else send)(int(sys.argv[2]), int(sys.argv[3])))
    else:
        kilobits, seconds, library = [*sys.argv[1:], *["12", "libdatachannel"][len(sys.argv) - 2:]]
        asyncio.run(view(int(kilobits), int(seconds), library))
