import assert from "node:assert/strict";
import { test } from "node:test";
import { SIGNATURE_HEADER, TIME_HEADER } from "../src/proof.js";
import { connect, knock, newKey, proof, startIntroducer } from "./helpers.js";

const home = newKey();

async function refusal(introducer, headers) {
  const { status, error } = await knock(introducer, headers);
  return [status, error];
}

test("without a proof there is nothing to see", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  for (const path of ["/", "/server/", "/admin", "/server.js"]) {
    const response = await knock(introducer, proof(introducer, home.privateKey), path);
    assert.equal(response.status, 404, path);
    assert.equal(response.text, "");
  }
  assert.equal((await knock(introducer, proof(introducer, home.privateKey), "/server", false)).status, 404);
});

test("a stranger cannot connect in the server's place", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const good = proof(introducer, home.privateKey);
  const stranger = newKey();

  assert.deepEqual(await refusal(introducer), [401, "time"]);
  assert.deepEqual(await refusal(introducer, { [TIME_HEADER]: good[TIME_HEADER] }), [401, "signature"]);
  assert.deepEqual(await refusal(introducer, proof(introducer, stranger.privateKey)), [401, "signature"]);
  // A signature for another moment or another introducer
  const laterTime = { ...good, [TIME_HEADER]: String(Number(good[TIME_HEADER]) + 1) };
  assert.deepEqual(await refusal(introducer, laterTime), [401, "signature"]);
  const elsewhere = proof(introducer, home.privateKey, { host: "other.test" });
  assert.deepEqual(await refusal(introducer, elsewhere), [401, "signature"]);
  for (const wrong of ["", "not base64!", "AAAA", Buffer.alloc(64).toString("base64url"), "A".repeat(5000)]) {
    assert.deepEqual(await refusal(introducer, { ...good, [SIGNATURE_HEADER]: wrong }), [401, "signature"]);
  }

  // None of them was counted as a connection
  const first = await connect(introducer, proof(introducer, home.privateKey));
  await first.next();
  first.send('{"type":"alive"}');
  assert.equal((await first.next()).usage.connections, 1);
});

test("an introducer without a usable key lets nobody in", async (t) => {
  for (const key of [undefined, "", "AAAA", "not base64!"]) {
    const introducer = await startIntroducer(t, key);
    assert.deepEqual(await refusal(introducer, proof(introducer, home.privateKey)), [503, "no key"]);
  }
});

test("a server with a wrong clock is told the right time", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  for (const minutes of [-6, 6]) {
    const response = await knock(introducer, proof(introducer, home.privateKey, { time: Date.now() + minutes * 60_000 }));
    assert.equal(response.status, 401);
    assert.equal(response.error, "time");
    assert.ok(Math.abs(response.now - Date.now()) < 10_000);
  }
  await connect(introducer, proof(introducer, home.privateKey, { time: Date.now() - 4 * 60_000 }));
});

test("a copied proof does not work twice", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const time = Date.now();
  const used = proof(introducer, home.privateKey, { time });
  const connection = await connect(introducer, used);
  await connection.next();

  for (const headers of [used, proof(introducer, home.privateKey, { time: time - 1 })]) {
    const response = await knock(introducer, headers);
    assert.deepEqual([response.status, response.error, response.newer_than], [401, "used", time]);
  }
  // The real connection was not disturbed
  connection.send('{"type":"alive"}');
  assert.equal((await connection.next()).type, "alive");
  await connect(introducer, proof(introducer, home.privateKey, { time: time + 1 }));
});
