// The introducer keeps one connection to the home server and notices when home goes silent. It also lets
// paired devices connect, and passes on messages while a new device is being paired.
//
// The home server opens a WebSocket at /server, proves who it is (see proof.js) and sends {"type":"alive"}
// at once and then every minute. Each one is answered with what was used today, so the server also knows
// that the connection works in both directions. A server that gets no answer must connect again, because
// Cloudflare's local engine does not deliver a close to a connection that has never sent anything.
//
// The other messages of the home server:
//   {"type":"devices","devices":[{"id","key"}]}   the whole list of paired devices, after every connection and
//                                                 every change. Answered with {"type":"devices","count","seen"} or
//                                                 {"type":"devices","error"}. A device that is missing is cut off.
//                                                 seen has the time of the last connection for each id
//   {"type":"open_pairing","number","seconds"}    lets one device in with this number
//   {"type":"pairing","data"}                     for the device that is being paired
//   {"type":"close_pairing"}
//   {"type":"to_device","id","data"}              for a paired device, if it is connected
// and five about the offline alarm, which alarms.js describes: "alarm",
// "alarm_settings", "alarm_test", "alarm_off" and "silence_noted".
// It receives {"type":"pairing_joined"}, {"type":"pairing","data"}, {"type":"pairing_left"}, when a paired device
// connects {"type":"device_seen","id","at"}, and what a paired device says as {"type":"from_device","id","data"}.
//
// Devices open a WebSocket at /device (see device.js). A new one may only send {"type":"pairing","data"}, which
// is passed on unread. A paired one is told {"type":"home","silent","since"} at once and after every change, with
// "alarm":true while the offline alarm is due. It may send {"type":"to_home","data"}, which is passed on unread
// together with its id, or answered with {"type":"home_missing"}, and it receives {"type":"from_home","data"}. Both
// sides sign what they say. With {"type":"alarm_shown"} it says that a person can see the offline alarm.
// Everybody may send the text ping, which is answered with pong without waking the stored part.

import { DurableObject } from "cloudflare:workers";
import { Alarms } from "./alarms.js";
import { deviceRequest, NUMBER, readDevice } from "./device.js";
import { isDeviceSignature, refuseProof, TIME_HEADER } from "./proof.js";

const PROTOCOL_VERSION = 4;
const CHECK_EVERY_MS = 60 * 1000;
const SILENT_AFTER_MS = 3 * 60 * 1000;
const MAX_MESSAGE_LENGTH = 64 * 1024;
const MAX_DEVICES = 200;
const MAX_PAIRING_S = 10 * 60;
// A device has little to say. More than this in one connection would only use up the daily allowance
const MAX_DEVICE_MESSAGES = 50;
const MAX_DEVICE_MESSAGE_LENGTH = 8 * 1024;
const PUBLIC_KEY = /^[A-Za-z0-9_-]{87}$/;

const CLOSED_REPLACED = 4000;
const CLOSED_SILENT = 4001;
const CLOSED_NOT_UNDERSTOOD = 4002;
// 4003 is in device.js
const CLOSED_REMOVED = 4004;
const CLOSED_PAIRING_ENDED = 4005;
const CLOSED_TOO_MANY = 4006;

export default {
  // Strangers are refused here, before the stored part is woken, so they cost as little as possible
  async fetch(request, env) {
    const wantsSocket = request.headers.get("Upgrade")?.toLowerCase() === "websocket";
    const { pathname } = new URL(request.url);
    const introducer = () => env.INTRODUCER.getByName("home");
    if (wantsSocket && pathname === "/server") {
      return (await refuseProof(request, env.SERVER_PUBLIC_KEY, Date.now())) ?? introducer().fetch(request);
    }
    if (wantsSocket && pathname === "/device") return deviceRequest(request, env, introducer);
    return new Response(null, { status: 404 });
  },
};

// Every connection carries one of these marks for its whole life, and it decides what the connection may do
const SERVER = "server";
const PAIRING = "pairing";
const DEVICE = "device";

export class Introducer extends DurableObject {
  checkEveryMs = CHECK_EVERY_MS;
  silentAfterMs = SILENT_AFTER_MS;
  // Refused devices are counted with the next written row, so a stranger cannot cause any writing
  refused = 0;
  // Rows that were written since then are counted in the same way
  uncountedRows = 0;

