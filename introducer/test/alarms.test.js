import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { test } from "node:test";
import { setTimeout as wait } from "node:timers/promises";
import { connect, devicePath, newDevice, newKey, proof, startIntroducer } from "./helpers.js";

// In test/fast.js the three minutes of the alarm take 1.8 seconds, and ten minutes take six
const SILENT_MS = 1800;
const REPEATED_MS = 6000;
// The clocks of the test and of the introducer are rounded
const ROUNDING_MS = 50;
const home = newKey();
const LEAST_S = 180;
const text = (bytes) => randomBytes(bytes).toString("base64url");

function sealed(changes = {}) {
  return {
    address: `https://fcm.googleapis.com/fcm/send/${text(30)}`, authorization: `vapid t=${text(20)}.${text(60)}.${text(64)}, k=${home.publicKey}`,
    ttl: 86400, urgency: "high", body: text(300), ...changes,
  };
}

// Google, which notes what arrives. answers has the next statuses, and after them everything is accepted
function newGoogle() {
  const google = { arrived: [], answers: [] };
  google.fetch = async (request) => {
    const status = google.answers.shift() ?? 201;
    google.arrived.push({ address: request.url, headers: Object.fromEntries(request.headers), body: Buffer.from(await request.arrayBuffer()).toString("base64url"), at: Date.now() });
    return new Response(null, { status });
  };
  return google;
}

async function start(t, options = {}) {
  const google = newGoogle();
  const introducer = await startIntroducer(t, home.publicKey, { entry: "test/fast.js", google: google.fetch, ...options });
  return { google, introducer };
}

let lastTime = 0;
async function server(introducer) {
  const time = lastTime = Math.max(Date.now(), lastTime + 1);
  const connection = await connect(introducer, proof(introducer, home.privateKey, { time }));
  assert.deepEqual(await connection.next(), { type: "hello", version: 4 });
  const others = [];
  const next = async (type) => {
    for (;;) {
      const message = await connection.next();
      if (message.type === type) return message;
      others.push(message);
    }
  };
  const say = (message) => connection.send(JSON.stringify(message));
  return {
    ...connection, say, next, others,
    async alive() { say({ type: "alive" }); return (await next("alive")).usage; },
    async list(...devices) { say({ type: "devices", devices: devices.map(({ id, publicKey: key }) => ({ id, key })) }); return next("devices"); },
    async watch(alarms, { waitS = LEAST_S, pauseS = 0, keptS = 3600 } = {}) {
      for (const [device, message] of alarms) say({ type: "alarm", id: device.id, message, kept_s: keptS });
      say({ type: "alarm_settings", ids: alarms.map(([device]) => device.id), wait_s: waitS, pause_s: pauseS });
      return (await next("alarms")).count;
    },
  };
}

const come = (introducer, device) => connect(introducer, {}, devicePath(introducer, device));

// The time is long, because it ends at once when the check succeeds
async function until(check, ms = 20_000) {
  for (const ends = Date.now() + ms; Date.now() < ends; await wait(20)) if (check()) return true;
  return false;
}

test("the sealed alarm is sent once home is silent, and not before", async (t) => {
  const { google, introducer } = await start(t);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  const alarm = sealed();
  assert.equal(await atHome.watch([[phone, alarm]]), 1);
  for (let turn = 0; turn < 10; turn += 1) { await wait(300); await atHome.alive(); }
  assert.deepEqual(google.arrived, []);
  const last = Date.now();
  await atHome.alive();

  assert.ok(await until(() => google.arrived.length));
  const [{ address, headers, body, at }] = google.arrived;
  assert.ok(at - last >= SILENT_MS - ROUNDING_MS, `${at - last} ms`);
  assert.deepEqual([address, body], [alarm.address, alarm.body]);
  assert.deepEqual([headers.authorization, headers.ttl, headers.urgency, headers["content-encoding"]], [alarm.authorization, "86400", "high", "aes128gcm"]);
});

