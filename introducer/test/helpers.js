// Runs the introducer in Cloudflare's own engine on this computer. Nothing here reaches the internet.
import { once } from "node:events";
import { generateKeyPairSync, randomBytes, sign } from "node:crypto";
import { request } from "node:http";
import { fileURLToPath } from "node:url";
import { convertV4MiniflareOptions, Miniflare } from "miniflare";
import { deviceText, signedText, SIGNATURE_HEADER, TIME_HEADER } from "../src/proof.js";

const UPGRADE = {
  Connection: "Upgrade",
  Upgrade: "websocket",
  "Sec-WebSocket-Version": "13",
  "Sec-WebSocket-Key": Buffer.alloc(16).toString("base64"),
};
const ROOT = fileURLToPath(new URL("..", import.meta.url));

export function newKey() {
  const { privateKey } = generateKeyPairSync("ec", { namedCurve: "P-256" });
  const { x, y } = privateKey.export({ format: "jwk" });
  const point = Buffer.concat([Buffer.from([4]), Buffer.from(x, "base64url"), Buffer.from(y, "base64url")]);
  return { privateKey, publicKey: point.toString("base64url") };
}

export async function startIntroducer(t, publicKey, { entry = "src/index.js", folder, port, limits, google, bindings = {}, onError } = {}) {
  const introducer = new Miniflare(convertV4MiniflareOptions({
    name: "introducer",
    modulesRoot: ROOT,
    // The first one is the program itself
    modules: [...new Set([entry, "src/index.js", "src/alarms.js", "src/device.js", "src/proof.js"])].map((path) => ({ type: "ESModule", path: `${ROOT}${path}` })),
    compatibilityDate: "2026-12-17",
    bindings: publicKey === undefined ? {} : { SERVER_PUBLIC_KEY: publicKey, ...bindings },
    durableObjects: { INTRODUCER: { className: "Introducer", useSQLite: true } },
    ratelimits: limits,
    // What the introducer sends to the internet arrives here instead
    outboundService: google,
    resourcePersistencePath: folder,
    port,
    // Otherwise it asks Cloudflare for an example of a visitor's details
    cf: false,
    telemetry: { enabled: false },
    // What the introducer writes with console.error, see test/telltale.js
    handleStructuredLogs: ({ level, message }) => { if (level === "error") onError?.(message); },
  }));
  t.after(() => introducer.dispose().catch(() => {}));
  introducer.host = (await introducer.ready).host;
  return introducer;
}

export function proof(introducer, privateKey, { time = Date.now(), host = introducer.host } = {}) {
  const signature = sign("sha256", Buffer.from(signedText(host, time)), { key: privateKey, dsaEncoding: "ieee-p1363" });
  return { [TIME_HEADER]: String(time), [SIGNATURE_HEADER]: signature.toString("base64url") };
}

// A phone or computer with its own key, as the home server knows it
export function newDevice() {
  return { ...newKey(), id: randomBytes(16).toString("base64url") };
}

export function devicePath(introducer, { id, privateKey }, { time = Date.now(), host = introducer.host, signedId = id } = {}) {
  const text = Buffer.from(deviceText(host, signedId, time));
  const signature = sign("sha256", text, { key: privateKey, dsaEncoding: "ieee-p1363" }).toString("base64url");
  return `/device?${new URLSearchParams({ id, time, signature })}`;
}

// Asks for a connection, or for a page, and returns the refusal
export async function knock(introducer, headers = {}, path = "/server", upgrade = true) {
  const asked = request(`http://${introducer.host}${path}`, {
    headers: { ...(upgrade ? UPGRADE : {}), ...headers },
  });
  asked.end();
  const [response, socket] = await Promise.race([once(asked, "response"), once(asked, "upgrade")]);
  socket?.destroy();
  if (response.statusCode === 101) throw new Error("the introducer let it in");
  const text = Buffer.concat(await response.toArray()).toString();
  return { status: response.statusCode, text, ...(text ? JSON.parse(text) : {}) };
}

// Opens a connection and returns it with its messages, in order, and the promise of its end
export async function connect(introducer, headers, path = "/server") {
  const socket = new WebSocket(`ws://${introducer.host}${path}`, { headers });
  const received = [];
  const waiting = [];
  socket.addEventListener("message", ({ data }) => {
    const message = data === "pong" ? data : JSON.parse(data);
    waiting.length ? waiting.shift()(message) : received.push(message);
  });
  const closed = new Promise((resolve) => socket.addEventListener("close", ({ code }) => resolve(code)));
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve);
    socket.addEventListener("error", () => reject(new Error("the introducer refused the connection")));
  });
  return {
    closed,
    send: (message) => socket.send(message),
    close: () => socket.close(),
    next: () => (received.length ? Promise.resolve(received.shift()) : new Promise((resolve) => waiting.push(resolve))),
  };
}
