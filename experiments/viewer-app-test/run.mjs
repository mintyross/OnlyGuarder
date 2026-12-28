// Uses the viewer inside the test app like a person would, and prints what works.
//   node run.mjs [serial of the phone]      needs server.py running and the app built with build.sh assembleDebug
import { execFileSync } from "node:child_process";
import path from "node:path";

const here = import.meta.dirname, app = "dev.onlyguarder.viewertest", site = "https://viewer.onlyguarder.invalid", DEBUG = 9334;
const adbFile = path.join(process.env.ANDROID_HOME || path.join(process.env.LOCALAPPDATA || "", "Android/Sdk"), "platform-tools", "adb");
const adb = (...args) => execFileSync(adbFile, [...(process.argv[2] ? ["-s", process.argv[2]] : []), ...args], { encoding: "utf8", maxBuffer: 1e8 });
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const report = (name, ok, detail = "") => { console.log(`${ok ? "ok    " : "FAILED"}  ${name}${detail ? `: ${detail}` : ""}`); if (!ok) process.exitCode = 1; };
const log = () => adb("logcat", "-d", "-s", "ViewerTest").split(/\r?\n/).filter((line) => line.includes("ViewerTest"));

adb("reverse", "tcp:8797", "tcp:8797");
adb("install", "-r", path.join(here, "app/build/outputs/apk/debug/app-debug.apk"));
adb("logcat", "-c");
adb("shell", "am", "force-stop", app);
adb("shell", "am", "start", "-W", "-n", `${app}/.MainActivity`);
let id = "";
for (let i = 0; i < 40 && !id; i++) { await wait(500); id = adb("shell", `pidof ${app} || true`).trim(); }
adb("forward", `tcp:${DEBUG}`, `localabstract:webview_devtools_remote_${id}`);

let page;
for (let i = 0; i < 40 && !page; i++) {
  page = (await fetch(`http://127.0.0.1:${DEBUG}/json`).then((r) => r.json()).catch(() => [])).find((p) => p.url.startsWith(site));
  if (!page) await wait(500);
}
if (!page) throw new Error("the app shows no viewer");
const socket = new WebSocket(page.webSocketDebuggerUrl), answers = new Map();
let last = 0;
await new Promise((done, fail) => { socket.onopen = done; socket.onerror = () => fail(new Error("no connection to the page")); });
socket.onmessage = (event) => { const message = JSON.parse(event.data); answers.get(message.id)?.(message); };
async function inPage(code, ...args) {
  const id = ++last, answer = new Promise((done) => answers.set(id, done));
  socket.send(JSON.stringify({ id, method: "Runtime.evaluate",
    params: { expression: `(${code})(...${JSON.stringify(args)})`, awaitPromise: true, returnByValue: true, userGesture: true } }));
  const { result, error } = await answer;
  if (error || result.exceptionDetails) throw new Error(error?.message ?? result.exceptionDetails.exception?.description ?? "error in the page");
  return result.result.value;
}
async function until(code, ...args) {
  for (let i = 0; i < 40; i++) { const value = await inPage(code, ...args); if (value) return value; await wait(250); }
  return null;
}

report("login page", await until(() => !!document.querySelector("input[name=password]")));
await inPage(() => { document.querySelector("input[name=password]").value = "wrong"; document.querySelector("form").requestSubmit(); });
report("wrong password is refused", await until(() => document.querySelector("form .alert")?.textContent), await inPage(() => document.querySelector("form .alert")?.textContent));
await inPage(() => { document.querySelector("input[name=password]").value = "only-for-this-test-server"; document.querySelector("form").requestSubmit(); });
report("login", await until(() => document.body.classList.contains("signed-in")));
// The viewer reminds admins of the second factor in a dialog over the page
await until(() => { const dialog = document.querySelector(".settings-backdrop"); [...(dialog?.querySelectorAll("button") ?? [])].find((b) => /later|not now|close/i.test(b.textContent))?.click(); return dialog && !document.querySelector(".settings-backdrop"); });
report("page cannot read the login", await inPage(() => document.cookie === ""));