test("without a confirmation it is repeated, and with one it is not", async (t) => {
  for (const confirms of [false, true]) {
    const { google, introducer } = await start(t);
    const phone = newDevice();
    const atHome = await server(introducer);
    await atHome.list(phone);
    await atHome.watch([[phone, sealed()]]);
    assert.ok(await until(() => google.arrived.length === 1));
    if (confirms) {
      const connection = await come(introducer, phone);
      const news = await connection.next();
      assert.deepEqual([news.type, news.silent, news.alarm], ["home", true, true]);
      connection.send('{"type":"alarm_shown"}');
    }
    assert.equal(await until(() => google.arrived.length === 2, confirms ? REPEATED_MS + 1000 : undefined), !confirms);
    const back = await server(introducer);
    const { since, until: ended, rounds, confirmed } = await back.next("silence");
    assert.deepEqual([rounds, confirmed], [confirms ? 1 : 2, confirms]);
    // Counted from the silence, because the way to Google can take longer for the first alarm than for the second
    if (!confirms) assert.ok(google.arrived[1].at - since >= SILENT_MS + REPEATED_MS - ROUNDING_MS, `${google.arrived[1].at - since} ms`);
    assert.ok(ended - since >= SILENT_MS && ended <= Date.now());
  }
});

test("home hears of a silence until it has noted it", async (t) => {
  const { google, introducer } = await start(t);
  const phone = newDevice();
  const first = await server(introducer);
  await first.list(phone);
  await first.watch([[phone, sealed()]]);
  assert.ok(await until(() => google.arrived.length));
  const { since } = await (await server(introducer)).next("silence");
  const again = await server(introducer);
  assert.equal((await again.next("silence")).since, since);
  again.say({ type: "silence_noted", since });
  await again.alive();
  const last = await server(introducer);
  await last.alive();
  assert.deepEqual(last.others, []);
});

test("a pause holds the alarm back, and its end lets it go", async (t) => {
  const { google, introducer } = await start(t);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  const began = Date.now();
  // Four seconds
  await atHome.watch([[phone, sealed()]], { pauseS: 400 });
  const connection = await come(introducer, phone);
  await connection.next();
  const news = await connection.next();
  assert.deepEqual([news.silent, news.alarm], [true, undefined]);
  assert.ok(await until(() => google.arrived.length));
  assert.ok(google.arrived[0].at - began >= 4000 - ROUNDING_MS);
  assert.equal((await connection.next()).alarm, true);
});

test("a longer waiting time is respected, and a shorter one is not possible", async (t) => {
  for (const [waitS, least] of [[360, 2 * SILENT_MS - ROUNDING_MS], [1, SILENT_MS - ROUNDING_MS]]) {
    const { google, introducer } = await start(t);
    const phone = newDevice();
    const atHome = await server(introducer);
    await atHome.list(phone);
    await atHome.watch([[phone, sealed()]], { waitS });
    const last = Date.now();
    await atHome.alive();
    assert.ok(await until(() => google.arrived.length));
    assert.ok(google.arrived[0].at - last >= least, `${google.arrived[0].at - last} ms`);
  }
});

test("only listed phones with a good and fresh alarm are watched", async (t) => {
  const { google, introducer } = await start(t);
  const [phone, removed, stranger] = [newDevice(), newDevice(), newDevice()];
  const atHome = await server(introducer);
  await atHome.list(phone, removed);
  const wrong = [{ address: "https://example.net/fcm/send/xxxxxxxxxxxxxxxxxxxxxxxx" }, { address: "https://fcm.googleapis.com.example.net/fcm/send/xxxxxxxxxxxxxxxxxxxxxxxx" },
    { address: "http://fcm.googleapis.com/fcm/send/xxxxxxxxxxxxxxxxxxxxxxxx" }, { authorization: "x\r\ny" }, { ttl: 90000 }, { ttl: "1" }, { urgency: "x" }, { body: "" }, { body: 5 }];
  for (const change of wrong) assert.equal(await atHome.watch([[phone, sealed(change)]]), 0, JSON.stringify(change));
  for (const message of [null, undefined, "x", []]) assert.equal(await atHome.watch([[phone, message]]), 0);
  for (const keptS of [0, 90000, "x", null]) assert.equal(await atHome.watch([[phone, sealed()]], { keptS }), 0);
  assert.equal(await atHome.watch([[stranger, sealed()]]), 0);

  assert.equal(await atHome.watch([[phone, sealed()], [removed, sealed()]]), 2);
  await atHome.list(phone);
  assert.equal(await atHome.watch([]), 0);
  const kept = sealed();
  assert.equal(await atHome.watch([[phone, kept]]), 1);
  // Damaged settings change nothing
  atHome.say({ type: "alarm_settings", ids: "x", wait_s: 1, pause_s: 1 });
  assert.equal((await atHome.next("alarms")).count, 1);
  assert.ok(await until(() => google.arrived.length));
  await wait(300);
  assert.deepEqual(google.arrived.map(({ address }) => address), [kept.address]);
});

