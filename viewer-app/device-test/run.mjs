// Uses the Viewer app like a person would, and prints what works. README.md in this folder says how to start it.
//   node run.mjs <serial> <old.apk> <new.apk> [viewer] [trust] [update]
import { execFileSync, spawnSync } from "node:child_process";
import { generateKeyPairSync, sign } from "node:crypto";
import { readFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";

const [serial, oldApk, newApk, ...chosen] = process.argv.slice(2);
if (!newApk) { console.error("node run.mjs <serial> <old.apk> <new.apk> [viewer] [trust] [update]"); process.exit(2); }
const app = "dev.onlyguarder.viewer.test", site = "https://viewer.onlyguarder.home.arpa";
// PORTS=10 moves the ports on the computer, so that two phones can be tested at once
const MOVED = Number(process.env.PORTS || 0), HOME = 8797, BETWEEN = 8795, GITHUB = 8796, DEBUG = 9335 + MOVED, PASSWORD = "only-for-this-test-server";
const adbFile = path.join(process.env.ANDROID_HOME || path.join(process.env.LOCALAPPDATA || "", "Android/Sdk"), "platform-tools", "adb");
const adb = (...args) => execFileSync(adbFile, ["-s", serial, ...args], { encoding: "utf8", maxBuffer: 1e8, stdio: ["ignore", "pipe", "ignore"] }).replaceAll("\r", "");
const shell = (command) => adb("shell", `${command} || true`);
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const report = (name, ok, detail = "") => { console.log(`${ok ? "ok    " : "FAILED"}  ${name}${detail ? `: ${detail}` : ""}`); if (!ok) process.exitCode = 1; };
async function until(check, tries = 40, pause = 250) {
  for (let i = 0; i < tries; i++) { const value = await check(); if (value) return value; await wait(pause); }
  return null;
}

// Stands between the app and the home server. It can behave like a false one, and it notes what the app sends
let mode = "home", seen = [];
const strangeKey = generateKeyPairSync("ec", { namedCurve: "P-256" });
const strangePoint = strangeKey.publicKey.export({ type: "spki", format: "der" }).subarray(-65).toString("base64url");
const between = http.createServer((request, response) => {
  const url = new URL(request.url, "http://x"), proof = url.pathname === "/app/proof";
  const note = { method: request.method, path: request.url, cookie: request.headers.cookie, agent: request.headers["user-agent"], status: 0 };
  seen.push(note);
  const reply = (status, body, type = "application/json") => { note.status = status; response.writeHead(status, { "Content-Type": type }); response.end(body); };
  if (mode === "too old" && proof) return reply(404, "{}");
  if (mode === "stranger") {
    if (!proof) return reply(200, "{}");
    const hash = "0".repeat(64), text = `onlyguarder-viewer-app-v1\n${url.searchParams.get("challenge")}\n${hash}`;
    return reply(200, JSON.stringify({ key: strangePoint, viewer_sha256: hash,
      signature: sign("sha256", Buffer.from(text), { key: strangeKey.privateKey, dsaEncoding: "ieee-p1363" }).toString("base64url") }));
  }
  const onward = http.request({ host: "127.0.0.1", port: HOME, method: request.method, path: request.url, headers: request.headers }, (answer) => {
    note.status = answer.statusCode;
    if (mode === "changed page" && url.pathname === "/") {
      const parts = [];
      answer.on("data", (part) => parts.push(part)).on("end", () => reply(200, Buffer.concat(parts).toString().replace("<head>", "<head><script>1</script>"), "text/html"));
      return;
    }
    response.writeHead(answer.statusCode, answer.headers);
    answer.pipe(response);
  });
  onward.on("error", () => response.destroy());
  response.on("close", () => onward.destroy());
  request.pipe(onward);
});

// Stands in for GitHub
let offered = null;
const github = http.createServer((request, response) => {
  if (request.url === "/releases") {
    const name = "OnlyGuarder-Viewer.apk", tag = "app-v0.0.2";
    response.end(JSON.stringify(offered ? [
      { tag_name: "v9.9.9", draft: false, prerelease: false, assets: [{ name: "OnlyGuarder.apk", browser_download_url: `http://127.0.0.1:${GITHUB}/download/v9.9.9/OnlyGuarder.apk` }] },
      { tag_name: tag, draft: false, prerelease: false, assets: [{ name, browser_download_url: `http://127.0.0.1:${GITHUB}/download/${tag}/${name}` }] },
    ] : []));
  } else response.end(readFileSync(offered));
});
await Promise.all([[between, BETWEEN], [github, GITHUB]].map(([server, port]) => new Promise((done) => server.listen(port + MOVED, "127.0.0.1", done))));

// The phone

const canTouch = !spawnSync(adbFile, ["-s", serial, "shell", "input keyevent 0"], { encoding: "utf8" }).stderr.includes("Exception");
const version = () => /versionName=(\S+)/.exec(shell(`dumpsys package ${app}`))?.[1];
const texts = () => [...shell("uiautomator dump /sdcard/u.xml >/dev/null 2>&1; cat /sdcard/u.xml; rm -f /sdcard/u.xml").matchAll(/<node [^>]*>/g)].map(([node]) => ({
  text: /text="([^"]*)"/.exec(node)[1], type: /class="([^"]*)"/.exec(node)[1], box: /bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"/.exec(node).slice(1).map(Number) }));
const shows = (part, tries = 15) => until(() => texts().find((node) => node.text.includes(part)), tries, 700);
const touch = ({ box: [a, b, c, d] }) => shell(`input tap ${(a + c) >> 1} ${(b + d) >> 1}`);
async function press(words) { const node = await until(() => texts().find((n) => n.text === words), 15, 700); if (!node) throw new Error(`no button "${words}"`); touch(node); }
const screenIsHeld = () => /SCREEN_BRIGHT_WAKE_LOCK +'WindowManager/.test(shell("dumpsys power"));
const start = () => adb("shell", "am", "start", "-W", "-n", `${app}/dev.onlyguarder.viewer.MainActivity`);
const stop = () => adb("shell", "am", "force-stop", app);
// Requests that the app sent before its end arrive during the pause, so they are not counted for the new mode
async function restart(newMode) { stop(); await wait(700); mode = newMode; seen = []; start(); }

let socket, answers = new Map(), last = 0;
async function connect() {
  socket?.close();
  const page = await until(async () => {
    const id = shell(`pidof ${app}`).trim();
    if (!id) return null;
    adb("forward", `tcp:${DEBUG}`, `localabstract:webview_devtools_remote_${id}`);
    return (await fetch(`http://127.0.0.1:${DEBUG}/json`).then((r) => r.json()).catch(() => [])).find((p) => p.url.startsWith(site));
  }, 40, 500);
  if (!page) throw new Error("the app shows no viewer");
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((done, fail) => { socket.onopen = done; socket.onerror = () => fail(new Error("no connection to the page")); });
  socket.onmessage = (event) => { const message = JSON.parse(event.data); answers.get(message.id)?.(message); };
}
async function call(method, params) {
  const id = ++last, answer = new Promise((done) => answers.set(id, done));
  socket.send(JSON.stringify({ id, method, params }));
  return answer;
}
async function inPage(code, ...args) {
  const { result, error } = await call("Runtime.evaluate", { expression: `(${code})(...${JSON.stringify(args)})`, awaitPromise: true, returnByValue: true });
  if (error || result.exceptionDetails) throw new Error(error?.message ?? result.exceptionDetails.exception?.description ?? "error in the page");
  return result.result.value;
}
const inPageUntil = (code, ...args) => until(() => inPage(code, ...args));
async function pressInPage(words) {
  const spot = await inPage((words) => { const b = [...document.querySelectorAll("button, a")].find((b) => b.textContent.trim() === words && b.offsetParent); b.scrollIntoView({ block: "center" });
    const r = b.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }, words);
  await call("Input.synthesizeTapGesture", { x: spot[0], y: spot[1] });
}

function install(apk) {
  for (const port of [BETWEEN, GITHUB]) adb("reverse", `tcp:${port}`, `tcp:${port + MOVED}`);
  shell(`pm uninstall ${app}`);
  adb("install", apk);
}

/** Types the address and logs in. Some phones refuse simulated touches. There, the address is written to the app's storage. */
async function setUp() {
  mode = "home"; seen = [];
  start();
  if (canTouch) {
    await press("Type the address");
    const field = await until(() => texts().find((node) => node.type.endsWith("EditText")), 20, 700);
    touch(field); await wait(500);
    shell(`input text 127.0.0.1:${BETWEEN}`);
    shell("input keyevent 4"); await wait(700);
    await press("Connect");
  } else {
    await shows("Connect to your home"); stop();
    const { key } = await fetch(`http://127.0.0.1:${HOME}/app/proof?challenge=${"A".repeat(43)}`).then((r) => r.json());
    const file = `<map><string name="addresses">http://127.0.0.1:${BETWEEN}</string><string name="key">${key}</string></map>`;
    shell(`run-as ${app} sh -c 'mkdir -p shared_prefs; echo ${Buffer.from(file).toString("base64")} | base64 -d > shared_prefs/home.xml'`);
    start();
  }
  await connect();
  await inPageUntil(() => !!document.querySelector("input[name=password]"));
}
async function logIn() {
  await inPage((password) => { document.querySelector("input[name=password]").value = password; document.querySelector("form").requestSubmit(); }, PASSWORD);
  const done = await inPageUntil(() => document.body?.classList.contains("signed-in"));
  // The viewer reminds admins of the second factor in a dialog over the page
  await inPageUntil(() => { const dialog = document.querySelector(".settings-backdrop"); [...(dialog?.querySelectorAll("button") ?? [])].find((b) => /later|not now|close/i.test(b.textContent))?.click(); return dialog && !document.querySelector(".settings-backdrop"); });
  return done;
}

const parts = {
  async viewer() {
    install(oldApk);
    await setUp();
    report(`first connection, address ${canTouch ? "typed" : "written to the storage"}`, true);
    report("server proves itself before anything else", seen[0].path.startsWith("/app/proof") && !seen[0].cookie);
    report("app names itself", /^OnlyGuarderViewer\/0\.0\.1 \(Android /.test(seen[0].agent), seen[0].agent);
    await inPage(() => { document.querySelector("input[name=password]").value = "wrong"; document.querySelector("form").requestSubmit(); });
    report("wrong password is refused", await inPageUntil(() => document.querySelector("form .alert")?.textContent));
    report("login", await logIn());
    seen = seen.filter((note) => note.status !== 401);
    report("page cannot read the login", await inPage(() => document.cookie === ""));

    const recordings = await inPage(() => api("GET", "/guards/guard-1/segments"));
    const oldest = recordings.reduce((a, b) => (a.started_at < b.started_at ? a : b));
    await inPage((time) => { location.hash = `#/camera/guard-1?t=${Math.floor(time)}`; }, oldest.started_at + 5);
    await inPage(() => { window.shown = () => [...document.querySelectorAll("video")].find((v) => v.currentSrc && !v.hidden); });
    report("recording opens", await inPageUntil(() => shown()?.readyState >= 2), await inPage(() => shown() && `${shown().videoWidth}x${shown().videoHeight}`));
    report("captions", await inPageUntil(() => [...(shown()?.textTracks ?? [])].some((t) => t.cues?.length)));
    const jumps = await inPage(async (targets) => {
      const video = shown(), results = [];
      video.muted = true; video.pause();
      for (const target of targets) {
        const start = performance.now(), seeked = new Promise((done) => { video.addEventListener("seeked", () => done(true), { once: true }); setTimeout(() => done(false), 8000); });
        video.currentTime = target;
        const ok = await seeked, ms = Math.round(performance.now() - start), at = video.currentTime;
        await video.play(); await new Promise((r) => setTimeout(r, 700)); video.pause();
        results.push({ target, ms, ok: ok && Math.abs(at - target) < 0.5 && video.currentTime - at > 0.2 && !video.error });
      }
      return results;
    }, [50, 5, 30]);
    report("jumps", jumps.every((j) => j.ok), jumps.map((j) => `${j.target} s in ${j.ms} ms`).join(", "));
    const first = await inPage(() => { const video = shown(); video.currentTime = video.duration - 1.5; video.play(); return video.currentSrc; });
    report("screen stays on during a video", await until(() => screenIsHeld(), 6));
    report("next recording follows by itself", await inPageUntil((first) => shown() && shown().currentSrc !== first && !shown().paused && shown().currentTime > 0.3, first));

    await inPage(() => shown().pause());
    report("screen may switch off when it is paused", await until(() => !screenIsHeld(), 12, 500));

    await pressInPage("Full screen");
    report("full screen", await inPageUntil(() => !!document.fullscreenElement));
    await inPage(() => document.exitFullscreen());
    report("leaving full screen", await inPageUntil(() => !document.fullscreenElement));

    const small = recordings.reduce((a, b) => (a.id > b.id ? a : b));
    seen = [];
    await inPage((id) => { location.href = `/guards/guard-1/segments/${id}/video?download=1`; }, small.id);
    const file = await until(() => shell(`ls -l /sdcard/Download | grep "guard-1_" | grep " ${small.size_bytes} "`).trim(), 30, 500);
    report("download", file, file?.split(" ").at(-1));
    report("the server prepares it only once", seen.filter((note) => note.path.includes("download=1")).length === 1);
    if (file) shell(`rm -f "/sdcard/Download/${file.split(" ").at(-1)}"`);
    report("page still there after the download", await inPage(() => document.body?.classList.contains("signed-in")));

    for (const view of ["dashboard", "cameras", "events", "settings/cameras", "settings/recording", "settings/accounts", "settings/security", "settings"]) {
      await inPage((name) => { location.hash = `#/${name}`; }, view); await wait(700);
      report(`page ${view}`, await inPage(() => document.querySelector("main, #view").innerText.trim().length > 20));
    }
    if (canTouch) {
      await pressInPage("App settings");
      report("app settings", await shows("Forget this home"));
      shell("input keyevent 4"); await wait(700);
      await inPage(() => { window.answer = null; setTimeout(() => { window.answer = confirm("A question?"); }, 0); });
      report("a question of the page", await shows("A question?") && !texts().some((node) => node.text.includes("invalid")));
      await press("OK");
      report("its answer arrives", await inPageUntil(() => window.answer === true));
    }
    const refused = seen.filter((note) => note.status >= 400);
    report("no failed requests", !refused.length, refused.slice(0, 3).map((note) => `${note.status} ${note.path}`).join(", "));
    report("no script from an answer", await inPage(async () => new Promise((done) => { const s = document.createElement("script"); s.src = "/rooms"; s.onload = () => done(false); s.onerror = () => done(true); document.head.append(s); })));
  },

  async trust() {
    install(oldApk);
    await setUp(); await logIn();
    await restart("home"); await connect();
    report("login survives a restart", await inPageUntil(() => document.body?.classList.contains("signed-in")));
    report("known screens are not loaded again", !seen.some((note) => note.path === "/"));

    await restart("stranger");
    report("another server is refused", await shows("This is not your home"));
    report("it gets no login and no request", seen.length > 0 && seen.every((note) => note.path.startsWith("/app/proof") && !note.cookie), `${seen.length} questions for the proof`);
    await restart("too old");
    report("an old server is explained", await shows("too old for this app"));
    shell(`run-as ${app} rm files/viewer.html`);
    await restart("changed page");
    report("changed screens are refused", await shows("did not arrive as your home server signed them"));
    report("they get no login", seen.every((note) => !note.cookie));
    adb("reverse", "--remove", `tcp:${BETWEEN}`);
    await restart("home");
    report("a silent home is explained", await shows("Your home does not answer"));
    adb("reverse", `tcp:${BETWEEN}`, `tcp:${BETWEEN + MOVED}`);
    if (canTouch) await press("Try again"); else await restart("home");
    await connect();
    report("it connects again, still logged in", await inPageUntil(() => document.body?.classList.contains("signed-in")));
  },

  async update() {
    offered = null;
    install(oldApk);
    adb("logcat", "-c");
    shell(`appops set ${app} REQUEST_INSTALL_PACKAGES allow`);
    await setUp(); await logIn();
    stop();
    const checkAgain = () => shell(`run-as ${app} rm -f shared_prefs/updates.xml`);
    offered = path.resolve(oldApk); checkAgain(); seen = []; start(); await wait(5000);
    report("a file with the same version is deleted", !shell(`run-as ${app} ls files`).includes("update"));
    stop();
    offered = path.resolve(newApk); checkAgain(); start();
    report("a new version is loaded", await until(() => shell(`run-as ${app} ls files`).includes("update.apk"), 20, 500));
    await wait(1000);
    report("not installed while the app is open", version() === "0.0.1");
    if (canTouch) {
      await connect();
      await inPage(() => OnlyGuarderApp.openSettings());
      await press("Look for a new version");
      report("the loaded version is offered", await shows("Version 0.0.2 is ready."));
      const tapped = Date.now();
      await press("Install");
      report("a tap leads straight to Android's question", await shows("Cancel"), `${Date.now() - tapped} ms`);
      await press("Cancel");
      report("the app says that nothing was installed", await shows("The update was not installed.") && version() === "0.0.1");
      await press("Try again"); await shows("Cancel");
      adb("shell", "input", "keyevent", "3"); await wait(2000); start();
      report("whoever leaves Android's question can try again", await shows("Android has not finished the update yet.") && await shows("Try again"));
      shell("input keyevent 4"); adb("logcat", "-c"); // The next check reads only its own answer
    }
    adb("shell", "am start -W -a android.intent.action.MAIN -c android.intent.category.HOME"); await wait(2500);
    report("the installation is planned", shell(`dumpsys jobscheduler ${app}`).includes("UpdateJob"));
    shell(`cmd jobscheduler run -f ${app} 2`);
    // Google Play Protect asks about a file that it does not know, and some phones refuse every quiet installation
    const refused = () => shell("logcat -d -s ViewerUpdate").match(/not installed.*/)?.[0];
    await until(() => {
      const no = canTouch && texts().find((node) => node.text === "Don't install app");
      if (no) touch(no);
      return version() === "0.0.2" || refused();
    }, 60, 1000);
    if (version() === "0.0.2") report("it installs itself without a question", true);
    else {
      console.log(`note    the quiet installation was refused: ${refused()}`);
      start();
      report("the old version still works and offers the update", await shows("Version 0.0.2 is ready.") && version() === "0.0.1");
      if (canTouch) {
        await press("Install");
        report("Android asks for the update", await shows("Update"));
      }
      if (!process.env.PERSON) return;
      console.log("note    waiting for a person to confirm the update on the phone");
      report("the update works after a tap", await until(() => version() === "0.0.2", 240, 1000), `now ${version()}`);
    }
    if (version() !== "0.0.2") return;
    start(); await connect();
    report("login survives the update", await inPageUntil(() => document.body?.classList.contains("signed-in")));
    report("the loaded file is deleted", await until(() => !shell(`run-as ${app} ls files`).includes("update.apk"), 10, 500));
  },
};

try {
  for (const name of chosen.length ? chosen : Object.keys(parts)) {
    const began = Date.now();
    console.log(`\n${name}`);
    await parts[name]();
    console.log(`(${Math.round((Date.now() - began) / 1000)} s)`);
  }
} finally {
  socket?.close();
  shell(`pm uninstall ${app}`);
  for (const port of [BETWEEN, GITHUB]) spawnSync(adbFile, ["-s", serial, "reverse", "--remove", `tcp:${port}`]);
  spawnSync(adbFile, ["-s", serial, "forward", "--remove", `tcp:${DEBUG}`]);
  between.close(); github.close(); between.closeAllConnections(); github.closeAllConnections();
}
