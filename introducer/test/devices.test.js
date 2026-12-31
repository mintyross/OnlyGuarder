import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { test } from "node:test";
import { setTimeout as wait } from "node:timers/promises";
import { connect, devicePath, knock, newDevice, newKey, proof, startIntroducer } from "./helpers.js";

const home = newKey();
const newNumber = () => randomBytes(16).toString("base64url");
const asListed = ({ id, publicKey: key }) => ({ id, key });

// The home server's side, with what it says as short functions
async function server(introducer, time) {
  const connection = await connect(introducer, proof(introducer, home.privateKey, { time }));
  assert.equal((await connection.next()).type, "hello");
  const say = (message) => connection.send(JSON.stringify(message));
  // Which devices have connected is noted here, so the other messages stay in their order
  const seen = [];
  const next = async () => {
    for (;;) {
      const message = await connection.next();
      if (message.type !== "device_seen") return message;
      seen.push(message);
    }
  };
  return {
    ...connection,
    say,
    seen,
    next,
    async alive() {
      say({ type: "alive" });
      const answer = await next();
      assert.equal(answer.type, "alive");
      return answer.usage;
    },
    async list(...devices) {
      say({ type: "devices", devices: devices.map(asListed) });
      return next();
    },
    // The sign of life after it shows that the number was taken over
    async openPairing(number, seconds = 60) {
      say({ type: "open_pairing", number, seconds });
      await this.alive();
    },
  };
}

const come = (introducer, device, options) => connect(introducer, {}, devicePath(introducer, device, options));
const join = (introducer, number) => connect(introducer, {}, `/device?pairing=${number}`);

async function refusal(connection) {
  const { type, ...rest } = await connection.next();
  assert.equal(type, "refused");
  return rest;
}

// Still answered, so it is still open
async function works(connection) {
  connection.send("ping");
  assert.equal(await connection.next(), "pong");
}

test("only a request of the right form reaches the devices", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const good = new URL(devicePath(introducer, newDevice()), "http://x").searchParams;
  const changed = (name, value) => `/device?${new URLSearchParams({ ...Object.fromEntries(good), [name]: value })}`;
  const wrong = ["/device", "/device/", "/device?pairing=short", `/device?pairing=${newNumber()}x`, changed("id", "x"),
    changed("time", "1"), changed("signature", "AAAA"), changed("signature", "")];
  for (const path of wrong) assert.deepEqual([(await knock(introducer, {}, path)).status, path], [404, path]);
  assert.equal((await knock(introducer, {}, `/device?${good}`, false)).status, 404);
});

test("a listed device gets in and hears about home", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const [phone, computer] = [newDevice(), newDevice()];
  const atHome = await server(introducer);
  assert.deepEqual(await atHome.list(phone, computer), { type: "devices", count: 2, seen: {} });
  const time = Date.now();
  for (const device of [phone, computer]) {
    const connection = await come(introducer, device, { time });
    assert.deepEqual(await connection.next(), { type: "home", silent: false, since: null });
    await works(connection);
  }
  // Home hears of each connection at once, and with every list also of those it has missed
  await atHome.alive();
  assert.deepEqual(atHome.seen, [phone, computer].map(({ id }) => ({ type: "device_seen", id, at: time })));
  assert.deepEqual((await atHome.list(phone)).seen, { [phone.id]: time });
});

test("strangers and copied proofs are refused", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const [phone, other, stranger] = [newDevice(), newDevice(), newDevice()];
  const atHome = await server(introducer);
  await atHome.list(phone, other);
  const before = (await atHome.alive()).rows_written;

  const tries = [
    [stranger], [{ ...phone, privateKey: stranger.privateKey }], [{ ...phone, privateKey: other.privateKey }],
    [phone, { host: "other.test" }], [{ ...phone, privateKey: other.privateKey }, { signedId: other.id }],
    // The home server's own key opens nothing here
    [{ ...phone, privateKey: home.privateKey }],
  ];
  for (const [device, options] of tries) {
    assert.deepEqual(await refusal(await come(introducer, device, options)), { error: "unknown" });
  }
  const late = await refusal(await come(introducer, phone, { time: Date.now() - 6 * 60_000 }));
  assert.equal(late.error, "time");
  assert.ok(Math.abs(late.now - Date.now()) < 10_000);

  // Refusals write nothing. The one row is this sign of life, and it carries their number
  const usage = await atHome.alive();
  assert.equal(usage.rows_written, before + 1);
  assert.equal(usage.connections, 1 + tries.length);

  const time = Date.now();
  const connection = await come(introducer, phone, { time });
  await connection.next();
  for (const again of [time, time - 1]) {
    assert.deepEqual(await refusal(await come(introducer, phone, { time: again })), { error: "used", newer_than: time });
  }
  await works(connection);
});

