// Creates the server key, encrypts an alert (RFC 8291) and hands it to the push service.
//   node send.mjs key                 prints the public key for the app build
//   node send.mjs send [delay s] [file]   sends one alert to data/subscription.json, or to another file in data
//   node send.mjs sample              writes the encrypted sample for the unit test
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const here = import.meta.dirname, data = path.join(here, "data");
const b64 = (b) => Buffer.from(b).toString("base64url"), raw = (t) => Buffer.from(t, "base64url");
const hkdf = (salt, key, info, size) => Buffer.from(crypto.hkdfSync("sha256", key, salt, info, size));

function serverKey() {
  const file = path.join(data, "vapid.json");
  if (!fs.existsSync(file)) {
    fs.mkdirSync(data, { recursive: true });
    const { privateKey } = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
    fs.writeFileSync(file, JSON.stringify(privateKey.export({ format: "jwk" })), { mode: 0o600 });
  }
  const jwk = JSON.parse(fs.readFileSync(file, "utf8"));
  return { key: crypto.createPrivateKey({ key: jwk, format: "jwk" }),
    point: b64(Buffer.concat([Buffer.from([4]), raw(jwk.x), raw(jwk.y)])) };
}

export function encrypt(text, keys, salt = crypto.randomBytes(16), sender = crypto.createECDH("prime256v1")) {
  let point;
  try { point = sender.getPublicKey(); } catch { point = sender.generateKeys(); }
  const receiver = raw(keys.p256dh);
  const input = hkdf(raw(keys.auth), sender.computeSecret(receiver),
    Buffer.concat([Buffer.from("WebPush: info\0"), receiver, point]), 32);
  const cipher = crypto.createCipheriv("aes-128-gcm", hkdf(salt, input, "Content-Encoding: aes128gcm\0", 16),
    hkdf(salt, input, "Content-Encoding: nonce\0", 12));
  const size = Buffer.alloc(4); size.writeUInt32BE(4096);
  return Buffer.concat([salt, size, Buffer.from([point.length]), point,
    cipher.update(Buffer.concat([Buffer.from(text), Buffer.from([2])])), cipher.final(), cipher.getAuthTag()]);
}

function authorization(endpoint) {
  const { key, point } = serverKey();
  const claims = { aud: new URL(endpoint).origin, exp: Math.floor(Date.now() / 1000) + 3600, sub: "mailto:push-test@example.com" };
  const unsigned = b64(JSON.stringify({ typ: "JWT", alg: "ES256" })) + "." + b64(JSON.stringify(claims));
  return `vapid t=${unsigned}.${b64(crypto.sign("sha256", Buffer.from(unsigned), { key, dsaEncoding: "ieee-p1363" }))}, k=${point}`;
}

async function send(delay, file = "subscription.json") {
  const target = JSON.parse(fs.readFileSync(path.join(data, path.basename(file)), "utf8"));
  if (new URL(target.endpoint).origin !== "https://fcm.googleapis.com") throw new Error("unexpected push service");
  if (delay) { console.log(`Sending in ${delay} s`); await new Promise((r) => setTimeout(r, delay * 1000)); }
  const sentAt = Date.now(), id = Math.floor(sentAt / 1000) % 1000000;
  const time = new Date(sentAt).toLocaleTimeString("en-GB");
  const body = encrypt(JSON.stringify({ id, sentAt, title: "Movement, Kitchen", text: `${time}. Test alert` }), target.keys);
  const answer = await fetch(target.endpoint, { method: "POST", body, signal: AbortSignal.timeout(15000),
    headers: { Authorization: authorization(target.endpoint), "Content-Encoding": "aes128gcm",
      "Content-Type": "application/octet-stream", TTL: "600", Urgency: "high" } });
  console.log(`#${id} at ${time}: push service answered ${answer.status} ${(await answer.text()).slice(0, 300)}`);
  if (!answer.ok) process.exitCode = 1;
}

const example = { p256dh: "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", auth: "BTBZMqHH6r4Tts7J_aSIgg" };

function sample() {
  const sender = crypto.createECDH("prime256v1");
  sender.setPrivateKey(raw("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"));
  const published = "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN";
  const made = b64(encrypt("When I grow up, I want to be a watermelon", example, raw("DGv6ra1nlYgDCS1FRnbzlw"), sender));
  if (made !== published) throw new Error("the sender does not match the RFC 8291 example");
  const folder = path.join(here, "app/src/test/resources");
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(path.join(folder, "sender-sample.txt"), b64(encrypt("Movement, Kitchen \u2713", example)));
  console.log("Sender matches the RFC 8291 example");
}

const [, , command, value, file] = process.argv;
if (command === "key") console.log(serverKey().point);
else if (command === "send") await send(Number(value) || 0, file);
else if (command === "sample") sample();
else { console.log("Use: node send.mjs key | send [delay in seconds] [file] | sample"); process.exitCode = 1; }
