// Sets up the introducer from a computer:  node introducer/setup.js
//
// It opens Cloudflare's login, asks for the address of the home server and for the code from Settings,
// Outside connection, puts the introducer into the Cloudflare account and tells the home server its address.
// Running it again updates the same introducer.
//
// Cloudflare's own tool, Wrangler, does the login and the upload. Its login is kept in a temporary folder
// and is ended and deleted at the end, also after an error. Nothing is written into the repository.

import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const FOLDER = fileURLToPath(new URL(".", import.meta.url));
const WRANGLER = join(FOLDER, "node_modules", "wrangler", "bin", "wrangler.js");
export const PERMISSIONS = ["account:read", "workers_scripts:write"];

// Wrangler gets only these variables. Others could hold a login for a different account, or tell Wrangler
// that a program started it, and it would then choose the public name of the account without asking
const PASSED_ON = new Set([
  "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
  "HOMEDRIVE", "HOMEPATH", "USERNAME", "USER", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
  "PROGRAMFILES(X86)", "LANG", "TERM", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
]);

export class Stopped extends Error {}

function wranglerEnvironment(loginFolder) {
  const passedOn = Object.entries(process.env).filter(([name]) => PASSED_ON.has(name.toUpperCase()));
  return {
    ...Object.fromEntries(passedOn),
    XDG_CONFIG_HOME: loginFolder,
    XDG_CACHE_HOME: loginFolder,
    WRANGLER_CACHE_DIR: join(loginFolder, "cache"),
    WRANGLER_LOG_PATH: join(loginFolder, "logs"),
    WRANGLER_OUTPUT_FILE_PATH: join(loginFolder, "output"),
    WRANGLER_SEND_METRICS: "false",
    WRANGLER_SEND_ERROR_REPORTS: "false",
    WRANGLER_HIDE_BANNER: "true",
    WRANGLER_NO_SKILLS_UPDATE_PROMPTS: "true",
    CLOUDFLARE_AUTH_USE_KEYRING: "false",
  };
}

function runWrangler(program, loginFolder, args) {
  const child = spawn(process.execPath, [program, ...args], {
    cwd: FOLDER,
    env: wranglerEnvironment(loginFolder),
    stdio: "inherit",
  });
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

// A refusal has the server's own words, and refused tells it from a server that cannot be reached
async function post(server, path, body) {
  let response;
  let reply;
  try {
    response = await fetch(`${server}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      redirect: "error",
      signal: AbortSignal.timeout(20_000),
    });
    reply = await response.json();
  } catch {
    throw new Error(`The home server does not answer at ${server}.`);
  }
  if (response.ok) return reply;
  const text = typeof reply.detail === "string" ? reply.detail : `The home server answered with error ${response.status}.`;
  throw Object.assign(new Error(text), { refused: true });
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
  say("\nStep 2 of 3: your home server. In the viewer, open Settings, Outside connection, and make a code.");
  let server = null;
  for (;;) {
    while (!server) {
      server = serverAddress(await ask("Address of the home server, as shown there: "));
      if (!server) say("This is not an address. It looks like http://192.168.1.50:8000");
    }
    const code = (await ask("Code: ")).trim();
    try {
      const { public_key: publicKey, ticket, host } = await post(server, "/outside/begin", { code });
      if (!/^[A-Za-z0-9_-]{87}$/.test(publicKey) || typeof ticket !== "string") {
        throw new Error("The home server gave an answer that this tool does not understand.");
      }
      return { server, publicKey, ticket, host };
    } catch (error) {
      say(error.message);
      if (!error.refused) server = null;
    }
  }
}

// The address of the uploaded introducer, from the file in which Wrangler reports its results
export function deployedHost(output, name) {
  const lines = output.split("\n").filter(Boolean).map((line) => JSON.parse(line));
  const targets = lines.filter(({ type }) => type === "deploy").at(-1)?.targets ?? [];
  const hosts = targets.map((target) => target.replace(/^https:\/\//, "").replace(/\/$/, ""));
  return hosts.find((host) => host.startsWith(`${name}.`) && host.endsWith(".workers.dev")) ?? null;
}

async function deploy(wrangler, loginFolder, { publicKey, host }, { say }) {
  // The random part keeps strangers from finding the introducer
  const present = host?.split(".")[0];
  const name = present ?? `introducer-${randomBytes(10).toString("hex")}`;
  say(present ? "\nStep 3 of 3: updating your introducer.\n" : "\nStep 3 of 3: creating your introducer.");
  if (!present) {
    say("A new Cloudflare account first asks for a workers.dev subdomain. Answer yes and type a neutral name.");
    say("It is part of a public address, so do not use your own name, your address or the name of this project.\n");
  }
  const uploaded = await wrangler([
    "deploy", "--config", join(FOLDER, "wrangler.jsonc"), "--name", name, "--var", `SERVER_PUBLIC_KEY:${publicKey}`,
  ]);
  if (!uploaded) throw new Error("The upload to Cloudflare did not work. The lines above show why. Start again with a new code.");
  const uploadedHost = deployedHost(readFileSync(join(loginFolder, "output"), "utf8"), name);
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
    say("\nDone. Settings, Outside connection, shows when the home server is connected. The first time can take a few minutes.");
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
