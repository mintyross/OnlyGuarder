"""
The viewer's side, with Chrome's own engine: python view.py <library of home.py> [seconds] [connections]

Loads three pieces of 1 MB one after another, as a video player does, then as much as it can for some seconds.
Prints one line of JSON. With several connections, each one carries its share.
"""
import asyncio
import json
import sys
import time

import webrtc

from home import DATA


async def main(library, seconds, connections):
    home = await asyncio.create_subprocess_exec(
        sys.executable, "home.py", library, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=1 << 20)
    inbox, began = asyncio.Queue(), time.monotonic()
    links, channels, are_open = [], [], []
    for _ in range(connections):
        links.append(webrtc.RTCPeerConnection())
        channels.append(links[-1].create_data_channel("video"))
        are_open.append(asyncio.Event())
        channels[-1].on("open", lambda event, is_open=are_open[-1]: is_open.set())
        channels[-1].on("message", lambda event: inbox.put_nowait((time.monotonic(), event.data)))
    out = {"library": library, "connections": connections}
    try:
        for pc in links:
            await pc.set_local_description(await pc.create_offer())
        while any(pc.ice_gathering_state != webrtc.RTCIceGatheringState.complete for pc in links):
            await asyncio.sleep(0.01)
        home.stdin.write(json.dumps([{"type": "offer", "sdp": pc.local_description.sdp} for pc in links]).encode() + b"\n")
        answers = json.loads(await asyncio.wait_for(home.stdout.readline(), 15))
        answered = time.monotonic()
        for pc, answer in zip(links, answers):
            await pc.set_remote_description(webrtc.RTCSessionDescriptionInit(type="answer", sdp=answer["sdp"]))
        for is_open in are_open:
            await asyncio.wait_for(is_open.wait(), 15)
        out["connect_s"] = round(time.monotonic() - answered, 2)

        async def usage():
            channels[0].send("usage")
            while True:
                _, data = await asyncio.wait_for(inbox.get(), 15)
                if isinstance(data, str) and "cpu" in data:
                    return json.loads(data)

        out["pieces_s"], out["first_byte_s"] = [], []
        for number in range(1, 4):
            share = len(DATA) // connections
            asked, got, first = time.monotonic(), [bytearray() for _ in links], None
            for which, channel in enumerate(channels):
                channel.send(json.dumps({"id": number * 100 + which, "size": share}))
            while sum(map(len, got)) < share * connections:
                at, data = await asyncio.wait_for(inbox.get(), 30)
                first = first or at
                got[int.from_bytes(data[:4], "big") - number * 100] += data[4:]
            assert all(part == DATA[:share] for part in got), "the data is damaged"
            out["first_byte_s"].append(round(first - asked, 2))
            out["pieces_s"].append(round(at - asked, 2))

        before = await usage()
        started, total, by_second = time.monotonic(), 0, [0] * seconds
        for channel in channels:
            channel.send(json.dumps({"id": 9, "size": 10 ** 12}))
        while (left := started + seconds - time.monotonic()) > 0:
            try:
                at, data = await asyncio.wait_for(inbox.get(), left)
            except TimeoutError:
                break
            total += len(data) - 4
            by_second[min(int(at - started), seconds - 1)] += len(data)
        stop = time.monotonic()
        for channel in channels:
            channel.send("stop")
        for _ in channels:
            while not (isinstance(data := (await asyncio.wait_for(inbox.get(), 30))[1], str) and "stopped" in data):
                pass
        out["stop_s"] = round(time.monotonic() - stop, 2)
        after = await usage()
        out["megabits"] = round(total * 8 / 1e6 / seconds, 1)
        out["by_second"] = [round(b * 8 / 1e6, 1) for b in by_second]
        out["cpu_percent"] = round(100 * (after["cpu"] - before["cpu"]) / (after["at"] - before["at"]))
        out["megabytes"] = after["megabytes"]
    except Exception as problem:
        out["error"] = f"{type(problem).__name__}: {problem}"
    print(json.dumps(out), flush=True)
    for pc in links:
        pc.close()
    home.kill()
    await home.wait()


if __name__ == "__main__":
    library, seconds, connections = [*sys.argv[1:], "8", "1"][:3] if len(sys.argv) == 2 else [*sys.argv[1:], "1"][:3]
    asyncio.run(main(library, int(seconds), int(connections)))