const recordings = await inPage(() => api("GET", "/guards/guard-1/segments"));
const oldest = recordings.reduce((a, b) => (a.started_at < b.started_at ? a : b));
await inPage((time) => { location.hash = `#/camera/guard-1?t=${Math.floor(time)}`; }, oldest.started_at + 5);
// The camera page has two players and shows one of them
await inPage(() => { window.shown = () => [...document.querySelectorAll("video")].find((v) => v.currentSrc && !v.hidden); });
report("recording opens", await until(() => shown()?.readyState >= 2), await inPage(() => shown() && `${shown().videoWidth}x${shown().videoHeight}, ${shown().duration.toFixed(1)} s`));
report("captions", await until(() => [...(shown()?.textTracks ?? [])].some((t) => t.cues?.length)), await inPage(() => shown().textTracks[0]?.cues?.[0]?.text));

const jumps = await inPage(async (targets) => {
  const video = shown(), results = [];
  const once = (name, ms) => new Promise((done) => { const end = () => done(performance.now()); video.addEventListener(name, end, { once: true }); setTimeout(() => done(null), ms); });
  const picture = () => { const c = document.createElement("canvas"); c.width = 32; c.height = 18; const g = c.getContext("2d"); g.drawImage(video, 0, 0, 32, 18);
    return [...g.getImageData(0, 0, 32, 18).data].join(); };
  video.muted = true; video.pause();
  for (const target of targets) {
    const before = picture(), start = performance.now(), seeked = once("seeked", 15000);
    video.currentTime = target;
    const end = await seeked, at = video.currentTime;
    await video.play(); await new Promise((r) => setTimeout(r, 1000)); video.pause();
    results.push({ target, ms: end && Math.round(end - start), at, played: video.currentTime - at, changed: picture() !== before, error: video.error?.message });
  }
  return results;
}, [50, 5, 30, 57, 12, 40]);
for (const j of jumps) report(`jump to ${j.target} s`, j.ms !== null && Math.abs(j.at - j.target) < 0.5 && j.played > 0.4 && j.changed && !j.error,
  `${j.ms} ms, then played ${j.played.toFixed(1)} s${j.error ? `, ${j.error}` : ""}`);

// Only a real tap may open the full screen
await inPage(() => { [...document.querySelectorAll("button")].find((b) => b.textContent === "Full screen").scrollIntoView({ block: "center" }); });
const spot = await inPage(() => { const r = [...document.querySelectorAll("button")].find((b) => b.textContent === "Full screen").getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
socket.send(JSON.stringify({ id: ++last, method: "Input.synthesizeTapGesture", params: { x: spot[0], y: spot[1] } }));
await wait(1500);
report("full screen", log().some((line) => line.includes("full screen on")) && await inPage(() => !!document.fullscreenElement));
await inPage(() => document.exitFullscreen()); await wait(700);
report("leaving full screen", log().some((line) => line.includes("full screen off")));

const small = recordings.reduce((a, b) => (a.id > b.id ? a : b));
await inPage((id) => { location.href = `/guards/guard-1/segments/${id}/video?download=1`; }, small.id);
let saved;
for (let i = 0; i < 40 && !saved; i++) { await wait(500); saved = log().find((line) => /downloaded |download of /.test(line)); }
report("download", saved?.includes(`, ${small.size_bytes} bytes`), saved?.replace(/.*ViewerTest: /, ""));
report("page still there after the download", await inPage(() => document.body.classList.contains("signed-in")));

for (const view of ["dashboard", "cameras", "events", "settings"]) {
  await inPage((name) => { location.hash = `#/${name}`; }, view); await wait(1200);
  report(`page ${view}`, await inPage(() => document.querySelector("main, #view").innerText.trim().length > 20));
}
const problems = log().filter((line) => / W ViewerTest|failed/.test(line));
report("no failed requests", !problems.length, problems.slice(0, 3).join(" | "));
const ranges = log().filter((line) => line.includes("/video range="));
console.log(`\n${ranges.length} requests for video data, for example:`);
for (const line of ranges.slice(0, 8)) console.log("  " + line.replace(/.*ViewerTest: /, ""));
socket.close();
