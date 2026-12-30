"""
A real browser on this computer loads from the home server over the real network:

    python browser.py <ssh name of the home server> <folder there> <library> [seconds]

The offer and the answer travel through SSH, so nothing at home listens for strangers. Needs the package websockets.
Prints only counts and speeds, and no addresses.
"""
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PAGE = """
const pc = new RTCPeerConnection({ iceServers: [{ urls: "stun:stun.cloudflare.com:3478" }] });
const channel = pc.createDataChannel("video"); channel.binaryType = "arraybuffer";
const open = new Promise((r) => (channel.onopen = r));
let take = () => {}; channel.onmessage = ({ data }) => take(data);
const until = (ms, p) => Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error("took too long")), ms))]);
async function offer() {
  await pc.setLocalDescription();
  await until(8000, new Promise((r) => { const see = () => pc.iceGatheringState === "complete" && r(); pc.onicegatheringstatechange = see; see(); })).catch(() => {});
  return JSON.stringify({ type: "offer", sdp: pc.localDescription.sdp });
}
async function measure(answer, seconds) {
  const out = {}, began = performance.now(), since = (t) => +((performance.now() - t) / 1000).toFixed(2);
  await pc.setRemoteDescription(answer); await until(20000, open); out.connect_s = since(began);
  const stats = [...(await pc.getStats()).values()], transport = stats.find((s) => s.type === "transport");
  const pair = stats.find((s) => s.id === transport.selectedCandidatePairId), kind = (id) => stats.find((s) => s.id === id)?.candidateType;
  out.path = [kind(pair.localCandidateId), kind(pair.remoteCandidateId), Math.round(pair.currentRoundTripTime * 1000) + " ms"];
  out.pieces_s = [];
  for (let id = 1; id < 4; id++) {
    const t = performance.now(); let got = 0;
    await until(30000, new Promise((r) => { take = (d) => { got += d.byteLength - 4; if (got >= 1e6) r(); }; channel.send(JSON.stringify({ id, size: 1e6 })); }));
    out.pieces_s.push(since(t));
  }
  const by = Array(seconds).fill(0), t = performance.now();
  take = (d) => { const s = Math.floor((performance.now() - t) / 1000); if (s < seconds) by[s] += d.byteLength; };
  channel.send(JSON.stringify({ id: 9, size: 1e12 })); await new Promise((r) => setTimeout(r, seconds * 1000));
  const stop = performance.now();
  await until(30000, new Promise((r) => { take = (d) => typeof d === "string" && r(); channel.send("stop"); }));
  out.stop_s = since(stop); out.megabits = +(by.reduce((a, b) => a + b) * 8 / 1e6 / seconds).toFixed(1); out.by_second = by.map((b) => +(b * 8 / 1e6).toFixed(1));
  return JSON.stringify(out);
}
"""


def main(host, folder, library, seconds="8"):
    with tempfile.TemporaryDirectory(prefix="og-browser-", ignore_cleanup_errors=True) as profile:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        page = Path(profile, "page.html")
        page.write_text(f"<!DOCTYPE html><script>{PAGE}</script>", encoding="utf-8")
        edge = subprocess.Popen([EDGE, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "--no-first-run", page.as_uri()],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        home = subprocess.Popen(["ssh", "-o", "BatchMode=yes", host, f"cd {folder} && exec v/bin/python home.py {library} --stun"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            for _ in range(60):
                try:
                    pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                    target = next(p for p in pages if p["type"] == "page" and p["url"].endswith("page.html"))
                    break
                except (OSError, StopIteration):
                    time.sleep(0.25)
            with connect(target["webSocketDebuggerUrl"], max_size=None) as line:
                def run(text):
                    line.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": text, "awaitPromise": True, "returnByValue": True}}))
                    while (reply := json.loads(line.recv(90))).get("id") != 1:
                        pass
                    result = reply["result"]
                    if "exceptionDetails" in result:
                        raise RuntimeError(result["exceptionDetails"]["exception"].get("description", "")[:200])
                    return result["result"]["value"]

                home.stdin.write(f"[{run('offer()')}]\n")
                home.stdin.flush()
                answer = json.dumps(json.loads(home.stdout.readline())[0])
                print(json.dumps({"library": library, **json.loads(run(f"measure({answer}, {int(seconds)})"))}), flush=True)
        except Exception as problem:
            print(json.dumps({"library": library, "error": f"{type(problem).__name__}: {problem}"}), flush=True)
        finally:
            home.kill()
            # Ending only the process that was started would leave the browser itself running
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(edge.pid)], capture_output=True)
            edge.wait(10)


main(*sys.argv[1:])