  constructor(ctx, env) {
    super(ctx, env);
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
    // Everything that must outlive a sleep or a restart is in this one row and in the list of devices
    ctx.storage.sql.exec(`
      CREATE TABLE IF NOT EXISTS state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        signed_at INTEGER NOT NULL DEFAULT 0,
        alive_at INTEGER NOT NULL DEFAULT 0,
        day TEXT NOT NULL DEFAULT '',
        connections INTEGER NOT NULL DEFAULT 0,
        messages INTEGER NOT NULL DEFAULT 0,
        checks INTEGER NOT NULL DEFAULT 0,
        rows_written INTEGER NOT NULL DEFAULT 0
      );
      INSERT OR IGNORE INTO state (id) VALUES (1);
      CREATE TABLE IF NOT EXISTS devices (
        id TEXT PRIMARY KEY,
        public_key TEXT NOT NULL,
        signed_at INTEGER NOT NULL DEFAULT 0
      ) WITHOUT ROWID;
    `);
    this.alarms = new Alarms(ctx.storage.sql, (rows) => { this.uncountedRows += rows; });
  }

  state() {
    return this.ctx.storage.sql.exec("SELECT * FROM state WHERE id = 1").one();
  }

  // Counts one connection, message or check, and saves the given times in the same written row
  count(kind, { signedAt, aliveAt, otherRows = 0 } = {}) {
    const state = this.state();
    // Cloudflare's daily limits start again at midnight UTC
    const day = new Date().toISOString().slice(0, 10);
    if (state.day !== day) {
      Object.assign(state, { day, connections: 0, messages: 0, checks: 0, rows_written: 0 });
    }
    state[kind] += 1;
    state.connections += this.refused;
    this.refused = 0;
    state.rows_written += 1 + otherRows + this.uncountedRows;
    this.uncountedRows = 0;
    state.signed_at = signedAt ?? state.signed_at;
    state.alive_at = aliveAt ?? state.alive_at;
    this.ctx.storage.sql.exec(
      `UPDATE state SET signed_at = ?, alive_at = ?, day = ?, connections = ?, messages = ?, checks = ?,
       rows_written = ? WHERE id = 1`,
      state.signed_at, state.alive_at, state.day, state.connections, state.messages, state.checks, state.rows_written,
    );
    return state;
  }

  async fetch(request) {
    return new URL(request.url).pathname === "/device" ? this.connectDevice(request) : this.connectServer(request);
  }

  // Accepts a connection with its marks. What note holds stays with the connection while the introducer sleeps
  accept(marks, note) {
    const [client, socket] = Object.values(new WebSocketPair());
    this.ctx.acceptWebSocket(socket, marks);
    socket.serializeAttachment(note);
    return { socket, response: new Response(null, { status: 101, webSocket: client }) };
  }

  // The open connections with this mark. A closed one can still be listed for a moment
  open(mark) {
    return this.ctx.getWebSockets(mark).filter((socket) => socket.readyState === WebSocket.OPEN);
  }

  // The home server

  async connectServer(request) {
    // Every signature works once. The time must be later than the last one, also after a restart
    const signedAt = Number(request.headers.get(TIME_HEADER));
    const { signed_at: newerThan } = this.state();
    if (signedAt <= newerThan) {
      return Response.json({ error: "used", newer_than: newerThan }, { status: 401 });
    }

    // After a break the old connection can look open for a while. The new one always wins
    for (const old of this.open(SERVER)) old.close(CLOSED_REPLACED, "replaced");
    // An open pairing belongs to the connection that opened it
    this.endPairing();
    const { socket, response } = this.accept([SERVER], { pairing: null });

    this.count("connections", { signedAt, aliveAt: Date.now(), otherRows: 1 });
    await this.ctx.storage.setAlarm(Date.now() + this.checkEveryMs);
    this.alarms.homeIsBack(Date.now());
    // The build tells home whether its copy of the introducer is a newer one
    send(socket, { type: "hello", version: PROTOCOL_VERSION, ...(this.env.BUILD ? { build: this.env.BUILD } : {}) });
    // Repeated with every connection until home has noted them
    for (const silence of this.alarms.ended()) send(socket, { type: "silence", ...silence });
    this.tellDevices();
    return response;
  }