test("a device cannot speak for home", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey, { entry: "test/fast.js" });
  const [phone, stranger] = [newDevice(), newDevice()];
  const atHome = await server(introducer);
  await atHome.list(phone);
  const connection = await come(introducer, phone);
  assert.equal((await connection.next()).silent, false);

  // Home is silent from here on, although the device claims the opposite
  const number = newNumber();
  for (let turn = 0; turn < 10; turn += 1) {
    connection.send('{"type":"alive"}');
    connection.send(JSON.stringify({ type: "devices", devices: [asListed(phone), asListed(stranger)] }));
    connection.send(JSON.stringify({ type: "open_pairing", number, seconds: 60 }));
    await wait(250);
  }
  const news = await connection.next();
  assert.deepEqual([news.type, news.silent], ["home", true]);
  assert.ok(Date.now() - news.since >= 1800);
  assert.equal(await atHome.closed, 4001);
  assert.deepEqual(await refusal(await come(introducer, stranger)), { error: "unknown" });
  assert.deepEqual(await refusal(await join(introducer, number)), { error: "code unknown" });

  // The device kept its connection through the silence and hears that home is back
  await server(introducer);
  assert.deepEqual(await connection.next(), { type: "home", silent: false, since: null });
});

test("devices stay connected when the home server connects again", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const phone = newDevice();
  const time = Date.now();
  const first = await server(introducer, time);
  await first.list(phone);
  const connection = await come(introducer, phone);
  await connection.next();
  const second = await server(introducer, time + 1);
  assert.equal(await first.closed, 4000);
  await works(connection);
  assert.equal((await second.list(phone)).count, 1);
  await works(connection);
});

test("a device that comes again replaces only itself", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const [phone, computer] = [newDevice(), newDevice()];
  const atHome = await server(introducer);
  await atHome.list(phone, computer);
  const time = Date.now();
  const old = await come(introducer, phone, { time });
  const other = await come(introducer, computer);
  await Promise.all([old.next(), other.next()]);
  await works(old);
  const current = await come(introducer, phone, { time: time + 1 });
  assert.equal(await old.closed, 4000);
  await current.next();
  await works(current);
  await works(other);
  await atHome.alive();
});

test("the next list cuts off a removed device and one with a new key", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const [removed, changed, kept] = [newDevice(), newDevice(), newDevice()];
  const atHome = await server(introducer);
  await atHome.list(removed, changed, kept);
  const time = Date.now();
  const connections = [];
  for (const device of [removed, changed, kept]) {
    const connection = await come(introducer, device, { time });
    await connection.next();
    await works(connection);
    connections.push(connection);
  }
  const renewed = { ...newDevice(), id: changed.id };
  assert.deepEqual(await atHome.list(kept, renewed), { type: "devices", count: 2, seen: { [kept.id]: time } });
  assert.equal(await connections[0].closed, 4004);
  assert.equal(await connections[1].closed, 4004);
  await works(connections[2]);
  for (const device of [removed, changed]) {
    assert.deepEqual(await refusal(await come(introducer, device, { time: time + 1 })), { error: "unknown" });
  }
  await (await come(introducer, renewed, { time: time + 1 })).next();
  // A kept device keeps its last time, so an old proof stays worthless
  assert.equal((await refusal(await come(introducer, kept, { time }))).error, "used");
  assert.deepEqual(await atHome.list(), { type: "devices", count: 0, seen: {} });
  assert.equal(await connections[2].closed, 4004);
});

test("a list with a mistake changes nothing", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  const good = asListed(phone);
  const lists = [undefined, null, {}, "x", [null], [{ id: phone.id }], [{ ...good, id: "x" }], [{ ...good, id: [phone.id] }],
    [{ ...good, key: "x" }], [good, good], Array.from({ length: 201 }, () => asListed({ ...phone, id: newNumber() }))];
  for (const devices of lists) {
    atHome.say({ type: "devices", devices });
    assert.deepEqual(await atHome.next(), { type: "devices", error: "not understood" });
  }
  await works(await come(introducer, phone).then(async (connection) => { await connection.next(); return connection; }));
  // The same list again writes only the count
  const before = (await atHome.alive()).rows_written;
  await atHome.list(phone);
  assert.equal((await atHome.alive()).rows_written, before + 2);
});

