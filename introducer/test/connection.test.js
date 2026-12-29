import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { setTimeout as wait } from "node:timers/promises";
import { connect, knock, newKey, proof, startIntroducer } from "./helpers.js";

const home = newKey();

async function alive(connection) {
  connection.send('{"type":"alive"}');
  const reply = await connection.next();
  assert.equal(reply.type, "alive");
  return reply.usage;
}

test("a sign of life is answered with today's use", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const connection = await connect(introducer, proof(introducer, home.privateKey));
  assert.deepEqual(await connection.next(), { type: "hello", version: 4 });
  const day = new Date().toISOString().slice(0, 10);
  // A connection writes two rows, its own and the next check
  assert.deepEqual(await alive(connection), { day, connections: 1, messages: 1, checks: 0, rows_written: 3 });
  assert.deepEqual(await alive(connection), { day, connections: 1, messages: 2, checks: 0, rows_written: 4 });
});

test("the count starts again on a new day", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey, { entry: "test/yesterday.js" });
  const connection = await connect(introducer, proof(introducer, home.privateKey));
  await connection.next();
  const usage = await alive(connection);
  assert.deepEqual([usage.connections, usage.messages, usage.checks, usage.rows_written], [0, 1, 0, 1]);
});

test("a new connection replaces the old one", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const old = await connect(introducer, proof(introducer, home.privateKey, { time: Date.now() - 1000 }));
  await old.next();
  await alive(old);
  const current = await connect(introducer, proof(introducer, home.privateKey));
  assert.equal(await old.closed, 4000);
  await current.next();
  assert.equal((await alive(current)).connections, 2);
});

test("unknown messages are ignored and nonsense ends the connection", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  let time = Date.now();
  const connection = await connect(introducer, proof(introducer, home.privateKey, { time }));
  await connection.next();
  connection.send('{"type":"from a newer server"}');
  assert.equal((await alive(connection)).messages, 2);

  const nonsense = ["alive", "null", "{}", '{"type":1}', new Uint8Array([1, 2]), JSON.stringify({ type: "alive", x: "x".repeat(70_000) })];
  for (const message of nonsense) {
    time += 1;
    const next = await connect(introducer, proof(introducer, home.privateKey, { time }));
    next.send(message);
    assert.equal(await next.closed, 4002, String(message).slice(0, 30));
  }
});

test("the connection survives while the introducer sleeps", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const used = proof(introducer, home.privateKey);
  const connection = await connect(introducer, used);
  await connection.next();
  await alive(connection);
  await introducer.unsafeEvictDurableObject("introducer", "Introducer", { name: "home", webSockets: "hibernate" });
  assert.equal((await alive(connection)).messages, 2);
  await introducer.unsafeEvictDurableObject("introducer", "Introducer", { name: "home", webSockets: "hibernate" });
  assert.equal((await knock(introducer, used)).status, 401);
});

test("the server can come back after the introducer restarts", async (t) => {
  const folder = await mkdtemp(join(tmpdir(), "introducer-"));
  // The engine must stop before its folder can be removed
  let after;
  t.after(async () => {
    await after?.dispose();
    await rm(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 50 });
  });
  const time = Date.now();
  const before = await startIntroducer(t, home.publicKey, { folder });
  const first = await connect(before, proof(before, home.privateKey, { time }));
  await first.next();
  await alive(first);
  await before.dispose();

  after = await startIntroducer(t, home.publicKey, { folder });
  assert.equal((await knock(after, proof(after, home.privateKey, { time }))).status, 401);
  const second = await connect(after, proof(after, home.privateKey, { time: time + 1 }));
  await second.next();
  const usage = await alive(second);
  assert.deepEqual([usage.connections, usage.messages], [2, 2]);
});

test("a silent connection is closed, and one with signs of life is not", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey, { entry: "test/fast.js" });
  const connection = await connect(introducer, proof(introducer, home.privateKey));
  await connection.next();
  let ended = false;
  connection.closed.then(() => { ended = true; });
  // More than twice the time that counts as silence
  let usage, last;
  for (let turn = 0; turn < 15; turn += 1) {
    last = Date.now();
    usage = await alive(connection);
    await wait(250);
  }
  assert.equal(ended, false);
  assert.ok(usage.checks >= 5, `${usage.checks} checks`);

  assert.equal(await connection.closed, 4001);
  assert.ok(Date.now() - last >= 1750, `${Date.now() - last} ms`);

  // Checks continue without a connection, and home can come back
  await wait(300);
  const back = await connect(introducer, proof(introducer, home.privateKey));
  await back.next();
  assert.ok((await alive(back)).checks > usage.checks + 5);
});
