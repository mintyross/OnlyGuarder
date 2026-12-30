"""
A phone outside, for test_line.py and separation/prove.py: the other end of line/service.py, with the same library. Every
connection to its port on this computer becomes one stream through the line, so a test can use Python's own HTTPS.

A poor line is played by a relay between the two ends that holds back and drops packets, and can make them wait in line.
"""

import asyncio
import random
import re
import socket
import struct
import threading

DATA, CLOSE, ALLOW, OFFER, ANSWER = range(5)
HEAD = struct.Struct(">BII")
PIECE = 16_000
ALLOW_AGAIN = 100_000
# As long as a mobile network lets packets wait before it drops them
LONGEST_QUEUE_S = 1.0


class Back(asyncio.DatagramProtocol):
    def __init__(self, relay):
        self.relay = relay

    def datagram_received(self, data, address):
        self.relay.later(self.relay.front, data, self.relay.phone)


class Road:
    """What all connections of a phone share: one speed in bits per second for each direction, or None."""

    def __init__(self, speed):
        self.speed, self.free_at = speed, {}

    def wait(self, is_down, size):
        """Seconds until a packet has left, or None when too many wait already."""
        if self.speed is None:
            return 0
        now = asyncio.get_running_loop().time()
        begins = max(now, self.free_at.get(is_down, 0))
        if begins - now > LONGEST_QUEUE_S:
            return None
        self.free_at[is_down] = begins + size * 8 / self.speed
        return self.free_at[is_down] - now


class Relay(asyncio.DatagramProtocol):
    """Passes packets between a phone and home, with a delay in seconds and a share of losses."""

    def __init__(self, home, road, delay, loss):
        self.home, self.road, self.delay, self.loss = home, road, delay, loss
        self.phone = self.front = self.back = None
        self.chance = random.Random(1)
        self.dropped = 0

    async def open(self):
        loop = asyncio.get_running_loop()
        self.front, _ = await loop.create_datagram_endpoint(lambda: self, local_addr=("0.0.0.0", 0))
        self.back, _ = await loop.create_datagram_endpoint(lambda: Back(self), local_addr=("0.0.0.0", 0))
        return self.front.get_extra_info("sockname")[1]

    def datagram_received(self, data, address):
        self.phone = address
        self.later(self.back, data, self.home)

    def later(self, way, data, target):
        wait = self.road.wait(way is self.front, len(data) + 28)
        if wait is None or self.chance.random() < self.loss:
            self.dropped += 1
        elif target is not None:
            asyncio.get_running_loop().call_later(wait + self.delay, way.sendto, data, target)


class Phone:
    """Has a loop in a thread of its own. poor is None, (delay, loss) or (delay, loss, bits per second)."""

    def __init__(self, poor=None):
        self.poor = poor and poor[:2]
        self.road = Road(poor[2] if poor and len(poor) > 2 else None)
        self.links, self.channels, self.relays, self.streams, self.answers = [], [], [], {}, {}
        self.last = 0
        self.room = None
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def do(self, work, seconds=30):
        return asyncio.run_coroutine_threadsafe(work, self.loop).result(seconds)

    def offer(self):
        return self.do(self.make_offer())

    def connect(self, answer, links=4):
        """Opens the first connection with the answer from the introducer and the others through it. Returns the port."""
        return self.do(self.open(answer, links), 60)

    def close(self):
        self.do(self.end())
        self.loop.call_soon_threadsafe(self.loop.stop)

    def is_connected(self):
        return any(channel.readyState == "open" for channel in self.channels)

    async def make_offer(self):
        from aiortc import RTCConfiguration, RTCPeerConnection

        link = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.links.append(link)
        channel = link.createDataChannel(str(len(self.links)))
        self.channels.append(channel)
        channel.bufferedAmountLowThreshold = 32_000
        channel.on("message", self.take)
        channel.on("bufferedamountlow", lambda: self.room.set())
        self.room = self.room or asyncio.Event()
        await link.setLocalDescription(await link.createOffer())
        sdp = link.localDescription.sdp
        # With a relay, home learns no address, so it can only answer through the relay
        return re.sub(r"a=candidate:.*\r\n", "", sdp) if self.poor else sdp

    async def accept(self, number, answer):
        from aiortc import RTCSessionDescription

        if self.poor:
            found = re.search(r"a=candidate:\S+ \d udp \d+ (\d+\.[\d.]+) (\d+) typ host", answer)
            relay = Relay((found[1], int(found[2])), self.road, *self.poor)
            self.relays.append(relay)
            through = f"a=candidate:1 1 udp 2130706431 {found[1]} {await relay.open()} typ host\r\n"
            answer = re.sub(r"a=candidate:.*\r\n", "", answer) + through + "a=end-of-candidates\r\n"
        opened = asyncio.Event()
        self.channels[number].on("open", opened.set)
        await self.links[number].setRemoteDescription(RTCSessionDescription(answer, "answer"))
        if self.channels[number].readyState != "open":
            await asyncio.wait_for(opened.wait(), 20)

    async def open(self, answer, links):
        await self.accept(0, answer)
        for number in range(1, links):
            offer = (await self.make_offer()).encode()
            waiting = self.answers[number] = self.loop.create_future()
            self.channels[0].send(HEAD.pack(OFFER, number, 0) + offer)
            await self.accept(number, (await asyncio.wait_for(waiting, 15)).decode())
        server = await asyncio.start_server(self.begin_stream, "127.0.0.1", 0)
        return server.sockets[0].getsockname()[1]

    async def end(self):
        await asyncio.gather(*(link.close() for link in self.links), return_exceptions=True)

    async def send(self, kind, id, number, data=b""):
        while True:
            channels = [channel for channel in self.channels if channel.readyState == "open"]
            if not channels:
                raise ConnectionError("home has gone")
            channel = min(channels, key=lambda each: each.bufferedAmount)
            if channel.bufferedAmount < 64_000:
                channel.send(HEAD.pack(kind, id, number) + data)
                return
            self.room.clear()
            await self.room.wait()

    def take(self, message):
        kind, id, number = HEAD.unpack_from(message)
        data = message[HEAD.size:]
        if kind == ANSWER:
            self.answers[id].set_result(data)
        elif id in self.streams:
            early, ready, place = self.streams[id]
            early[number] = None if kind == CLOSE else data
            while place[0] in early:
                ready.put_nowait(early.pop(place[0]))
                place[0] += 1

    async def begin_stream(self, reader, writer):
        self.last += 1
        id, ready = self.last, asyncio.Queue()
        self.streams[id] = {}, ready, [0]

        async def up():
            number = 0
            while data := await reader.read(PIECE):
                await self.send(DATA, id, number, data)
                number += 1
            raise ConnectionError("closed here")

        async def down():
            used = 0
            while (data := await ready.get()) is not None:
                writer.write(data)
                await writer.drain()
                used += len(data)
                if used >= ALLOW_AGAIN:
                    await self.send(ALLOW, id, 0, used.to_bytes(4, "big"))
                    used = 0

        ways = [asyncio.create_task(up()), asyncio.create_task(down())]
        await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
        for way in ways:
            way.cancel()
        await asyncio.gather(*ways, return_exceptions=True)
        del self.streams[id]
        writer.close()
        if self.is_connected():
            await self.send(CLOSE, id, 0)


def own_address():
    """The address of this computer in its network. No packet is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        return probe.getsockname()[0]
