// Plays a recording from this PC over WebRTC and prints the timings.
//   node run.mjs pc       both sides on this PC
//   node run.mjs public   the same, through the public addresses only (needs a router that allows it)
//   node run.mjs phone    viewer in Chrome on the phone on the USB cable, video over the internet
// Add 480p or 720p to choose the recording, or speed to compare one and several connections.
// A number after 480p or 720p sets how many connections the player uses (4 if left out),
// and one more number sets the data limit in MB (15 if left out).
import http from "node:http"; import fs from "node:fs"; import os from "node:os"; import path from "node:path";
import { spawn, execFileSync } from "node:child_process";
const mode = process.argv[2], speed = process.argv[3] === "speed", video = `data/${process.argv[3] ?? "480p"}.mp4`, PORT = 8932, DEBUG = 9333, base = `http://localhost:${PORT}`;
if (!["pc", "public", "phone"].includes(mode) || (!speed && !fs.existsSync(path.join(import.meta.dirname, video)))) { console.log("Use: node run.mjs pc | public | phone, then 480p | 720p"); process.exit(2); }
process.chdir(import.meta.dirname);
const types = { ".html": "text/html", ".js": "text/javascript", ".mp4": "video/mp4" };
const files = ["speed-home.html", "speed.html", "home.html", "phone.html", "common.js", "sw.js", "video.mp4"], boxes = new Map(), wait = (ms) => new Promise((r) => setTimeout(r, ms));
const page = speed ? "/speed.html" : `/phone.html?links=${process.argv[4] ?? 4}&mb=${process.argv[5] ?? 15}${mode === "public" ? "&public" : ""}`;
let opened = false, partial, finish; const result = new Promise((r) => (finish = r));
const server = http.createServer(async (q, r) => {
  const name = new URL(q.url, base).pathname.slice(1);
  if (q.headers.host !== `localhost:${PORT}`) return r.writeHead(403).end();
  if (name.startsWith("box/")) {
    if (q.method === "POST") {
      if (q.headers.origin !== base) return r.writeHead(403).end();
      let body = ""; for await (const part of q) body += part;
      if (name === "box/result") finish(JSON.parse(body)); else if (name === "box/progress") partial = JSON.parse(body); else boxes.set(name, body);
      return r.writeHead(204).end();
    }
    for (let i = 0; i < 100 && !boxes.has(name) && !q.destroyed; i++) await wait(100);
    if (!boxes.has(name)) return r.writeHead(204).end();
    const body = boxes.get(name); boxes.delete(name);
    return r.writeHead(200, { "Content-Type": "application/json" }).end(body);
  }
  if (page.startsWith("/" + name)) opened = true;
  if (!files.includes(name)) return r.writeHead(404).end();
  r.writeHead(200, { "Content-Type": types[path.extname(name)], "Cache-Control": "no-store" }); fs.createReadStream(name === "video.mp4" ? video : name).pipe(r);
});
await new Promise((r) => server.listen(PORT, "127.0.0.1", r));
const adb = (...a) => execFileSync(path.join(process.env.LOCALAPPDATA, "Android/Sdk/platform-tools/adb.exe"), a, { timeout: 15000 }).toString();
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "webrtc-test-"));
const edge = spawn("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", ["--headless=new", `--remote-debugging-port=${DEBUG}`,
  `--user-data-dir=${profile}`, "--no-first-run", "--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
  "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", base + (speed ? "/speed-home.html" : "/home.html")], { stdio: "ignore" });
let failed = false;
try {
  if (mode === "phone") {
    adb("reverse", `tcp:${PORT}`, `tcp:${PORT}`);
    adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", `'${base}${page}'`, "com.android.chrome");
  } else {
    for (let i = 0; ; i++) { try { await fetch(`http://127.0.0.1:${DEBUG}/json/new?${base}${page}`, { method: "PUT" }); break; } catch (e) { if (i > 20) throw e; await wait(500); } }
  }
  const out = await Promise.race([result, wait(100000).then(() => ({ error: "no result in 100 s", partial })),
    wait(20000).then(() => (opened ? new Promise(() => {}) : { error: "the viewer never opened the page" }))]);
  console.log(JSON.stringify(out, null, 1)); failed = !out.ok;
} catch (e) { console.log(String(e)); failed = true; }
if (mode === "phone") try { adb("reverse", "--remove", `tcp:${PORT}`); } catch { }
try {
  const { webSocketDebuggerUrl: u } = await (await fetch(`http://127.0.0.1:${DEBUG}/json/version`)).json();
  const ws = new WebSocket(u); await new Promise((r) => (ws.onopen = r)); ws.send('{"id":1,"method":"Browser.close"}'); await wait(1500);
} catch { }
edge.kill(); try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 }); } catch { }
process.exit(failed ? 1 : 0);
