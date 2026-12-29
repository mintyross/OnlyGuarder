// The offline alarm. The home server seals an alarm for each phone in advance, and it is sent through Google when home
// has been silent for too long. Nobody here can read or change it.
//
// The home server says:
//   {"type":"alarm","id","message","kept_s"}      the alarm for one paired phone, which can be used for this long. A message
//                                                 is a finished request: {"address","authorization","ttl","urgency","body"}
//   {"type":"alarm_settings","ids","wait_s","pause_s"}   the phones that keep their alarm, after how many seconds of silence
//                                                 it is due, and how long it is paused from now on. Answered with
//                                                 {"type":"alarms","count"}
//   {"type":"alarm_test","id","message"}          sent at once, and answered with {"type":"alarm_test","id","result"}
//   {"type":"alarm_off"}                         home will not come back, so nobody is told about its silence
//   {"type":"silence_noted","since"}
// It is told {"type":"silence","since","until","rounds","confirmed"} about every silence that was long enough for an alarm,
// with the number of times that the alarm went out.
//
// All times from home are durations, because its clock may be wrong.

// The same rule as in server/app/alerts.py. Nothing else is accepted, so home cannot use the introducer to contact others
const ADDRESS = /^https:\/\/fcm\.googleapis\.com\/(?:fcm\/send|wp)\/[A-Za-z0-9_:%.-]{20,1000}$/;
const AUTHORIZATION = /^vapid t=[A-Za-z0-9_.-]{20,1000}, k=[A-Za-z0-9_-]{87}$/;
const BODY = /^[A-Za-z0-9_-]{100,6000}$/;
const DAY_S = 24 * 3600;
const LEAST_WAIT_S = 180;
const LONGEST_WAIT_S = 1800;
// Cloudflare's free plan allows 50 requests in one go, and 6 of them at the same time
const MAX_PHONES = 40;
const AT_ONCE = 6;
const GOOGLE_WAIT_MS = 10_000;
// After the first alarm, and only while no phone has confirmed it
const REPEATED_AFTER_S = [600, 3600];
// While Google cannot be reached, every check tries again for this long, and then only every ten minutes
const QUICK_TRIES_S = 1800;
const SLOW_TRY_S = 600;
const MAX_SILENCES = 20;

export class Alarms {
  secondMs = 1000;

  // noteRows is told how many rows were written, because they are part of the daily allowance
  constructor(sql, noteRows) {
    this.sql = sql;
    this.noteRows = noteRows;
    sql.exec(`
      CREATE TABLE IF NOT EXISTS alarms (
        id TEXT PRIMARY KEY,
        message TEXT NOT NULL,
        ends INTEGER NOT NULL
      ) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS alarm_settings (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        wait_s INTEGER NOT NULL,
        paused_until INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS silences (
        since INTEGER PRIMARY KEY,
        until INTEGER,
        rounds INTEGER NOT NULL DEFAULT 0,
        first_at INTEGER,
        next_at INTEGER NOT NULL,
        confirmed INTEGER NOT NULL DEFAULT 0
      );
    `);
  }

  rows(text, ...values) {
    return this.sql.exec(text, ...values).toArray();
  }

  write(text, ...values) {
    const cursor = this.sql.exec(text, ...values);
    cursor.toArray();
    this.noteRows(cursor.rowsWritten);
  }

  // What the home server says

  keep(id, message, keptS, now) {
    const good = readMessage(message);
    if (!good || !(keptS > 0 && keptS <= DAY_S)) return;
    const known = this.rows("SELECT id FROM alarms WHERE id = ?", id).length;
    if (!known && this.rows("SELECT id FROM alarms").length >= MAX_PHONES) return;
    this.write("INSERT OR REPLACE INTO alarms (id, message, ends) VALUES (?, ?, ?)", id, JSON.stringify(good), Math.round(now + keptS * 1000));
  }

  remove(id) {
    if (this.rows("SELECT id FROM alarms WHERE id = ?", id).length) this.write("DELETE FROM alarms WHERE id = ?", id);
  }

  setUp({ ids, wait_s: waitS, pause_s: pauseS }, now) {
    if (!Array.isArray(ids) || !Number.isFinite(waitS) || !Number.isFinite(pauseS)) return;
    for (const { id } of this.rows("SELECT id FROM alarms")) if (!ids.includes(id)) this.remove(id);
    const wait = Math.round(Math.min(Math.max(waitS, LEAST_WAIT_S), LONGEST_WAIT_S));
    const pausedUntil = pauseS > 0 ? Math.round(now + Math.min(pauseS, DAY_S) * this.secondMs) : 0;
    const [old] = this.rows("SELECT wait_s, paused_until FROM alarm_settings");
    if (old?.wait_s === wait && old.paused_until === pausedUntil) return;
    this.write("INSERT OR REPLACE INTO alarm_settings (id, wait_s, paused_until) VALUES (1, ?, ?)", wait, pausedUntil);
  }

