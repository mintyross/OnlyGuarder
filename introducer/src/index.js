// The introducer keeps one connection to the home server and notices when home goes silent.
//
// The home server opens a WebSocket at /server, proves who it is (see proof.js) and sends {"type":"alive"}
// at once and then every minute. Each one is answered with what was used today, so the server also knows
// that the connection works in both directions. A server that gets no answer must connect again, because
// Cloudflare's local engine does not deliver a close to a connection that has never sent anything.

import { DurableObject } from "cloudflare:workers";
import { refuseProof, TIME_HEADER } from "./proof.js";

const PROTOCOL_VERSION = 1;
const CHECK_EVERY_MS = 60 * 1000;
const SILENT_AFTER_MS = 3 * 60 * 1000;
const MAX_MESSAGE_LENGTH = 64 * 1024;

const CLOSED_REPLACED = 4000;
const CLOSED_SILENT = 4001;
const CLOSED_NOT_UNDERSTOOD = 4002;

export default {
  // Strangers are refused here, before the stored part is woken, so they cost as little as possible
  async fetch(request, env) {
    const wantsSocket = request.headers.get("Upgrade")?.toLowerCase() === "websocket";
    if (new URL(request.url).pathname !== "/server" || !wantsSocket) {
      return new Response(null, { status: 404 });
    }
    const refusal = await refuseProof(request, env.SERVER_PUBLIC_KEY, Date.now());
    return refusal ?? env.INTRODUCER.getByName("home").fetch(request);
  },
};

export class Introducer extends DurableObject {
  checkEveryMs = CHECK_EVERY_MS;
  silentAfterMs = SILENT_AFTER_MS;

  constructor(ctx, env) {
    super(ctx, env);
    // Everything that must outlive a sleep or a restart is in this one row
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
    `);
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
    state.rows_written += 1 + otherRows;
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
    // Every signature works once. The time must be later than the last one, also after a restart
    const signedAt = Number(request.headers.get(TIME_HEADER));
    const { signed_at: newerThan } = this.state();
    if (signedAt <= newerThan) {
      return Response.json({ error: "used", newer_than: newerThan }, { status: 401 });
    }

    // After a break the old connection can look open for a while. The new one always wins
    for (const old of this.ctx.getWebSockets()) old.close(CLOSED_REPLACED, "replaced");
    const [client, server] = Object.values(new WebSocketPair());
    this.ctx.acceptWebSocket(server);

    this.count("connections", { signedAt, aliveAt: Date.now(), otherRows: 1 });
    await this.ctx.storage.setAlarm(Date.now() + this.checkEveryMs);
    server.send(JSON.stringify({ type: "hello", version: PROTOCOL_VERSION }));
    return new Response(null, { status: 101, webSocket: client });
  }

  webSocketMessage(socket, message) {
    if (socket.readyState !== WebSocket.OPEN) return;
    let type;
    try {
      if (message.length <= MAX_MESSAGE_LENGTH) type = JSON.parse(message).type;
    } catch {
      // Closed below, like every message without a type
    }
    if (typeof type !== "string") {
      this.count("messages");
      socket.close(CLOSED_NOT_UNDERSTOOD, "not understood");
      return;
    }
    if (type !== "alive") {
      // A newer server may send messages that this version does not know yet
      this.count("messages");
      return;
    }
    const { day, connections, messages, checks, rows_written } = this.count("messages", { aliveAt: Date.now() });
    socket.send(JSON.stringify({ type: "alive", usage: { day, connections, messages, checks, rows_written } }));
  }

  async alarm() {
    // The next check is set first, so a failure below cannot end the chain
    await this.ctx.storage.setAlarm(Date.now() + this.checkEveryMs);
    const { alive_at: aliveAt } = this.count("checks", { otherRows: 1 });
    if (Date.now() - aliveAt >= this.silentAfterMs) {
      for (const socket of this.ctx.getWebSockets()) socket.close(CLOSED_SILENT, "silent");
    }
  }
}