  serverMessage(socket, message) {
    switch (message.type) {
      case "alive": {
        const { day, connections, messages, checks, rows_written } = this.count("messages", { aliveAt: Date.now() });
        send(socket, { type: "alive", usage: { day, connections, messages, checks, rows_written } });
        this.tellDevices();
        return;
      }
      case "devices":
        this.setDevices(socket, message.devices);
        return;
      case "open_pairing":
        this.count("messages");
        this.endPairing();
        if (fits(NUMBER, message.number) && message.seconds > 0 && message.seconds <= MAX_PAIRING_S) {
          const ends = Date.now() + message.seconds * 1000;
          socket.serializeAttachment({ pairing: { number: message.number, ends, taken: false } });
        }
        return;
      case "close_pairing":
        this.count("messages");
        this.endPairing();
        return;
      case "pairing":
        this.count("messages");
        if (typeof message.data === "string") {
          for (const device of this.open(PAIRING)) send(device, { type: "pairing", data: message.data });
        }
        return;
      case "to_device":
        this.count("messages");
        if (fits(NUMBER, message.id) && typeof message.data === "string") {
          for (const device of this.open(`${DEVICE}:${message.id}`)) send(device, { type: "from_home", data: message.data });
        }
        return;
      case "alarm":
        this.count("messages");
        if (this.isListed(message.id)) this.alarms.keep(message.id, message.message, message.kept_s, Date.now());
        return;
      case "alarm_settings":
        this.count("messages");
        this.alarms.setUp(message, Date.now());
        send(socket, { type: "alarms", count: this.alarms.count(Date.now()) });
        return;
      case "alarm_test":
        this.count("messages");
        if (this.isListed(message.id)) return this.testAlarm(socket, message);
        return;
      case "alarm_off":
        this.count("messages");
        this.alarms.turnOff();
        return;
      case "silence_noted":
        this.count("messages");
        this.alarms.forget(message.since);
        return;
      default:
        // A newer server may send messages that this version does not know yet
        this.count("messages");
    }
  }

  isListed(id) {
    return fits(NUMBER, id) && this.ctx.storage.sql.exec("SELECT id FROM devices WHERE id = ?", id).toArray().length > 0;
  }

  async testAlarm(socket, { id, message }) {
    const result = await this.alarms.deliver(message);
    if (socket.readyState === WebSocket.OPEN) send(socket, { type: "alarm_test", id, result });
  }

  // Takes over the whole list, or nothing of it when anything in it is wrong
  setDevices(socket, list) {
    const good = Array.isArray(list) && list.length <= MAX_DEVICES &&
      list.every((device) => fits(NUMBER, device?.id) && fits(PUBLIC_KEY, device.key));
    const wanted = new Map(good ? list.map(({ id, key }) => [id, key]) : []);
    if (!good || wanted.size !== list.length) {
      this.count("messages");
      send(socket, { type: "devices", error: "not understood" });
      return;
    }
    const { sql } = this.ctx.storage;
    let rows = 0;
    for (const { id, public_key: key } of sql.exec("SELECT id, public_key FROM devices").toArray()) {
      if (wanted.get(id) === key) {
        wanted.delete(id);
        continue;
      }
      sql.exec("DELETE FROM devices WHERE id = ?", id);
      this.alarms.remove(id);
      rows += 1;
      for (const device of this.open(`${DEVICE}:${id}`)) device.close(CLOSED_REMOVED, "removed");
    }
    for (const [id, key] of wanted) {
      sql.exec("INSERT INTO devices (id, public_key) VALUES (?, ?)", id, key);
      rows += 1;
    }
    this.count("messages", { otherRows: rows });
    const seen = sql.exec("SELECT id, signed_at FROM devices WHERE signed_at > 0").toArray();
    send(socket, { type: "devices", count: list.length, seen: Object.fromEntries(seen.map((row) => [row.id, row.signed_at])) });
  }

  // Devices

  async connectDevice(request) {
    const url = new URL(request.url);
    const device = readDevice(url);
    const refuse = (refusal) => {
      this.refused += 1;
      return Response.json(refusal, { status: 401 });
    };
    if (device.pairing) return this.joinPairing(device.pairing) ?? refuse({ error: this.pairingRefusal(device.pairing) });

    const find = () => this.ctx.storage.sql.exec("SELECT public_key, signed_at FROM devices WHERE id = ?", device.id).toArray()[0];
    const key = find()?.public_key;
    // The same answer for an unknown id and a wrong signature
    if (!key || !(await isDeviceSignature(key, device, url.host))) return refuse({ error: "unknown" });
    // Read again, because the list may have changed during the check above
    const known = find();
    if (known?.public_key !== key) return refuse({ error: "unknown" });
    if (device.time <= known.signed_at) return refuse({ error: "used", newer_than: known.signed_at });

    this.ctx.storage.sql.exec("UPDATE devices SET signed_at = ? WHERE id = ?", device.time, device.id);
    this.count("connections", { otherRows: 1 });
    const mark = `${DEVICE}:${device.id}`;
    for (const old of this.open(mark)) old.close(CLOSED_REPLACED, "replaced");
    const { response } = this.accept([DEVICE, mark], { messages: 0, told: null });
    for (const server of this.open(SERVER)) send(server, { type: "device_seen", id: device.id, at: device.time });
    this.tellDevices();
    return response;
  }

