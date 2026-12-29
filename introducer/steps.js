// What both ways to set up the introducer have in common: setup.js talks to a person in a terminal, and service.js to
// the home server, which shows everything in the viewer. Cloudflare's own tool, Wrangler, does the login and the upload.

import { spawn } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { existsSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export const FOLDER = fileURLToPath(new URL(".", import.meta.url));
export const WRANGLER = join(FOLDER, "node_modules", "wrangler", "bin", "wrangler.js");
export const PERMISSIONS = ["account:read", "workers_scripts:write"];

// Wrangler gets only these variables. Others could hold a login for a different account, or tell Wrangler
// that a program started it, and it would then choose the public name of the account without asking
const PASSED_ON = new Set([
  "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
  "HOMEDRIVE", "HOMEPATH", "USERNAME", "USER", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
  "PROGRAMFILES(X86)", "LANG", "TERM", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
]);

export function wranglerEnvironment(loginFolder, more = {}) {
  const passedOn = Object.entries(process.env).filter(([name]) => PASSED_ON.has(name.toUpperCase()));
  return {
    ...Object.fromEntries(passedOn),
    XDG_CONFIG_HOME: loginFolder,
    XDG_CACHE_HOME: loginFolder,
    WRANGLER_CACHE_DIR: join(loginFolder, "cache"),
    WRANGLER_LOG_PATH: join(loginFolder, "logs"),
    WRANGLER_OUTPUT_FILE_PATH: outputFile(loginFolder),
    WRANGLER_SEND_METRICS: "false",
    WRANGLER_SEND_ERROR_REPORTS: "false",
    WRANGLER_HIDE_BANNER: "true",
    WRANGLER_NO_SKILLS_UPDATE_PROMPTS: "true",
    CLOUDFLARE_AUTH_USE_KEYRING: "false",
    ...more,
  };
}

const outputFile = (loginFolder) => join(loginFolder, "output");

export function startWrangler(program, loginFolder, args, { stdio = "inherit", more, detached = false } = {}) {
  return spawn(process.execPath, [program, ...args], { cwd: FOLDER, env: wranglerEnvironment(loginFolder, more), stdio, detached });
}

// A refusal has the server's own words, and refused tells it from a server that cannot be reached
export async function post(server, path, body) {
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

export function isBegun({ public_key: publicKey, ticket } = {}) {
  return /^[A-Za-z0-9_-]{87}$/.test(publicKey) && typeof ticket === "string";
}

// The random part keeps strangers from finding the introducer
export const introducerName = (host) => host?.split(".")[0] ?? `introducer-${randomBytes(10).toString("hex")}`;

export function deployCommand(name, publicKey) {
  return [
    "deploy", "--config", join(FOLDER, "wrangler.jsonc"), "--name", name, "--var", `SERVER_PUBLIC_KEY:${publicKey}`,
    "--var", `BUILD:${buildOf(FOLDER)}`,
  ];
}

// A second upload must not find the report of the first one
export const forgetOutput = (loginFolder) => rmSync(outputFile(loginFolder), { force: true });

// The address of the uploaded introducer, from the file in which Wrangler reports its results
export function deployedHost(output, name) {
  const lines = output.split("\n").filter(Boolean).map((line) => JSON.parse(line));
  const targets = lines.filter(({ type }) => type === "deploy").at(-1)?.targets ?? [];
  const hosts = targets.map((target) => target.replace(/^https:\/\//, "").replace(/\/$/, ""));
  return hosts.find((host) => host.startsWith(`${name}.`) && host.endsWith(".workers.dev")) ?? null;
}

export function readDeployedHost(loginFolder, name) {
  const file = outputFile(loginFolder);
  return existsSync(file) ? deployedHost(readFileSync(file, "utf8"), name) : null;
}

// A short checksum of everything that is uploaded. The introducer reports it, and the home server compares it with its
// own copy (server/app/introducer_build.py). Line endings do not count, because a copy on Windows has different ones.
// Both are tested with server/tests/build_example.json
export function checksum(files) {
  const hash = createHash("sha256");
  for (const name of Object.keys(files).sort()) {
    const text = Buffer.from(files[name].replaceAll("\r\n", "\n"));
    hash.update(`${name}\n${text.length}\n`).update(text);
  }
  return hash.digest("hex").slice(0, 16);
}

export function buildOf(folder) {
  const names = ["wrangler.jsonc", ...["src", "page"].flatMap((part) => readdirSync(join(folder, part)).map((name) => `${part}/${name}`))];
  return checksum(Object.fromEntries(names.map((name) => [name, readFileSync(join(folder, name), "utf8")])));
}
