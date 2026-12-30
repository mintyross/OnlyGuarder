"""
The line service: holds the connections with phones outside and passes their bytes on to the home server, unread. The
HTTPS inside ends in the server, so no password, login or picture is ever readable here. app/remote.py describes the two
sockets, and line-service.sh the protections around this program.

    service.py FOLDER PACKAGES [--local]

FOLDER holds the sockets, and PACKAGES is the folder with aiortc. --local also accepts addresses inside a home network,
which only the tests need. The program ends when the server ends the control connection.

A phone opens several connections, each with one data channel, and uses them side by side. Each message in them begins with
its kind, the number of a stream and the number of the piece in this stream, so the pieces can take any connection and are
put in order at the other end:

    DATA    a piece of the stream. The phone begins a stream with a new number
    CLOSE   from the phone, at once: it wants nothing more. From here, in order: the server has ended the stream
    ALLOW   from the phone: it has used this many bytes, and as many more may come
    OFFER   from the phone: one more connection. The number of the stream is the number of the offer, and the SDP follows
    ANSWER  from here, with the same number and the SDP, or without one when it did not work

The first offer comes from the server, which has checked the signature of the phone. The others come through the first
connection, so they need no check of their own.
"""

import asyncio
import collections
import ipaddress
import json
import logging
import re
import struct
import sys
from pathlib import Path

DATA, CLOSE, ALLOW, OFFER, ANSWER = range(5)
HEAD = struct.Struct(">BII")
PIECE = 16_000
# How much may wait in each connection, so that a jump in a video takes effect soon
WAITING = 64_000
# How much one stream may send before the phone has used it
AHEAD = 1_000_000
# The same in the other direction, where only requests travel
MOST_UPWARDS = 256_000
MOST_EARLY = 64
MOST_STREAMS = 32
MOST_LINKS = 4
MOST_SDP = 8000
OPEN_WAIT_S = 20
LINK_WAIT_S = 8
SEARCH_S = 1

log = logging.getLogger("line")