test("an alarm that is too old is not sent", async (t) => {
  const { google, introducer } = await start(t);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  await atHome.watch([[phone, sealed()]], { keptS: 0.2 });
  await wait(SILENT_MS + 1200);
  assert.deepEqual(google.arrived, []);
  // Home hears of the silence, and that nobody was told
  const { rounds } = await (await server(introducer)).next("silence");
  assert.equal(rounds, 0);
});

test("a problem at Google is tried again, and a dead address is not", async (t) => {
  const { google, introducer } = await start(t);
  const phone = newDevice();
  google.answers = [503, 429];
  const atHome = await server(introducer);
  await atHome.list(phone);
  await atHome.watch([[phone, sealed()]]);
  assert.ok(await until(() => google.arrived.length === 3));
  // Long before the next round
  assert.ok(google.arrived[2].at - google.arrived[0].at < REPEATED_MS - 1000);

  const next = await server(introducer);
  assert.equal((await next.next("silence")).rounds, 1);
  google.arrived.length = 0;
  google.answers = [410];
  assert.equal(await next.watch([[phone, sealed()]]), 1);
  assert.ok(await until(() => google.arrived.length === 1));
  await wait(REPEATED_MS + 1000);
  assert.equal(google.arrived.length, 1);
  assert.equal(await (await server(introducer)).watch([]), 0);
});

test("a test goes the same way at once, and home hears what Google said", async (t) => {
  const { google, introducer } = await start(t);
  const [phone, stranger] = [newDevice(), newDevice()];
  const atHome = await server(introducer);
  await atHome.list(phone);
  google.answers = [201, 410, 500, 403];
  for (const result of ["accepted", "gone", "later", "failed"]) {
    atHome.say({ type: "alarm_test", id: phone.id, message: sealed({ urgency: "normal" }) });
    assert.deepEqual(await atHome.next("alarm_test"), { type: "alarm_test", id: phone.id, result });
  }
  atHome.say({ type: "alarm_test", id: phone.id, message: sealed({ address: "https://example.net/" }) });
  assert.equal((await atHome.next("alarm_test")).result, "failed");
  atHome.say({ type: "alarm_test", id: stranger.id, message: sealed() });
  await atHome.alive();
  assert.equal(google.arrived.length, 4);
});

test("the alarm survives a restart of the introducer and nobody can confirm it too early", async (t) => {
  const { google, introducer } = await start(t);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  await atHome.watch([[phone, sealed()]]);
  const connection = await come(introducer, phone);
  await connection.next();
  connection.send('{"type":"alarm_shown"}');
  await introducer.unsafeEvictDurableObject("introducer", "Introducer", { name: "home", webSockets: "hibernate" });
  assert.ok(await until(() => google.arrived.length === 2));
});

test("a device that gets no alarm cannot confirm it", async (t) => {
  const { google, introducer } = await start(t);
  const [phone, computer] = [newDevice(), newDevice()];
  const atHome = await server(introducer);
  await atHome.list(phone, computer);
  await atHome.watch([[phone, sealed()]]);
  assert.ok(await until(() => google.arrived.length === 1));
  (await come(introducer, computer)).send('{"type":"alarm_shown"}');
  assert.ok(await until(() => google.arrived.length === 2));
});

test("a home that says goodbye causes no alarm", async (t) => {
  const { google, introducer } = await start(t);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  await atHome.watch([[phone, sealed()]]);
  atHome.say({ type: "alarm_off" });
  await atHome.alive();
  const connection = await come(introducer, phone);
  await connection.next();
  assert.deepEqual([(await connection.next()).alarm], [undefined]);
  await wait(500);
  assert.deepEqual(google.arrived, []);
});

test("the rows of the alarm are part of the count", async (t) => {
  const { introducer } = await start(t);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  const before = await atHome.alive();
  await atHome.watch([[phone, sealed()]]);
  const after = await atHome.alive();
  const checks = 2 * (after.checks - before.checks);
  // Three messages, the alarm and its settings
  assert.equal(after.rows_written - before.rows_written - checks, 5);
});
