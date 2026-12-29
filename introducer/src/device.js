// The first check of a phone or computer at /device, before the stored part is woken.
//
// A device comes with the number of an open pairing, or with its own id and a signature:
//   /device?pairing=NUMBER
//   /device?id=ID&time=MILLISECONDS&signature=SIGNATURE     over the text from deviceText() in proof.js
// This is in the address, because a browser cannot add headers to a WebSocket. A browser also cannot read
// why a connection was refused, so a refusal is a short connection with one message.

import { MAX_CLOCK_DIFFERENCE_MS } from "./proof.js";

export const CLOSED_REFUSED = 4003;

// 128 bits in base64url, for the number of a pairing and for the id of a device
export const NUMBER = /^[A-Za-z0-9_-]{22}$/;
const SIGNATURE = /^[A-Za-z0-9_-]{86}$/;
const TIME = /^\d{13}$/;

export function readDevice(url) {
  const { pairing, id, time, signature } = Object.fromEntries(url.searchParams);
  if (NUMBER.test(pairing ?? "")) return { pairing };
  if (NUMBER.test(id ?? "") && TIME.test(time ?? "") && SIGNATURE.test(signature ?? "")) {
    return { id, time: Number(time), signature };
  }
  return null;
}

export function refuseDevice(refusal) {
  const [client, server] = Object.values(new WebSocketPair());
  server.accept();
  server.send(JSON.stringify({ type: "refused", ...refusal }));
  server.close(CLOSED_REFUSED, "refused");
  return new Response(null, { status: 101, webSocket: client });
}

// One visitor may have many IPv6 addresses, but they begin alike
function visitor(request) {
  const address = request.headers.get("CF-Connecting-IP") ?? "";
  return address.includes(":") ? address.split("::")[0].split(":").slice(0, 4).join(":") : address;
}

// Each try wakes the stored part and uses its daily allowance, which the offline alarm also needs. So all
// visitors together are limited too. During an attack, devices may have to wait, but the alarm goes on.
// Cloudflare counts only roughly. Without the two limits, devices still work.
async function tooManyTries(request, env) {
  const limits = [[env.TRIES_OF_ONE, visitor(request)], [env.TRIES_OF_ALL, "all"]];
  for (const [limit, key] of limits) {
    if (limit && !(await limit.limit({ key })).success) return true;
  }
  return false;
}

export async function deviceRequest(request, env, introducer) {
  const device = readDevice(new URL(request.url));
  if (!device) return new Response(null, { status: 404 });
  const now = Date.now();
  if (device.id && Math.abs(now - device.time) > MAX_CLOCK_DIFFERENCE_MS) return refuseDevice({ error: "time", now });
  if (await tooManyTries(request, env)) return new Response(null, { status: 429 });
  const answer = await introducer().fetch(request);
  return answer.status === 101 ? answer : refuseDevice(await answer.json());
}
