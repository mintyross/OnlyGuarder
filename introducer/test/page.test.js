import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { derive, devicePath, fromText, newKey, readAnswer, readCode, request, toText } from "../page/pairing.js";

// The server and the Viewer app check the same example
const example = JSON.parse(await readFile(new URL("../../server/tests/pairing_example.json", import.meta.url)));
const { secret, fingerprint } = readCode(new URL(example.link).hash);
const shared = await derive(secret, example.introducer);

test("the shared example gives the same results as on the server", async () => {
  assert.equal(secret, example.secret);
  assert.deepEqual([shared.number, toText(shared.toServer), toText(shared.toDevice)], [example.number, example.to_server, example.to_device]);
  const waiting = await readAnswer(shared, "waiting", example.waiting.sealed, example.device_key, { fingerprint });
  assert.equal(waiting.key, example.server_key);
  const result = await readAnswer(shared, "result", example.result.sealed, example.device_key, { fingerprint, serverKey: waiting.key });
  assert.deepEqual(result, JSON.parse(example.result.body));
});

test("a changed answer, a wrong secret and a wrong server are refused", async () => {
  const data = fromText(example.waiting.sealed);
  data[data.length - 1] ^= 1;
  const read = (changes) => {
    const { from = shared, name = "waiting", sealed = example.waiting.sealed, device = example.device_key, expected = { fingerprint } } = changes;
    return readAnswer(from, name, sealed, device, expected);
  };
  await read({});
  const wrong = [
    { sealed: toText(data) }, { sealed: "" }, { sealed: "not base64!" }, { sealed: example.result.sealed }, { name: "result" },
    { from: await derive("A".repeat(22), example.introducer) }, { from: await derive(secret, "other.example.workers.dev") },
    { expected: { fingerprint: "A".repeat(22) } }, { device: example.server_key }, { expected: { fingerprint, serverKey: example.device_key } },
  ];
  for (const [index, changes] of wrong.entries()) await assert.rejects(read(changes), undefined, `number ${index}`);
});

test("the request and the later connection have the right form", async () => {
  const key = await newKey();
  assert.equal(key.privateKey.extractable, false);
  assert.match(key.publicKey, /^[A-Za-z0-9_-]{87}$/);
  assert.match(await request(shared, key, "Test computer"), /^[A-Za-z0-9_-]+$/);
  const id = example.connect.id;
  const path = new URL(await devicePath({ ...key, id }, example.introducer, example.connect.time), "http://x").searchParams;
  assert.deepEqual([path.get("id"), path.get("time"), path.get("signature").length], [id, String(example.connect.time), 86]);
});

test("only a complete code is read", () => {
  for (const text of ["", "#", "#/settings", `#${"A".repeat(43)}`, `#${"A".repeat(45)}`, `#${"A".repeat(43)}=`]) assert.equal(readCode(text), null);
});

test("the headers let the page load only its own files", async () => {
  const headers = await readFile(new URL("../page/_headers", import.meta.url), "utf8");
  for (const rule of ["default-src 'none'", "script-src 'self'", "connect-src 'self'", "frame-ancestors 'none'"]) assert.ok(headers.includes(rule), rule);
  const html = await readFile(new URL("../page/index.html", import.meta.url), "utf8");
  assert.doesNotMatch(html, /<script(?![^>]*src=)|\sstyle=|\son[a-z]+=/);
  // The present device example is also what the introducer checks
  assert.equal(example.link.length, `https://${example.introducer}/#`.length + 44);
});
