// The rules of pairing for a computer. server/app/pairing.py describes them, and the tests of both check
// server/tests/pairing_example.json.

const CONTEXT = "onlyguarder-pairing-v1";
const ECDSA = { name: "ECDSA", namedCurve: "P-256" };
const SIGN = { name: "ECDSA", hash: "SHA-256" };
const NONCE_BYTES = 12;

const bytes = (text) => new TextEncoder().encode(text);

export function toText(data) {
  return btoa(String.fromCharCode(...new Uint8Array(data))).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}

export function fromText(text) {
  if (!/^[A-Za-z0-9_-]*$/.test(text)) throw new Error("not base64url");
  return Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), (char) => char.charCodeAt(0));
}

// The part of the link after #, or null when it is no code
export function readCode(fragment) {
  const parts = /^#?([A-Za-z0-9_-]{22})([A-Za-z0-9_-]{22})$/.exec(fragment);
  return parts && { secret: parts[1], fingerprint: parts[2] };
}

export async function derive(secret, host) {
  const key = await crypto.subtle.importKey("raw", fromText(secret), "HKDF", false, ["deriveBits"]);
  const part = (name, length) =>
    crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt: bytes(CONTEXT), info: bytes(`${name}\n${host}`) }, key, length * 8);
  const [number, toServer, toDevice] = await Promise.all([part("number", 16), part("to server", 32), part("to device", 32)]);
  return { number: toText(number), toServer, toDevice };
}

const signedText = (name, number, deviceKey, body) => bytes(`${CONTEXT}\n${name}\n${number}\n${deviceKey}\n${body}`);

async function seal(rawKey, name, message) {
  const key = await crypto.subtle.importKey("raw", rawKey, "AES-GCM", false, ["encrypt"]);
  const iv = crypto.getRandomValues(new Uint8Array(NONCE_BYTES));
  const sealed = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: bytes(name) }, key, bytes(JSON.stringify(message)));
  return toText(new Uint8Array([...iv, ...new Uint8Array(sealed)]));
}

async function unseal(rawKey, name, sealed) {
  const key = await crypto.subtle.importKey("raw", rawKey, "AES-GCM", false, ["decrypt"]);
  const data = fromText(sealed);
  const algorithm = { name: "AES-GCM", iv: data.subarray(0, NONCE_BYTES), additionalData: bytes(name) };
  return JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt(algorithm, key, data.subarray(NONCE_BYTES))));
}

// The private half can be used by this page, but nobody can read it out
export async function newKey() {
  const { privateKey, publicKey } = await crypto.subtle.generateKey(ECDSA, false, ["sign", "verify"]);
  return { privateKey, publicKey: toText(await crypto.subtle.exportKey("raw", publicKey)) };
}

const sign = async (privateKey, text) => toText(await crypto.subtle.sign(SIGN, privateKey, text));

export async function request(shared, { privateKey, publicKey }, name) {
  const body = JSON.stringify({ key: publicKey, kind: "computer", name });
  return seal(shared.toServer, "request", { body, signature: await sign(privateKey, signedText("request", shared.number, publicKey, body)) });
}

// Reads a message of the home server and fails when it is not from the server with this fingerprint.
// Only the first message, waiting, carries the server's key. For the next one it is given
export async function readAnswer(shared, name, sealed, deviceKey, { fingerprint, serverKey }) {
  const { body, signature } = await unseal(shared.toDevice, name, sealed);
  const answer = JSON.parse(body);
  const signer = serverKey ?? answer.key;
  if (toText((await crypto.subtle.digest("SHA-256", fromText(signer))).slice(0, 16)) !== fingerprint) throw new Error("another server");
  const key = await crypto.subtle.importKey("raw", fromText(signer), ECDSA, false, ["verify"]);
  if (!(await crypto.subtle.verify(SIGN, key, fromText(signature), signedText(name, shared.number, deviceKey, body)))) {
    throw new Error("wrong signature");
  }
  return answer;
}

// The address of a paired device at the introducer, see introducer/src/device.js
export async function devicePath({ privateKey, id }, host, time) {
  const signature = await sign(privateKey, bytes(`onlyguarder-introducer-v1\ndevice\n${host}\n${id}\n${time}`));
  return `/device?${new URLSearchParams({ id, time, signature })}`;
}
