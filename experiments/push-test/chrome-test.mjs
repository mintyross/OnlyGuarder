// Serves the Chrome alert test to this computer and, through the USB cable, to the phone.
//   node chrome-test.mjs
// The phone's alert address goes to data/subscription.json, where send.mjs reads it.
import { execFile, execFileSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";

const here = import.meta.dirname, data = path.join(here, "data"), port = 8788, site = `localhost:${port}`;
const types = { "index.html": "text/html", "page.js": "text/javascript", "store.js": "text/javascript", "sw.js": "text/javascript" };
const key = execFileSync(process.execPath, [path.join(here, "send.mjs"), "key"], { encoding: "utf8" }).trim();
const clock = () => new Date().toLocaleTimeString("en-GB");

function saveSubscription(value) {
  if (typeof value.endpoint !== "string" || !value.keys?.p256dh || !value.keys?.auth) throw new Error("incomplete address");
  const file = path.join(data, "subscription.json"), kept = path.join(data, "subscription-app.json");
  // The address of the separate test app stays available under another name
  if (fs.existsSync(file) && !fs.existsSync(kept)) fs.copyFileSync(file, kept);
  fs.writeFileSync(file, JSON.stringify(value));
  console.log(`${clock()}  The device is ready for alerts (${new URL(value.endpoint).host})`);
}

function saveResults(value) {
  fs.writeFileSync(path.join(data, "chrome-results.json"), JSON.stringify(value, null, 2));
  console.log(`${clock()}  ${value.alerts.length} received alerts on the device, clock ${value.clockAheadMs} ms ahead`);
  for (const a of value.alerts) console.log(`          #${a.id}  ${a.delayMs} ms  page ${a.pageVisible ? "open" : "not visible"}`);
}

const saves = { "/subscription": saveSubscription, "/results": saveResults };

http.createServer(async (request, response) => {
  const answer = (status, body = "", type = "text/plain") =>
    response.writeHead(status, { "Content-Type": `${type}; charset=utf-8`, "Cache-Control": "no-store" }).end(body);
  // Other websites open on this computer must not reach the test
  if (request.headers.host !== site) return answer(403);
  if (request.method === "POST") {
    if (request.headers.origin !== `http://${site}` || !saves[request.url]) return answer(403);
    try {
      let text = "";
      for await (const part of request) if ((text += part).length > 1e6) return answer(413);
      saves[request.url](JSON.parse(text));
      return answer(204);
    } catch (error) { return answer(400, error.message); }
  }
  if (request.url === "/time") return answer(200, String(Date.now()));
  if (request.url === "/key") return answer(200, key);
  const name = request.url === "/" ? "index.html" : request.url.slice(1);
  if (!Object.hasOwn(types, name)) return answer(404);
  answer(200, fs.readFileSync(path.join(here, "chrome", name)), types[name]);
}).listen(port, "127.0.0.1", () => {
  console.log(`Serving http://${site}. Press Ctrl+C to stop.`);
  console.log("Waiting for the phone on the cable...");
  watchPhone();
});

const sdk = process.env.ANDROID_HOME || path.join(process.env.LOCALAPPDATA || "", "Android/Sdk");
const adb = path.join(sdk, "platform-tools", process.platform === "win32" ? "adb.exe" : "adb");
const run = (...args) => new Promise((done) => execFile(adb, args, { timeout: 10000 }, (error, out, err) => done({ error, text: `${out}${err}` })));

// The tunnel ends with the cable, so it is opened again after each connection
async function watchPhone(last = "") {
  const { error, text } = await run("reverse", `tcp:${port}`, `tcp:${port}`);
  const state = !error ? "connected" : error.code === "ENOENT" ? "adb was not found" : /unauthorized/.test(text) ? "allow USB debugging on the phone"
    : /more than one/.test(text) ? "more than one phone is connected" : "not connected";
  if (state !== last) {
    console.log(`${clock()}  Phone: ${state}`);
    if (state === "connected") {
      const opened = await run("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", `http://${site}/`, "com.android.chrome");
      if (opened.error || /Error/.test(opened.text)) console.log(`          Open http://${site} in Chrome on the phone`);
    }
  }
  setTimeout(watchPhone, 3000, state);
}
