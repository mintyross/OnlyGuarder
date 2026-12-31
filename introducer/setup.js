// Sets up the introducer from a computer:  node introducer/setup.js
//
// It opens Cloudflare's login, asks for the address of the home server and for the code from Settings,
// Remote access, puts the introducer into the Cloudflare account and tells the home server its address.
// Running it again updates the same introducer.
//
// Cloudflare's own tool, Wrangler, does the login and the upload. Its login is kept in a temporary folder
// and is ended and deleted at the end, also after an error. Nothing is written into the repository.

import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline/promises";
import { pathToFileURL } from "node:url";
import {
  deployCommand, FOLDER, introducerName, isBegun, PERMISSIONS, post, readDeployedHost, startWrangler, WRANGLER, wranglerEnvironment,
} from "./steps.js";

export class Stopped extends Error {}

function runWrangler(program, loginFolder, args) {
  const child = startWrangler(program, loginFolder, args);
  return new Promise((resolve, reject) => {
    child.on("error", reject);
    child.on("exit", (code) => resolve(code === 0));
  });
}

export function serverAddress(text) {
  const typed = text.trim();
  try {
    const { protocol, origin, username } = new URL(/^[a-z]+:\/\//i.test(typed) ? typed : `http://${typed}`);
    return ["http:", "https:"].includes(protocol) && !username ? origin : null;
  } catch {
    return null;
  }
}

async function logIn(wrangler, { ask, say }) {
  say("\nStep 1 of 3: Cloudflare. Your browser opens a page of Cloudflare.");
  say(`Check that it asks only for these permissions, then approve them: ${PERMISSIONS.join(", ")}`);
  say("(Wrangler also asks to stay logged in. This tool ends that login when it finishes.)\n");
  while (!(await wrangler(["login", "--scopes", ...PERMISSIONS]))) {
    say("\nThe login did not work. It has to be approved within two minutes, so log in to Cloudflare in your browser first.");
    await ask("Press Enter to try again, or Ctrl+C to stop. ");
  }
}

async function begin({ ask, say }) {
  say("\nStep 2 of 3: your home server. In the viewer, open Settings, Remote access, Set up from a computer, and make a code.");
  let server = null;
  for (;;) {
    while (!server) {
      server = serverAddress(await ask("Address of the home server, as shown there: "));
      if (!server) say("This is not an address. It looks like http://192.168.1.50:8000");
    }
    const code = (await ask("Code: ")).trim();
    try {
      const begun = await post(server, "/outside/begin", { code });
      if (!isBegun(begun)) throw new Error("The home server gave an answer that this tool does not understand.");
      return { server, publicKey: begun.public_key, ticket: begun.ticket, host: begun.host };
    } catch (error) {
      say(error.message);
      if (!error.refused) server = null;
    }
  }
}

async function deploy(wrangler, loginFolder, { publicKey, host }, { say }) {
  const name = introducerName(host);
  say(host ? "\nStep 3 of 3: updating your introducer.\n" : "\nStep 3 of 3: creating your introducer.");
  if (!host) {
    say("A new Cloudflare account first asks for a workers.dev subdomain. Answer yes and type a neutral name.");
    say("It is part of a public address, so do not use your own name, your address or the name of this project.\n");
  }
  const uploaded = await wrangler(deployCommand(name, publicKey));
  if (!uploaded) throw new Error("The upload to Cloudflare did not work. The lines above show why. Start again with a new code.");
  const uploadedHost = readDeployedHost(loginFolder, name);
  if (!uploadedHost) {
    throw new Error(`The introducer "${name}" was uploaded, but it has no workers.dev address. Delete it at Cloudflare and start again.`);
  }
  if (host && uploadedHost !== host) {
    say("\nThis is a different Cloudflare account than last time. The old introducer stays in the old account until you delete it there.");
  }
  return uploadedHost;
}

async function finish({ server, ticket }, host, { ask, say }) {
  for (;;) {
    try {
      await post(server, "/outside/finish", { ticket, host });
      return;
    } catch (error) {
      say(`\n${error.message}`);
      if (error.refused) {
        throw new Error("The introducer is at Cloudflare, but the home server does not know its address. Delete it there and start again.");
      }
      await ask("Press Enter to tell the home server again, or Ctrl+C to stop. ");
    }
  }
}

// ask and say talk to the person. Tests answer in their place and use a program that acts as Wrangler
export async function setUp({ ask, say, program = WRANGLER }) {
  const loginFolder = mkdtempSync(join(tmpdir(), "introducer-setup-"));
  const removeLogin = () => rmSync(loginFolder, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  const wrangler = (args) => runWrangler(program, loginFolder, args);
  // A closed window leaves only seconds, so the login is ended without waiting for anything else
  const windowClosed = () => {
    spawnSync(process.execPath, [program, "logout"], { cwd: FOLDER, env: wranglerEnvironment(loginFolder), timeout: 4000 });
    removeLogin();
    process.exit(1);
  };
  // Ctrl+C also reaches Wrangler, which stops. This tool goes on to the logout below
  const interrupted = () => {};
  process.on("SIGHUP", windowClosed);
  process.on("SIGTERM", windowClosed);
  process.on("SIGINT", interrupted);
  try {
    await logIn(wrangler, { ask, say });
    const setup = await begin({ ask, say });
    const host = await deploy(wrangler, loginFolder, setup, { say });
    await finish(setup, host, { ask, say });
    say("\nDone. Settings, Remote access, shows when the home server is connected. The first time can take a few minutes.");
  } finally {
    say("\nLogging out of Cloudflare.");
    const loggedOut = await wrangler(["logout"]).catch(() => false);
    removeLogin();
    if (!loggedOut) say("Wrangler could not confirm the logout. You can remove its access in your Cloudflare profile.");
    process.off("SIGHUP", windowClosed);
    process.off("SIGTERM", windowClosed);
    process.off("SIGINT", interrupted);
  }
}

async function askInTerminal(question) {
  // Closed after every answer, because Wrangler asks its own questions in the same terminal
  const terminal = createInterface({ input: process.stdin, output: process.stdout });
  const stop = new AbortController();
  terminal.on("SIGINT", () => stop.abort());
  terminal.on("close", () => stop.abort());
  try {
    return await terminal.question(question, { signal: stop.signal });
  } catch {
    throw new Stopped("Stopped.");
  } finally {
    terminal.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (!existsSync(WRANGLER)) {
    console.error("Cloudflare's tool is missing. Install it first with:  npm ci --prefix introducer");
    process.exitCode = 1;
  } else {
    await setUp({ ask: askInTerminal, say: console.log }).catch((error) => {
      console.error(`\n${error.message}`);
      process.exitCode = 1;
    });
  }
}
