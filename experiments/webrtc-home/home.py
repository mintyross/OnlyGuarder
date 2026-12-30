"""
The home side of the comparison: python home.py aiortc | libdatachannel | wrtc

Reads the offers of the viewer as one line of JSON, one for each connection, and prints the answers in the same way. After that the viewer asks
for data over the data channel: {"id": 1, "size": 1000000}, or "stop", or "usage". Every message with data begins with
the id in 4 bytes. The data is the same for every library, so the viewer can check it.
"""
import asyncio
import hashlib
import json
import resource
import sys
import time

PIECE = 16_000
# How much may wait inside the library, so that a stop takes effect soon
HIGH, LOW = 1_000_000, 500_000
DATA = b"".join(hashlib.sha256(n.to_bytes(4, "big")).digest() for n in range(1_000_000 // 32))
STUN = "stun.cloudflare.com:3478"
# With IPv6 that is announced but does not work, the search for addresses takes very long. The useful ones come at once
SEARCH_S = 1


class Serving:
    """The same for all libraries. waiting() is how many bytes wait inside the library, and room is set when few are left."""

    def __init__(self, send, waiting):
        self.send, self.waiting = send, waiting
        self.room, self.task = asyncio.Event(), None

    def take(self, text):
        if text == "stop":
            if self.task:
                self.task.cancel()
            self.send(json.dumps({"stopped": True}))
        elif text == "usage":
            used = resource.getrusage(resource.RUSAGE_SELF)
            self.send(json.dumps({"cpu": used.ru_utime + used.ru_stime, "megabytes": used.ru_maxrss // 1024, "at": time.monotonic()}))
        else:
            self.task = asyncio.create_task(self.answer(**json.loads(text)))

    async def answer(self, id, size):
        head, sent = id.to_bytes(4, "big"), 0
        while sent < size:
            while self.waiting() > HIGH:
                self.room.clear()
                if self.waiting() > LOW:
                    await self.room.wait()
            start = sent % len(DATA)
            part = DATA[start:start + min(PIECE, size - sent)]
            self.send(head + part)
            sent += len(part)
            await asyncio.sleep(0)


async def with_aiortc(offer, stun):
    from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

    pc = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer("stun:" + STUN)] if stun else []))

    @pc.on("datachannel")
    def opened(channel):
        serving = Serving(channel.send, lambda: channel.bufferedAmount)
        channel.bufferedAmountLowThreshold = LOW
        channel.on("bufferedamountlow", serving.room.set)
        channel.on("message", serving.take)

    await pc.setRemoteDescription(RTCSessionDescription(**offer))
    await pc.setLocalDescription(await pc.createAnswer())
    return pc, {"type": "answer", "sdp": pc.localDescription.sdp}


async def with_wrtc(offer, stun):
    import webrtc

    pc = webrtc.RTCPeerConnection(webrtc.RTCConfiguration(ice_servers=[webrtc.RTCIceServer(urls="stun:" + STUN)] if stun else []))

    def opened(event):
        channel = event.channel
        serving = Serving(channel.send, lambda: channel.buffered_amount)
        channel.buffered_amount_low_threshold = LOW
        channel.on("bufferedamountlow", lambda event: serving.room.set())
        channel.on("message", lambda event: serving.take(event.data))

    pc.on("datachannel", opened)
    await pc.set_remote_description(webrtc.RTCSessionDescriptionInit(type="offer", sdp=offer["sdp"]))
    await pc.set_local_description(await pc.create_answer())
    ends = time.monotonic() + SEARCH_S
    while pc.ice_gathering_state != webrtc.RTCIceGatheringState.complete and time.monotonic() < ends:
        await asyncio.sleep(0.01)
    return pc, {"type": "answer", "sdp": pc.local_description.sdp}


async def with_libdatachannel(offer, stun):
    import libdatachannel as rtc

    loop, gathered, kept = asyncio.get_running_loop(), asyncio.Event(), []
    config = rtc.Configuration()
    if stun:
        config.ice_servers = [rtc.IceServer("stun:" + STUN)]
    pc = rtc.PeerConnection(config)

    # The library calls from its own threads
    def opened(channel):
        kept.append(channel)
        serving = Serving(channel.send, channel.buffered_amount)
        channel.set_buffered_amount_low_threshold(LOW)
        channel.on_buffered_amount_low(lambda: loop.call_soon_threadsafe(serving.room.set))
        channel.on_message(lambda message: loop.call_soon_threadsafe(serving.take, message))

    def gathering(state):
        if state == rtc.PeerConnection.GatheringState.Complete:
            loop.call_soon_threadsafe(gathered.set)

    pc.on_data_channel(opened)
    pc.on_gathering_state_change(gathering)
    pc.set_remote_description(rtc.Description(offer["sdp"], "offer"))
    try:
        await asyncio.wait_for(gathered.wait(), SEARCH_S)
    except TimeoutError:
        pass
    return (pc, kept), {"type": "answer", "sdp": str(pc.local_description())}


async def main():
    offers = json.loads(sys.stdin.readline())
    links = await asyncio.gather(*(globals()["with_" + sys.argv[1]](offer, "--stun" in sys.argv) for offer in offers))
    print(json.dumps([answer for _, answer in links]), flush=True)
    await asyncio.to_thread(sys.stdin.read)


if __name__ == "__main__":
    asyncio.run(main())