  turnOff() {
    for (const table of ["alarms", "alarm_settings", "silences"]) this.write(`DELETE FROM ${table}`);
  }

  count(now) {
    return this.rows("SELECT id FROM alarms WHERE ends > ?", now).length;
  }

  // The silence

  open() {
    return this.rows("SELECT * FROM silences WHERE until IS NULL")[0];
  }

  isDue() {
    return this.open() !== undefined;
  }

  homeIsBack(now) {
    if (this.open()) this.write("UPDATE silences SET until = ? WHERE until IS NULL", now);
  }

  ended() {
    return this.rows("SELECT since, until, rounds, confirmed FROM silences WHERE until IS NOT NULL ORDER BY since")
      .map((row) => ({ ...row, confirmed: row.confirmed === 1 }));
  }

  forget(since) {
    if (Number.isInteger(since)) this.write("DELETE FROM silences WHERE since = ? AND until IS NOT NULL", since);
  }

  // Only a phone that is meant to get the alarm can say that it was seen
  confirmed(id) {
    const isAsked = this.rows("SELECT id FROM alarms WHERE id = ?", id).length > 0;
    if (isAsked && this.open()?.confirmed === 0) this.write("UPDATE silences SET confirmed = 1 WHERE until IS NULL");
  }

  // Called with every check. Returns the silence when its alarm must be sent now
  check(now, aliveAt) {
    let silence = this.open();
    if (!silence) {
      const [settings] = this.rows("SELECT wait_s, paused_until FROM alarm_settings");
      if (!settings || now < settings.paused_until || now - aliveAt < settings.wait_s * this.secondMs) return null;
      if (this.rows("SELECT since FROM silences").length >= MAX_SILENCES) this.write("DELETE FROM silences WHERE since = (SELECT MIN(since) FROM silences)");
      this.write("INSERT OR REPLACE INTO silences (since, next_at) VALUES (?, ?)", aliveAt, now);
      silence = this.open();
    }
    const isOver = silence.confirmed || silence.rounds > REPEATED_AFTER_S.length;
    return !isOver && now >= silence.next_at && this.count(now) ? silence : null;
  }

  async send({ since, rounds, first_at: firstAt }) {
    const now = Date.now();
    const results = [];
    const alarms = this.rows("SELECT id, message FROM alarms WHERE ends > ?", now);
    for (let start = 0; start < alarms.length; start += AT_ONCE) {
      results.push(...await Promise.all(alarms.slice(start, start + AT_ONCE).map(async ({ id, message }) => {
        const result = await this.deliver(JSON.parse(message));
        // Home learns of a dead address when it sends the next alert there. It may have brought a new one by now
        if (result === "gone") this.write("DELETE FROM alarms WHERE id = ? AND message = ?", id, message);
        return result;
      })));
    }
    if (!results.includes("accepted") && results.includes("later")) {
      const pauseS = now - since < QUICK_TRIES_S * this.secondMs ? 0 : SLOW_TRY_S;
      this.write("UPDATE silences SET next_at = ? WHERE since = ?", Math.round(now + pauseS * this.secondMs), since);
      return;
    }
    const first = firstAt ?? now;
    const nextAt = Math.round(first + (REPEATED_AFTER_S[rounds] ?? 0) * this.secondMs);
    this.write("UPDATE silences SET rounds = ?, first_at = ?, next_at = ? WHERE since = ?", rounds + 1, first, nextAt, since);
  }

  // Returns accepted, gone when Google no longer knows the address, later for a passing problem, or failed
  async deliver(message) {
    const good = readMessage(message);
    if (!good) return "failed";
    try {
      const { status, body } = await fetch(good.address, {
        method: "POST",
        headers: {
          Authorization: good.authorization,
          "Content-Encoding": "aes128gcm",
          "Content-Type": "application/octet-stream",
          TTL: String(good.ttl),
          Urgency: good.urgency,
        },
        body: Uint8Array.fromBase64(good.body, { alphabet: "base64url" }),
        redirect: "manual",
        signal: AbortSignal.timeout(GOOGLE_WAIT_MS),
      });
      await body?.cancel();
      if (status >= 200 && status < 300) return "accepted";
      if (status === 404 || status === 410) return "gone";
      return status === 429 || status >= 500 ? "later" : "failed";
    } catch {
      return "later";
    }
  }
}

// Only the parts that are needed, or null when anything is wrong
function readMessage(message) {
  const { address, authorization, ttl, urgency, body } = message ?? {};
  const fits = (pattern, value) => typeof value === "string" && pattern.test(value);
  const good = fits(ADDRESS, address) && fits(AUTHORIZATION, authorization) && fits(BODY, body) &&
    Number.isInteger(ttl) && ttl >= 0 && ttl <= DAY_S && (urgency === "high" || urgency === "normal");
  return good ? { address, authorization, ttl, urgency, body } : null;
}
