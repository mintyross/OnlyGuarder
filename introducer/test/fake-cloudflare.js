// Writes a program that acts as Wrangler without a terminal, for service.js. Nothing is sent to Cloudflare.
// The texts are those of Wrangler 4.177.0. service.test.js looks whether the installed version still has them.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

export const TEXTS = {
  code: "To authorize Wrangler, please visit:\n\n  https://dash.cloudflare.com/oauth2/device/verify\n\nand enter the code:\n\n  AkharHH9\n\nYou have 5 minutes to approve this request.\n",
  expired: "Device code expired before the request was approved. Please run `wrangler login --device` again to obtain a new code.",
  denied: "Consent denied. You must grant consent to Wrangler in order to login.",
  many: (accounts) => `More than one account available but unable to select one in non-interactive mode.\nAvailable accounts are (\`<name>\`: \`<account_id>\`):\n${accounts.map(([name, id]) => `  \`${name}\`: \`${id}\``).join("\n")}`,
  missing: "This Worker does not exist on your account. [code: 10007]",
  noName: "You can either deploy your worker to one or more routes by specifying them in your wrangler.jsonc file, or register a workers.dev subdomain here:\nhttps://dash.cloudflare.com/x/workers/onboarding",
  loggedOut: "Successfully logged out.",
  notLoggedIn: "Not logged in, exiting...",
};

// replies has what each command does, one for each call. The last one is repeated:
//   { text, fails, waitMs }   what it writes, whether it ends with an error, and how long it takes after writing
export function fakeCloudflare(folder, replies = {}) {
  const usual = {
    login: [{ text: TEXTS.code, waitMs: 150, logsIn: true }], deployments: [{ text: TEXTS.missing, fails: true }], deploy: [{}],
    logout: [{ text: TEXTS.loggedOut }], ...replies,
  };
  const [program, worker, notes] = ["wrangler.mjs", "worker.mjs", "notes"].map((name) => join(folder, name));
  // Like the real one, it starts a second process that does the work
  writeFileSync(program, `
    import { spawn } from "node:child_process";
    spawn(process.execPath, [${JSON.stringify(worker)}, ...process.argv.slice(2)], { stdio: "inherit" }).on("exit", (code) => process.exit(code ?? 1));
  `);
  writeFileSync(worker, `
    import { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs";
    import { join } from "node:path";
    const args = process.argv.slice(2);
    const notes = ${JSON.stringify(notes)};
    const login = join(process.env.XDG_CONFIG_HOME, "login");
    const before = existsSync(notes) ? readFileSync(notes, "utf8").split("\\n").filter((line) => line && JSON.parse(line).args?.[0] === args[0]).length : 0;
    const replies = ${JSON.stringify(usual)}[args[0]];
    const reply = replies[Math.min(before, replies.length - 1)];
    appendFileSync(notes, JSON.stringify({ args, account: process.env.CLOUDFLARE_ACCOUNT_ID ?? null, loggedIn: existsSync(login), variables: Object.keys(process.env) }) + "\\n");
    if (reply.text) (reply.fails ? process.stderr : process.stdout).write("\\u001b[31m" + reply.text + "\\u001b[0m\\n");
    await new Promise((resolve) => setTimeout(resolve, reply.waitMs ?? 0));
    if (reply.fails) process.exit(1);
    if (reply.logsIn) writeFileSync(login, "a login");
    if (args[0] === "deploy") {
      const name = args[args.indexOf("--name") + 1];
      const targets = reply.isNowhere ? [] : ["https://" + name + ".example.workers.dev"];
      appendFileSync(process.env.WRANGLER_OUTPUT_FILE_PATH, JSON.stringify({ type: "deploy", targets }) + "\\n");
    }
    appendFileSync(notes, JSON.stringify({ ended: args[0] }) + "\\n");
  `);
  const all = () => (existsSync(notes) ? readFileSync(notes, "utf8").split("\n").filter(Boolean).map((line) => JSON.parse(line)) : []);
  return { program, calls: () => all().filter(({ args }) => args), ended: () => all().filter(({ ended }) => ended).map(({ ended }) => ended) };
}