test("pairing passes on messages between home and one new device", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const atHome = await server(introducer);
  const number = newNumber();
  assert.deepEqual(await refusal(await join(introducer, number)), { error: "code unknown" });
  await atHome.openPairing(number);
  assert.deepEqual(await refusal(await join(introducer, newNumber())), { error: "code unknown" });

  const device = await join(introducer, number);
  assert.deepEqual(await atHome.next(), { type: "pairing_joined" });
  device.send(JSON.stringify({ type: "pairing", data: "sealed question" }));
  assert.deepEqual(await atHome.next(), { type: "pairing", data: "sealed question" });
  atHome.say({ type: "pairing", data: "sealed answer" });
  assert.deepEqual(await device.next(), { type: "pairing", data: "sealed answer" });

  // Somebody else with the same code, also after the first device has left
  assert.deepEqual(await refusal(await join(introducer, number)), { error: "code used" });
  device.close();
  assert.deepEqual(await atHome.next(), { type: "pairing_left" });
  assert.deepEqual(await refusal(await join(introducer, number)), { error: "code used" });

  atHome.say({ type: "close_pairing" });
  await atHome.alive();
  assert.deepEqual(await refusal(await join(introducer, number)), { error: "code unknown" });
});

test("the end of a connection causes no error, with and without a pairing", async (t) => {
  const errors = [];
  const introducer = await startIntroducer(t, home.publicKey, { entry: "test/telltale.js", onError: (text) => errors.push(text) });
  const time = Date.now();
  for (const [round, hasPairing] of [false, true].entries()) {
    const atHome = await server(introducer, time + round);
    if (hasPairing) {
      const number = newNumber();
      await atHome.openPairing(number);
      const device = await join(introducer, number);
      assert.deepEqual(await atHome.next(), { type: "pairing_joined" });
      device.close();
      assert.deepEqual(await atHome.next(), { type: "pairing_left" });
    }
    atHome.close();
    await wait(300);
  }
  assert.deepEqual(errors, []);
});

test("a pairing ends with its time, with a new code and with the server's connection", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const time = Date.now();
  const atHome = await server(introducer, time);
  const numbers = [newNumber(), newNumber(), newNumber()];
  await atHome.openPairing(numbers[0], 0.3);
  await wait(350);
  assert.deepEqual(await refusal(await join(introducer, numbers[0])), { error: "code unknown" });

  await atHome.openPairing(numbers[1]);
  const device = await join(introducer, numbers[1]);
  await atHome.next();
  await works(device);
  // The end of the old pairing is not reported as the end of the new one
  await atHome.openPairing(numbers[2]);
  assert.equal(await device.closed, 4005);
  assert.deepEqual(await refusal(await join(introducer, numbers[1])), { error: "code unknown" });
  const next = await join(introducer, numbers[2]);
  assert.deepEqual(await atHome.next(), { type: "pairing_joined" });
  await works(next);

  await server(introducer, time + 1);
  assert.equal(await next.closed, 4005);
  assert.deepEqual(await refusal(await join(introducer, numbers[2])), { error: "code unknown" });

  const wrong = [{}, { number: numbers[0] }, { number: "x", seconds: 60 }, { number: [numbers[0]], seconds: 60 }, { number: numbers[0], seconds: 601 }];
  const again = await server(introducer, time + 2);
  for (const message of wrong) again.say({ type: "open_pairing", ...message });
  await again.alive();
  assert.deepEqual(await refusal(await join(introducer, numbers[0])), { error: "code unknown" });
});

test("a paired device cannot take part in a pairing", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  const paired = await come(introducer, phone);
  await paired.next();
  const number = newNumber();
  await atHome.openPairing(number);
  const device = await join(introducer, number);
  await atHome.next();
  paired.send(JSON.stringify({ type: "pairing", data: "from the wrong one" }));
  await works(paired);
  atHome.say({ type: "pairing", data: "only for the new one" });
  assert.equal((await device.next()).data, "only for the new one");
  // Neither side heard anything of the other device
  await works(paired);
  await atHome.alive();
});

