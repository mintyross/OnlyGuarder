// How the home server and the paired devices prove who they are. The home server signs every connection with
// its private key, and the introducer is deployed together with the matching public key, so there is never a
// moment in which it can be claimed. The public keys of the devices come from the home server.
//
// The signature is ECDSA P-256 with SHA-256 in the short form (64 bytes), over the text from signedText() or
// deviceText().
// The public key is the uncompressed point (65 bytes). Both are written in base64url without padding.

export const TIME_HEADER = "X-OnlyGuarder-Time";
export const SIGNATURE_HEADER = "X-OnlyGuarder-Signature";

// The clock at home may be wrong by this much. A refused server is told the right time and can try again
export const MAX_CLOCK_DIFFERENCE_MS = 5 * 60 * 1000;

const ECDSA = { name: "ECDSA", namedCurve: "P-256" };

// The host is part of the text, so a signature made for one introducer is worthless at another
export function signedText(host, time) {
  return `onlyguarder-introducer-v1\nserver\n${host}\n${time}`;
}

// A device signs its id too, so its signature is worthless for every other device
export function deviceText(host, id, time) {
  return `onlyguarder-introducer-v1\ndevice\n${host}\n${id}\n${time}`;
}

function fromBase64Url(text) {
  return Uint8Array.fromBase64(text, { alphabet: "base64url" });
}

function readKey(publicKey) {
  return crypto.subtle.importKey("raw", fromBase64Url(publicKey), ECDSA, false, ["verify"]);
}

// Text that is not base64url is a wrong signature
async function isSigned(key, signature, text) {
  try {
    return await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, key, fromBase64Url(signature), new TextEncoder().encode(text));
  } catch {
    return false;
  }
}

export async function isDeviceSignature(publicKey, { id, time, signature }, host) {
  const key = await readKey(publicKey).catch(() => null);
  return key !== null && isSigned(key, signature, deviceText(host, id, time));
}

// Returns null when the proof is good, and otherwise the refusal to send
export async function refuseProof(request, publicKey, now) {
  let key;
  try {
    key = await readKey(publicKey);
  } catch {
    // Without a usable key nobody is let in
    return Response.json({ error: "no key" }, { status: 503 });
  }

  const time = request.headers.get(TIME_HEADER) ?? "";
  if (!/^\d{13}$/.test(time) || Math.abs(now - Number(time)) > MAX_CLOCK_DIFFERENCE_MS) {
    return Response.json({ error: "time", now }, { status: 401 });
  }

  const good = await isSigned(key, request.headers.get(SIGNATURE_HEADER) ?? "", signedText(new URL(request.url).host, time));
  return good ? null : Response.json({ error: "signature" }, { status: 401 });
}