  // Tells every paired device whether home is silent and the alarm is due, but only when it has not heard this yet
  tellDevices() {
    const { alive_at: aliveAt } = this.state();
    const silent = Date.now() - aliveAt >= this.silentAfterMs;
    const alarm = silent && this.alarms.isDue();
    const news = `${silent} ${alarm}`;
    for (const device of this.open(DEVICE)) {
      const note = device.deserializeAttachment();
      if (note.told === news) continue;
      device.serializeAttachment({ ...note, told: news });
      send(device, { type: "home", silent, since: silent && aliveAt ? aliveAt : null, ...(alarm ? { alarm } : {}) });
    }
  }

  // Pairing

  currentPairing() {
    const [server] = this.open(SERVER);
    const pairing = server?.deserializeAttachment().pairing;
    return pairing && Date.now() < pairing.ends ? { server, pairing } : null;
  }

  joinPairing(number) {
    const current = this.currentPairing();
    if (current?.pairing.number !== number || current.pairing.taken) return null;
    // The number stays taken when this device leaves, so nobody can continue in its place
    current.server.serializeAttachment({ pairing: { ...current.pairing, taken: true } });
    this.count("connections");
    const { response } = this.accept([PAIRING, number], { messages: 0 });
    send(current.server, { type: "pairing_joined" });
    return response;
  }

  pairingRefusal(number) {
    return this.currentPairing()?.pairing.number === number ? "code used" : "code unknown";
  }

  endPairing() {
    for (const server of this.open(SERVER)) server.serializeAttachment({ pairing: null });
    for (const device of this.open(PAIRING)) device.close(CLOSED_PAIRING_ENDED, "pairing ended");
  }

  deviceId(socket) {
    return this.ctx.getTags(socket)[1].slice(DEVICE.length + 1);
  }

  deviceMessage(socket, message, isPairing) {
    this.count("messages");
    const note = socket.deserializeAttachment();
    if (note.messages >= MAX_DEVICE_MESSAGES) {
      socket.close(CLOSED_TOO_MANY, "too many messages");
      return;
    }
    socket.serializeAttachment({ ...note, messages: note.messages + 1 });
    if (!isPairing && message.type === "alarm_shown") this.alarms.confirmed(this.deviceId(socket));
    // Everything else from a device has no effect, whatever it says
    if (typeof message.data !== "string") return;
    if (!isPairing && message.type === "to_home") {
      const [server] = this.open(SERVER);
      // The id comes from the connection, so no device can speak for another one
      if (server) send(server, { type: "from_device", id: this.deviceId(socket), data: message.data });
      else send(socket, { type: "home_missing" });
    }
    if (!isPairing || message.type !== "pairing") return;
    const current = this.currentPairing();
    if (current) send(current.server, { type: "pairing", data: message.data });
    else this.endPairing();
  }

  // Called by Cloudflare for all connections

  webSocketMessage(socket, text) {
    if (socket.readyState !== WebSocket.OPEN) return;
    const [mark] = this.ctx.getTags(socket);
    let message = null;
    try {
      if (text.length <= (mark === SERVER ? MAX_MESSAGE_LENGTH : MAX_DEVICE_MESSAGE_LENGTH)) message = JSON.parse(text);
    } catch {
      // Closed below, like every message without a type
    }
    if (typeof message?.type !== "string") {
      this.count("messages");
      socket.close(CLOSED_NOT_UNDERSTOOD, "not understood");
    } else if (mark === SERVER) {
      return this.serverMessage(socket, message);
    } else {
      this.deviceMessage(socket, message, mark === PAIRING);
    }
  }

  webSocketClose(socket) {
    const [mark, number] = this.ctx.getTags(socket);
    if (mark === SERVER && !this.open(SERVER).length) this.endPairing();
    const current = mark === PAIRING ? this.currentPairing() : null;
    if (current && current.pairing.number === number) send(current.server, { type: "pairing_left" });
  }

  async alarm() {
    // The next check is set first, so a failure below cannot end the chain
    await this.ctx.storage.setAlarm(Date.now() + this.checkEveryMs);
    const { alive_at: aliveAt } = this.count("checks", { otherRows: 1 });
    if (Date.now() - aliveAt >= this.silentAfterMs) {
      for (const socket of this.open(SERVER)) socket.close(CLOSED_SILENT, "silent");
    }
    const round = this.alarms.check(Date.now(), aliveAt);
    this.tellDevices();
    if (!this.currentPairing()) this.endPairing();
    // Last, because Google can take a while
    if (round) await this.alarms.send(round);
  }
}

function fits(pattern, value) {
  return typeof value === "string" && pattern.test(value);
}

function send(socket, message) {
  socket.send(JSON.stringify(message));
}