test("a device that talks too much or nonsense is cut off", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  let time = Date.now();
  for (const nonsense of ["x", "null", '{"type":1}', JSON.stringify({ type: "pairing", data: "x".repeat(9000) })]) {
    const connection = await come(introducer, phone, { time: time += 1 });
    connection.send(nonsense);
    assert.equal(await connection.closed, 4002);
  }
  const connection = await come(introducer, phone, { time: time += 1 });
  for (let turn = 0; turn < 50; turn += 1) connection.send('{"type":"from a newer app"}');
  await connection.next();
  await works(connection);
  connection.send('{"type":"from a newer app"}');
  assert.equal(await connection.closed, 4006);
  await atHome.alive();
});

test("marks, list and pairing survive while the introducer sleeps", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  const paired = await come(introducer, phone);
  await paired.next();
  const number = newNumber();
  await atHome.openPairing(number);
  const sleep = () => introducer.unsafeEvictDurableObject("introducer", "Introducer", { name: "home", webSockets: "hibernate" });

  await sleep();
  await works(paired);
  const device = await join(introducer, number);
  assert.deepEqual(await atHome.next(), { type: "pairing_joined" });
  await sleep();
  device.send(JSON.stringify({ type: "pairing", data: "after the sleep" }));
  assert.equal((await atHome.next()).data, "after the sleep");
  assert.deepEqual(await refusal(await join(introducer, number)), { error: "code used" });
  await sleep();
  await atHome.list();
  assert.equal(await paired.closed, 4004);
});

test("too many tries are stopped, and the home server is not affected", async (t) => {
  const limit = (name, limit) => ({ [name]: { namespace_id: String(limit), simple: { limit, period: 60 } } });
  for (const limits of [limit("TRIES_OF_ONE", 3), limit("TRIES_OF_ALL", 4)]) {
    const introducer = await startIntroducer(t, home.publicKey, { limits });
    let stopped = null;
    // A new minute may begin in between, so there are more tries than necessary
    for (let turn = 1; turn <= 12 && !stopped; turn += 1) {
      const answer = await join(introducer, newNumber()).then(refusal, () => null);
      if (!answer) stopped = turn;
    }
    assert.ok(stopped > 3, `stopped at ${stopped}`);
    assert.equal((await knock(introducer, {}, `/device?pairing=${newNumber()}`)).status, 429);
    await (await server(introducer)).alive();
  }
});

test("a paired device and home can talk, and nobody else is involved", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const [phone, other] = [newDevice(), newDevice()];
  const atHome = await server(introducer);
  await atHome.list(phone, other);
  const [connection, otherConnection] = [await come(introducer, phone), await come(introducer, other)];
  await connection.next();
  await otherConnection.next();

  // An id that the device claims itself is not used
  connection.send(JSON.stringify({ type: "to_home", id: other.id, data: "shown" }));
  assert.deepEqual(await atHome.next(), { type: "from_device", id: phone.id, data: "shown" });
  atHome.say({ type: "to_device", id: phone.id, data: "thanks" });
  assert.deepEqual(await connection.next(), { type: "from_home", data: "thanks" });
  for (const wrong of [{ data: "x" }, { id: phone.id }, { id: "x", data: "x" }, { id: newNumber(), data: "x" }]) atHome.say({ type: "to_device", ...wrong });
  connection.send(JSON.stringify({ type: "to_home", data: 1 }));
  await atHome.alive();
  await works(connection);
  await works(otherConnection);
});

test("a device hears when home is not connected", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const phone = newDevice();
  const atHome = await server(introducer);
  await atHome.list(phone);
  const connection = await come(introducer, phone);
  await connection.next();
  atHome.close();
  await atHome.closed;
  connection.send(JSON.stringify({ type: "to_home", data: "shown" }));
  assert.deepEqual(await connection.next(), { type: "home_missing" });
});

test("a new device cannot send messages of a paired one", async (t) => {
  const introducer = await startIntroducer(t, home.publicKey);
  const atHome = await server(introducer);
  const number = newNumber();
  await atHome.openPairing(number);
  const connection = await join(introducer, number);
  assert.deepEqual(await atHome.next(), { type: "pairing_joined" });
  connection.send(JSON.stringify({ type: "to_home", data: "shown" }));
  connection.send(JSON.stringify({ type: "pairing", data: "request" }));
  assert.deepEqual(await atHome.next(), { type: "pairing", data: "request" });
});