def is_outside(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def clean(sdp: str, local: bool) -> str:
    """
    Keeps only addresses that can be reached from outside. So a phone cannot make this program send to other devices at
    home, and the introducer, which passes the answer on, does not learn the addresses inside the home.
    """
    if len(sdp) > MOST_SDP or re.findall(r"^m=(\w+)", sdp, re.M) != ["application"]:
        raise ValueError("not an offer for data")
    lines = []
    for line in sdp.splitlines():
        if line.startswith("a=candidate:"):
            parts = line.split(" ")
            if len(parts) < 8 or parts[2].lower() != "udp" or not (local or is_outside(parts[4])):
                continue
            line = " ".join(parts[:8]) + ("" if parts[7] == "host" else " raddr 0.0.0.0 rport 0")
        elif line.startswith("c="):
            line = "c=IN IP4 0.0.0.0"
        lines.append(line)
    return "\r\n".join(lines) + "\r\n"


class Stream:
    def __init__(self) -> None:
        self.early: dict[int, bytes] = {}
        self.next = 0
        self.arrived: asyncio.Queue = asyncio.Queue()
        self.waiting = 0
        self.allowed = AHEAD
        self.more = asyncio.Event()
        self.task: asyncio.Task


class Line:
    """One phone. closed is called once, when its last connection has ended."""

    def __init__(self, ticket: str, entrance: Path, stun, local: bool, closed) -> None:
        self.ticket, self.entrance, self.stun, self.local, self.closed = ticket, entrance, stun, local, closed
        self.links: list = []
        self.channels: list = []
        self.streams: dict[int, Stream] = {}
        # The last streams that have ended
        self.done: collections.deque = collections.deque(maxlen=1000)
        self.room = asyncio.Event()
        self.tasks: set[asyncio.Task] = set()
        self.is_closed = False

    def begin(self, work) -> asyncio.Task:
        """The loop itself holds tasks only weakly."""
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.ended)
        return task

    def ended(self, task: asyncio.Task) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("A part of a line stopped (%s)", type(task.exception()).__name__)

    # The connections

    async def link(self, offer: str) -> str:
        from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

        if self.is_closed or len(self.links) >= MOST_LINKS:
            raise ValueError("too many connections")
        servers = [RTCIceServer(f"stun:{self.stun[0]}:{int(self.stun[1])}")] if self.stun else []
        link = RTCPeerConnection(RTCConfiguration(iceServers=servers))
        self.links.append(link)
        link.on("datachannel", self.add)
        link.on("connectionstatechange", self.look)
        self.begin(self.close_unless_open(link))
        # Without its last addresses, a phone can still reach this side, so the library must not give up at their end
        offer = clean(offer, self.local).replace("a=end-of-candidates\r\n", "")
        await link.setRemoteDescription(RTCSessionDescription(offer, "offer"))
        await link.setLocalDescription(await link.createAnswer())
        return clean(link.localDescription.sdp, self.local)

    def add(self, channel) -> None:
        if len(self.channels) >= MOST_LINKS:
            channel.close()
            return
        self.channels.append(channel)
        channel.bufferedAmountLowThreshold = WAITING // 2
        channel.on("bufferedamountlow", self.room.set)
        channel.on("message", self.take)

    @staticmethod
    async def close_unless_open(link) -> None:
        """The end of the last connection also ends the line, see look."""
        await asyncio.sleep(OPEN_WAIT_S)
        if link.connectionState != "connected":
            await link.close()

    async def look(self) -> None:
        self.room.set()
        if all(link.connectionState in ("closed", "failed") for link in self.links):
            await self.close()

    async def close(self) -> None:
        if self.is_closed:
            return
        self.is_closed = True
        self.room.set()
        for task in self.tasks - {asyncio.current_task()}:
            task.cancel()
        self.closed()
        await asyncio.gather(*(link.close() for link in self.links), return_exceptions=True)

    async def add_link(self, number: int, offer: bytes) -> None:
        try:
            answer = (await asyncio.wait_for(self.link(offer.decode()), LINK_WAIT_S)).encode()
        except (ValueError, OSError, TimeoutError) as error:
            log.warning("One more connection of a phone did not work (%s)", type(error).__name__)
            answer = b""
        await self.send(HEAD.pack(ANSWER, number, 0) + answer)

    # What the phone says

    def take(self, message) -> None:
        if not isinstance(message, bytes) or len(message) < HEAD.size or self.is_closed:
            return
        kind, id, number = HEAD.unpack_from(message)
        data = message[HEAD.size:]
        stream = self.streams.get(id)
        if kind == OFFER:
            self.begin(self.add_link(id, data))
        elif kind == CLOSE:
            # It can overtake the pieces of its stream, which then begin nothing any more
            self.done.append(id)
            if stream is not None:
                stream.task.cancel()
        elif kind == ALLOW:
            if stream is not None and len(data) == 4:
                stream.allowed = min(stream.allowed + int.from_bytes(data, "big"), AHEAD)
                stream.more.set()
        elif kind == DATA:
            if stream is None:
                if id in self.done:
                    return
                if len(self.streams) >= MOST_STREAMS:
                    self.refuse(id)
                    return
                stream = self.streams[id] = Stream()
                stream.task = self.begin(self.carry(id, stream))
            self.sort(id, stream, number, data)

    def refuse(self, id: int) -> None:
        self.done.append(id)
        self.begin(self.send(HEAD.pack(CLOSE, id, 0)))

    def sort(self, id: int, stream: Stream, number: int, data: bytes) -> None:
        if number < stream.next:
            return
        stream.early[number] = data
        stream.waiting += len(data)
        while stream.next in stream.early:
            stream.arrived.put_nowait(stream.early.pop(stream.next))
            stream.next += 1
        if len(stream.early) > MOST_EARLY or stream.waiting > MOST_UPWARDS:
            stream.task.cancel()
            self.refuse(id)

    # What the server says

    async def send(self, message: bytes) -> None:
        """Takes the connection with the least waiting."""
        while True:
            open_ones = [channel for channel in self.channels if channel.readyState == "open"]
            if self.is_closed or not open_ones:
                raise ConnectionError("the phone has gone")
            channel = min(open_ones, key=lambda each: each.bufferedAmount)
            if channel.bufferedAmount < WAITING:
                channel.send(message)
                return
            self.room.clear()
            await self.room.wait()

    async def carry(self, id: int, stream: Stream) -> None:
        writer = upwards = None
        number = 0
        try:
            # A small buffer, so that the server notices soon when the way to the phone is slow
            reader, writer = await asyncio.open_unix_connection(self.entrance, limit=2 * PIECE)
            writer.write(self.ticket.encode() + b"\n")
            if await reader.readexactly(1) != b"+":
                raise ConnectionError("not accepted")
            upwards = self.begin(self.pass_up(stream, writer))
            while data := await reader.read(PIECE):
                # A piece may be larger than the rest that is allowed, so this can go below zero once
                while stream.allowed <= 0:
                    stream.more.clear()
                    await stream.more.wait()
                stream.allowed -= len(data)
                await self.send(HEAD.pack(DATA, id, number) + data)
                number += 1
            await self.send(HEAD.pack(CLOSE, id, number))
        except (OSError, asyncio.IncompleteReadError):
            if not self.is_closed and any(channel.readyState == "open" for channel in self.channels):
                await self.send(HEAD.pack(CLOSE, id, number))
        finally:
            self.streams.pop(id, None)
            self.done.append(id)
            if upwards is not None:
                upwards.cancel()
            if writer is not None:
                # At once, so that the server stops reading a video that nobody watches any more
                writer.transport.abort()

    async def pass_up(self, stream: Stream, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                data = await stream.arrived.get()
                writer.write(data)
                await writer.drain()
                stream.waiting -= len(data)
        except OSError:
            # The other direction notices the same and ends the stream
            pass


async def serve(folder: Path, local: bool) -> None:
    """Follows the server until it ends the control connection."""
    lines: dict[int, Line] = {}
    tasks: set[asyncio.Task] = set()
    reader, writer = await asyncio.open_unix_connection(folder / "control", limit=65536)

    def tell(kind: str, number: int, **more) -> None:
        writer.write(json.dumps({"type": kind, "line": number, **more}).encode() + b"\n")

    def forget(number: int) -> None:
        if lines.pop(number, None) is not None:
            tell("closed", number)

    async def open_line(number: int, line: Line, offer: str) -> None:
        try:
            tell("answer", number, sdp=await asyncio.wait_for(line.link(offer), LINK_WAIT_S))
        except Exception as error:
            # The kind of the error is enough, because its text may hold an address
            log.warning("The connection of a phone did not begin (%s)", type(error).__name__)
            tell("failed", number)
            await line.close()

    def begin(work) -> None:
        task = asyncio.create_task(work)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    try:
        while text := await reader.readline():
            message = json.loads(text)
            number = message["line"]
            if message["type"] == "offer":
                line = lines[number] = Line(
                    message["ticket"], folder / "entrance", message["stun"], local, lambda number=number: forget(number)
                )
                begin(open_line(number, line, message["sdp"]))
            elif message["type"] == "close" and number in lines:
                begin(lines[number].close())
    finally:
        await asyncio.gather(*(line.close() for line in list(lines.values())), return_exceptions=True)
        writer.close()


def main(folder: str, packages: str, *options: str) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    # The other programs around it write addresses into the log
    for name in ("aiortc", "aioice", "asyncio"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    sys.path.insert(0, packages)
    # Loaded before the server is told that this program is there, so that a missing package is noticed at once
    import aiortc  # noqa: F401
    from aioice.ice import Connection

    # It asks through every network card and waits five seconds for those without internet
    Connection.get_component_candidates.__defaults__ = (SEARCH_S,)
    asyncio.run(serve(Path(folder), "--local" in options))


if __name__ == "__main__":
    main(*sys.argv[1:])
