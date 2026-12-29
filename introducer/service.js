// The setup inside the separate service of the home server. service.py starts it after it has fetched the tools:
//   node service.js run       logs in to Cloudflare, uploads the introducer and tells the home server its address
//   node service.js logout    the last command of the service, after every kind of end
// The person is in the viewer. So every step is told to the home server at /outside/progress, which answers with what the
// person has chosen. The server hears of the present step every two seconds, also when nothing has changed.
//
//   step          more                     what the answer can hold
//   preparing                              service.py tells this while it fetches the tools
//   code          code, ends_at            the login code to approve at Cloudflare
//   code_ended    refused                  again: true makes a new code
//   accounts      names                    account: the number of the chosen one in names
//   other_account                          go_on: true uploads a second introducer, because the present one is not there
//   no_name                                again: true tries again after a workers.dev name was made at Cloudflare
//   installing
//   logging_out
//   done          logged_out               the end. logged_out is false when Cloudflare did not confirm it
//   failed        logged_out, reason       reason is one of REASONS
//
// Every answer can hold stop: true. The login stays in RUNTIME_DIRECTORY, which is in memory and is removed by systemd.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as wait } from "node:timers/promises";
import { pathToFileURL } from "node:url";
import {
  deployCommand, forgetOutput, introducerName, PERMISSIONS, post, readDeployedHost, startWrangler, WRANGLER,
} from "./steps.js";

export const REASONS = ["stopped", "tools", "login", "account", "upload", "server", "interrupted"];
const TOLD_EVERY_MS = 2000;
// A restart of the server, for example, takes some seconds
const SERVER_AWAY_MS = 60_000;
// Windows has no groups of processes. It is only used for the tests
const IS_GROUPED = process.platform !== "win32";
const CODE = /and enter the code:\s+([A-Za-z0-9-]{6,16})\s+You have (\d+) minutes? /;
const NOT_THERE = /\[code: (10007|10090)\]/;
const ACCOUNT = /^ {2}`(.*)`: `([0-9a-f]{32})`$/gm;

export class Failed extends Error {
  constructor(reason, text = reason) {
    super(text);
    this.reason = reason;
  }
}

