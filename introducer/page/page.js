// The page for computers. It pairs this browser with the home and then shows whether the home is there.
// It is public, but without a code or a key it shows nothing.

import { derive, devicePath, newKey, readAnswer, readCode, request } from "./pairing.js";

const PAUSES_S = [2, 5, 15, 60, 300];
const PING_EVERY_MS = 60_000;
const PONG_WAIT_MS = 15_000;
const CLOSED_REPLACED = 4000;
const CLOSED_REMOVED = 4004;

const $ = (id) => document.getElementById(id);

function show(title, text = "", { dot = null, again = null } = {}) {
  $("title").textContent = title;
  $("text").textContent = text;
  $("dot").hidden = dot === null;
  $("dot").className = dot ?? "";
  $("again").hidden = !again;
  $("again").onclick = again;
}

// The browser's own database keeps the key, because it can store one that cannot be read out

function database() {
  return new Promise((resolve, reject) => {
    const opening = indexedDB.open("home", 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore("pairing");
    opening.onsuccess = () => resolve(opening.result);
    opening.onerror = () => reject(opening.error);
  });
}

async function stored(mode, use) {
  const db = await database();
  try {
    return await new Promise((resolve, reject) => {
      const change = db.transaction("pairing", mode);
      const asked = use(change.objectStore("pairing"));
      change.oncomplete = () => resolve(asked.result);
      change.onerror = change.onabort = () => reject(change.error);
    });
  } finally {
    db.close();
  }
}

const load = () => stored("readonly", (store) => store.get("this"));
const save = (pairing) => stored("readwrite", (store) => store.put(pairing, "this"));

// One connection. next gives the messages in their order, and null when the connection has ended

function connect(path) {
  const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${path}`);
  const messages = [];
  let waiting = null;
  let code = null;
  const wake = () => { waiting?.(); waiting = null; };
  socket.onmessage = ({ data }) => { messages.push(data === "pong" ? { type: "pong" } : JSON.parse(data)); wake(); };
  socket.onclose = (event) => { code = event.code; wake(); };
  return {
    send: (message) => socket.send(typeof message === "string" ? message : JSON.stringify(message)),
    close: () => socket.close(),
    closedWith: () => code,
    async next() {
      while (!messages.length && code === null) await new Promise((resolve) => { waiting = resolve; });
      return messages.shift() ?? null;
    },
  };
}

function browserName() {
  const brands = navigator.userAgentData?.brands.map(({ brand }) => brand) ?? [];
  const browser = brands.includes("Microsoft Edge") || /Edg\//.test(navigator.userAgent) ? "Edge" : /Chrome\//.test(navigator.userAgent) ? "Chrome" : "browser";
  const system = navigator.userAgentData?.platform || (/Windows|Mac OS|Linux/.exec(navigator.userAgent)?.[0] ?? "");
  return `${system.replace("Mac OS", "macOS")} computer, ${browser}`.trim();
}

const isPhone = () => navigator.userAgentData?.mobile || /Android|iPhone|iPad|Mobile/.test(navigator.userAgent);

// Pairing

const PAIRING_ENDED = "Make a new code in the viewer, under My security.";

async function pair({ secret, fingerprint }) {
  show("Connecting…");
  const [shared, key] = await Promise.all([derive(secret, location.host), newKey()]);
  const line = connect(`/device?pairing=${shared.number}`);
  let serverKey = null;
  // The introducer says nothing when it lets this computer in, so the request goes out at once
  const sealed = await request(shared, key, browserName());
  let asked = false;
  const ask = setInterval(() => {
    try { line.send({ type: "pairing", data: sealed }); clearInterval(ask); asked = true; } catch { /* not open yet */ }
  }, 50);
  try {
    for (;;) {
      const message = await line.next();
      if (message === null) break;
      if (message.type === "refused") {
        if (message.error === "code used") {
          show("Code already used", `Another device has used this code. If that was not you, press Refuse in the viewer. ${PAIRING_ENDED}`);
        } else {
          show("This code does not work", `It is too old or was replaced. ${PAIRING_ENDED}`);
        }
        return;
      }
      if (message.type !== "pairing") continue;
      if (!serverKey) {
        ({ key: serverKey } = await readAnswer(shared, "waiting", message.data, key.publicKey, { fingerprint }));
        show("Waiting for your home", "Press Add this device in the viewer.");
        continue;
      }
      const result = await readAnswer(shared, "result", message.data, key.publicKey, { fingerprint, serverKey });
      if (result.refused) {
        show("This computer was not added", "Somebody pressed Refuse in the viewer.");
        return;
      }
      await save({ id: result.id, privateKey: key.privateKey });
      // Otherwise the browser may delete the key when the disk is almost full
      await navigator.storage?.persist?.().catch(() => false);
      await stayConnected();
      return;
    }
  } catch {
    show("Pairing did not work", `The answer did not come from your home. ${PAIRING_ENDED}`);
    return;
  } finally {
    clearInterval(ask);
    line.close();
  }
  show(asked ? "Pairing has ended" : "No connection", asked ? PAIRING_ENDED : "Check the internet connection of this computer, and open the link again.");
}

// Afterwards

let clockDifference = 0;
let newerThan = 0;

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const clock = (time) => new Date(time).toLocaleString([], { dateStyle: Date.now() - time > 20 * 3600_000 ? "medium" : undefined, timeStyle: "short" });

// Returns "ended" when another try makes no sense, "again" for a try at once, and otherwise "later"
async function talk(pairing, connected) {
  // Every signature must have a later time than the last one
  const time = Math.max(Date.now() + clockDifference, newerThan + 1);
  const line = connect(await devicePath(pairing, location.host, time));
  let pongUntil = Infinity;
  const pinging = setInterval(() => {
    if (Date.now() > pongUntil) line.close();
    else if (pongUntil === Infinity) {
      try { line.send("ping"); pongUntil = Date.now() + PONG_WAIT_MS; } catch { /* not open yet */ }
    }
  }, PING_EVERY_MS / 4);
  try {
    for (let message; (message = await line.next()) !== null;) {
      if (message.type === "pong") pongUntil = Infinity;
      if (message.type === "home") {
        connected();
        if (message.silent) show(message.since ? `Your home has been silent since ${clock(message.since)}` : "Your home is silent", "The power, the internet or the server at home is off.", { dot: "" });
        else show("Paired and connected to your home", "", { dot: "good" });
      }
      if (message.type === "refused") {
        if (message.error === "time" && !clockDifference) { clockDifference = message.now - Date.now(); return "again"; }
        if (message.error === "used" && message.newer_than > newerThan) { newerThan = message.newer_than; return "again"; }
        if (message.error === "unknown") { removed(); return "ended"; }
        return "later";
      }
    }
  } finally {
    clearInterval(pinging);
    line.close();
  }
  if (line.closedWith() === CLOSED_REMOVED) { removed(); return "ended"; }
  if (line.closedWith() === CLOSED_REPLACED) {
    show("Open in another window", "This page is connected in another window of this browser.", { again: () => location.reload() });
    return "ended";
  }
  return "later";
}

// The key is kept, because this answer comes from the introducer and not from the home itself
function removed() {
  show("This device was removed", "To use it again, pair it again at home.", { again: () => location.reload() });
}

async function stayConnected() {
  const pairing = await load();
  if (!pairing) {
    show("This device is not paired");
    return;
  }
  show("Connecting…");
  let failures = 0;
  for (;;) {
    const result = await talk(pairing, () => { failures = 0; });
    if (result === "ended") return;
    if (result === "again") continue;
    show("No connection", "This page tries again by itself.", { dot: "" });
    await wait(PAUSES_S[Math.min(failures++, PAUSES_S.length - 1)] * 1000 * (0.8 + Math.random() * 0.4));
  }
}

async function start() {
  const code = readCode(location.hash);
  // The secret must not stay in the address bar or in the history
  if (location.hash) history.replaceState(null, "", location.pathname);
  if (!code) return stayConnected();
  if (isPhone()) return show("Use the app on this phone", "Install the OnlyGuarder Viewer app and scan the code there.");
  return pair(code);
}

// A link that is opened in this window later has its own code
addEventListener("hashchange", () => { if (location.hash) location.reload(); });
start().catch(() => show("This browser cannot be paired", "Use a current version of Chrome or Edge, and not a private window."));
