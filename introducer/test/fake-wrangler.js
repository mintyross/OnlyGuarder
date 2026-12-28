// Writes a program that acts as Wrangler and notes how it was called. Nothing is sent to Cloudflare.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

// results has what each command does, one for each call: "ok", "fail" or "nowhere" (a deploy without an address)
export function fakeWrangler(folder, results = {}, subdomain = "example") {
  const program = join(folder, "wrangler.mjs");
  const notes = join(folder, "notes");
  writeFileSync(program, `
    import { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs";
    import { join } from "node:path";
    const args = process.argv.slice(2);
    const notes = ${JSON.stringify(notes)};
    const home = process.env.XDG_CONFIG_HOME;
    const login = join(home, "login");
    const before = existsSync(notes) ? readFileSync(notes, "utf8").split("\\n").filter((line) => line && JSON.parse(line).args[0] === args[0]).length : 0;
    const result = (${JSON.stringify(results)}[args[0]] ?? [])[before] ?? "ok";
    appendFileSync(notes, JSON.stringify({ args, home, loggedIn: existsSync(login), variables: Object.keys(process.env) }) + "\\n");
    if (result === "fail") process.exit(1);
    if (args[0] === "login") writeFileSync(login, "a login");
    if (args[0] === "deploy") {
      const name = args[args.indexOf("--name") + 1];
      const targets = result === "nowhere" ? [] : ["https://" + name + ".${subdomain}.workers.dev"];
      appendFileSync(process.env.WRANGLER_OUTPUT_FILE_PATH, JSON.stringify({ type: "wrangler-session" }) + "\\n" + JSON.stringify({ type: "deploy", targets }) + "\\n");
    }
  `);
  const calls = () => (existsSync(notes) ? readFileSync(notes, "utf8").split("\n").filter(Boolean).map((line) => JSON.parse(line)) : []);
  return { program, calls };
}