const plain = (text) => text.replace(/\x1b\[[0-9;]*m/g, "").replaceAll("\r", "");
// What the viewer shows is only text, and short
const shown = (name) => name.replace(/[\p{C}\p{Zl}\p{Zp}]/gu, " ").trim().slice(0, 100) || "Account without a name";

export class Service {
  constructor({ folder, program = WRANGLER, toldEveryMs = TOLD_EVERY_MS, serverAwayMs = SERVER_AWAY_MS, log = console.log }) {
    Object.assign(this, { folder, program, toldEveryMs, serverAwayMs, log });
    this.setup = JSON.parse(readFileSync(join(folder, "setup.json"), "utf8"));
    this.account = null;
    this.heardAt = Date.now();
  }

  async tell(step, more = {}) {
    try {
      const answer = await post(this.setup.server, "/outside/progress", { ticket: this.setup.ticket, step, ...more });
      this.heardAt = Date.now();
      if (answer?.stop === true) throw new Failed("stopped");
      return answer ?? {};
    } catch (error) {
      if (error instanceof Failed) throw error;
      if (error.refused || Date.now() - this.heardAt > this.serverAwayMs) throw new Failed("server", error.message);
      return {};
    }
  }

  // Tells the step until the answer has what is asked for
  async ask(step, more, wanted) {
    for (;;) {
      const answer = await this.tell(step, more);
      if (wanted(answer)) return answer;
      await wait(this.toldEveryMs);
    }
  }

  // Runs Wrangler and keeps telling the step. present returns the step, which can change with what Wrangler has written
  async wrangler(args, present, { isLogged = true } = {}) {
    const more = { NO_COLOR: "1", FORCE_COLOR: "0", HOME: this.folder, ...(this.account ? { CLOUDFLARE_ACCOUNT_ID: this.account } : {}) };
    const child = startWrangler(this.program, this.folder, args, { stdio: ["ignore", "pipe", "pipe"], more, detached: IS_GROUPED });
    let output = "";
    for (const stream of [child.stdout, child.stderr]) stream.setEncoding("utf8").on("data", (text) => { output += text; });
    let ended = null;
    const end = new Promise((resolve) => {
      child.on("error", () => resolve(ended = { code: 1 }));
      child.on("close", (code) => resolve(ended = { code }));
    });
    const gone = new Promise((resolve) => { child.on("error", resolve); child.on("exit", resolve); });
    try {
      while (!ended) {
        await this.tell(...present(plain(output)));
        await Promise.race([end, wait(this.toldEveryMs)]);
      }
    } finally {
      if (!ended) {
        // Wrangler starts a second process that does the work, and both must end
        if (IS_GROUPED && child.pid) process.kill(-child.pid, "SIGKILL");
        else child.kill("SIGKILL");
        await gone;
        // A process that is still ending must not keep this program open
        for (const stream of [child.stdout, child.stderr]) stream.destroy();
      }
    }
    output = plain(output);
    if (isLogged) this.log(output.trim());
    return { worked: ended.code === 0, output };
  }

  async logIn() {
    for (;;) {
      let code = null;
      const { worked, output } = await this.wrangler(["login", "--device", "--browser=false", "--scopes", ...PERMISSIONS], (text) => {
        const found = code ? null : CODE.exec(text);
        if (found) code = { code: found[1], ends_at: Math.floor(Date.now() / 1000) + Number(found[2]) * 60 };
        return code ? ["code", code] : ["preparing"];
      }, { isLogged: false });
      if (worked) return;
      const refused = output.includes("Consent denied");
      if (!refused && !output.includes("Device code expired")) {
        this.log(output.trim());
        throw new Failed("login");
      }
      await this.ask("code_ended", { refused }, ({ again }) => again === true);
    }
  }

  // Whether the introducer is in the account. Wrangler has no answer when the login covers several accounts
  async look(name) {
    const { worked, output } = await this.wrangler(["deployments", "status", "--name", name, "--json"], () => ["installing"], { isLogged: false });
    if (worked) return { isThere: true };
    if (output.includes("More than one account available")) {
      const accounts = [...output.matchAll(ACCOUNT)].map(([, label, id]) => ({ label: shown(label), id }));
      if (accounts.length > 1) return { accounts };
    }
    if (NOT_THERE.test(output)) return { isThere: false };
    this.log(output.trim());
    throw new Failed("account");
  }

  // Finds the account of the present introducer, or asks for one. Otherwise a wrong account would silently get a second one
  async chooseAccount(name) {
    let found = await this.look(name);
    if (found.accounts) {
      const { accounts } = found;
      found = { isThere: false };
      if (this.setup.host) {
        for (const { id } of accounts) {
          this.account = id;
          found = await this.look(name);
          if (found.isThere) return;
        }
      }
      const names = accounts.map(({ label }) => label);
      const isOne = ({ account }) => Number.isInteger(account) && account >= 0 && account < accounts.length;
      const { account } = await this.ask("accounts", { names }, isOne);
      this.account = accounts[account].id;
    }
    if (this.setup.host && !found.isThere) await this.ask("other_account", {}, ({ go_on: goOn }) => goOn === true);
  }

  async upload(name) {
    for (;;) {
      forgetOutput(this.folder);
      const { worked, output } = await this.wrangler(deployCommand(name, this.setup.public_key), () => ["installing"]);
      if (worked) {
        const host = readDeployedHost(this.folder, name);
        if (host) return host;
        throw new Failed("upload", "the introducer has no address at workers.dev");
      }
      if (!output.includes("register a workers.dev subdomain here")) throw new Failed("upload");
      await this.ask("no_name", {}, ({ again }) => again === true);
    }
  }

  async finish(host) {
    for (;;) {
      try {
        await post(this.setup.server, "/outside/finish", { ticket: this.setup.ticket, host });
        return;
      } catch (error) {
        if (error.refused) throw new Failed("server", error.message);
        await this.tell("installing");
        await wait(this.toldEveryMs);
      }
    }
  }

  async run() {
    try {
      await this.logIn();
      const name = introducerName(this.setup.host);
      await this.chooseAccount(name);
      await this.finish(await this.upload(name));
      this.note({ step: "done" });
    } catch (error) {
      this.log(`The setup ended: ${error.message}`);
      this.note({ step: "failed", reason: error instanceof Failed ? error.reason : "interrupted" });
    }
  }

  // The last command tells the end, because only then it is known whether the login is gone
  note(outcome) {
    writeFileSync(join(this.folder, "outcome.json"), JSON.stringify(outcome));
  }

  async logOut() {
    const file = join(this.folder, "outcome.json");
    const outcome = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : { step: "failed", reason: "interrupted" };
    // Whatever the server says now, the logout goes on
    const present = () => ["logging_out"];
    const tell = this.tell.bind(this);
    this.tell = (...step) => tell(...step).catch(() => ({}));
    let loggedOut = false;
    for (let turn = 0; turn < 3 && !loggedOut; turn += 1) {
      if (turn) await wait(this.toldEveryMs);
      // Wrangler reports a success only after Cloudflare has answered, but it does not look at the answer
      const { worked, output } = await this.wrangler(["logout"], present);
      loggedOut = worked && /Successfully logged out|Not logged in/.test(output);
    }
    await this.tell(outcome.step, { logged_out: loggedOut, ...(outcome.reason ? { reason: outcome.reason } : {}) });
    return loggedOut;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const service = new Service({ folder: process.env.RUNTIME_DIRECTORY });
  await (process.argv[2] === "logout" ? service.logOut() : service.run());
  // The logout begins when this program has ended, so nothing may keep it open
  process.exit(0);
}
