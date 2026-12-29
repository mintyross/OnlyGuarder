import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { serverAddress, setUp } from "../setup.js";
import { buildOf, deployedHost, FOLDER, PERMISSIONS } from "../steps.js";
import { fakeWrangler } from "./fake-wrangler.js";
import { newKey } from "./helpers.js";

const { publicKey } = newKey();
const CODE = "ABCD-EFGH-JKMN-PQRS";

// Plays the home server. answers has other replies, one for each request to that path
async function startHome(t, { host = null, answers = {} } = {}) {
  const requests = [];
  const server = createServer(async (request, response) => {
    const body = JSON.parse(Buffer.concat(await request.toArray()).toString());
    requests.push([request.url, body]);
    const usual = request.url === "/outside/begin"
      ? body.code === CODE ? [200, { public_key: publicKey, ticket: "a ticket", host }] : [401, { detail: "This code is wrong." }]
      : [200, { ok: true }];
    const [status, reply] = answers[request.url]?.shift() ?? usual;
    if (status === null) return request.socket.destroy();
    response.writeHead(status, { "Content-Type": "application/json" });
    response.end(JSON.stringify(reply));
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => { server.closeAllConnections(); server.close(); });
  return { address: `http://127.0.0.1:${server.address().port}`, requests };
}

async function run(t, { home, replies, results, subdomain }) {
  const folder = await mkdtemp(join(tmpdir(), "setup-test-"));
  t.after(() => rm(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 50 }));
  const { program, calls } = fakeWrangler(folder, results, subdomain);
  const said = [];
  const left = [...(replies ?? [home.address, CODE])];
  let error = null;
  await setUp({
    program,
    say: (text) => said.push(text),
    ask: async (question) => {
      said.push(question);
      if (!left.length) throw new Error("Stopped.");
      return left.shift();
    },
  }).catch((reason) => { error = reason; });
  return { calls: calls(), said: said.join("\n"), error, left };
}

const commands = (calls) => calls.map(({ args }) => args[0]);

test("the setup logs in, uploads with the server's key, tells the server and logs out", async (t) => {
  const home = await startHome(t);
  process.env.CLOUDFLARE_API_TOKEN = "of another account";
  process.env.AI_AGENT = "an agent";
  t.after(() => { delete process.env.CLOUDFLARE_API_TOKEN; delete process.env.AI_AGENT; });
  const { calls, error, said } = await run(t, { home });
  assert.equal(error, null);
  assert.deepEqual(commands(calls), ["login", "deploy", "logout"]);
  assert.deepEqual(calls[0].args, ["login", "--scopes", "account:read", "workers_scripts:write"]);
  assert.deepEqual(PERMISSIONS, ["account:read", "workers_scripts:write"]);

  const { args } = calls[1];
  const name = args[args.indexOf("--name") + 1];
  assert.match(name, /^introducer-[0-9a-f]{20}$/);
  const variables = args.filter((_, index) => args[index - 1] === "--var");
  assert.deepEqual(variables, [`SERVER_PUBLIC_KEY:${publicKey}`, `BUILD:${buildOf(FOLDER)}`]);
  assert.deepEqual(home.requests, [
    ["/outside/begin", { code: CODE }],
    ["/outside/finish", { ticket: "a ticket", host: `${name}.example.workers.dev` }],
  ]);
  assert.match(said, /Done/);

  // The login lives in a folder of its own, which is gone, and Wrangler learns nothing from this terminal
  assert.deepEqual(calls.map(({ loggedIn }) => loggedIn), [false, true, true]);
  assert.equal(new Set(calls.map(({ home: folder }) => folder)).size, 1);
  assert.equal(existsSync(calls[0].home), false);
  for (const { variables } of calls) {
    assert.ok(!variables.includes("CLOUDFLARE_API_TOKEN") && !variables.includes("AI_AGENT"));
  }
});

test("every setup makes a new random name, and a repeated one keeps the present name", async (t) => {
  const nameOf = async (host, subdomain) => {
    const home = await startHome(t, { host });
    const { calls, said } = await run(t, { home, subdomain });
    const { args } = calls[1];
    return { name: args[args.indexOf("--name") + 1], saved: home.requests[1][1].host, said };
  };
  const [first, second] = [await nameOf(null), await nameOf(null)];
  assert.notEqual(first.name, second.name);

  const again = await nameOf(first.saved);
  assert.equal(again.saved, first.saved);
  assert.doesNotMatch(again.said, /different Cloudflare account/);
  const elsewhere = await nameOf(first.saved, "other");
  assert.equal(elsewhere.saved, `${first.name}.other.workers.dev`);
  assert.match(elsewhere.said, /different Cloudflare account/);
});

test("wrong answers are asked again", async (t) => {
  const home = await startHome(t);
  const { error, said, left } = await run(t, {
    home,
    results: { login: ["fail", "ok"] },
    replies: ["", "not an address", "http://127.0.0.1:1", CODE, home.address, "wrong", ` ${CODE} `],
  });
  assert.equal(error, null);
  assert.deepEqual(left, []);
  assert.match(said, /within two minutes/);
  assert.match(said, /This is not an address/);
  assert.match(said, /does not answer at http:\/\/127\.0\.0\.1:1/);
  assert.match(said, /This code is wrong/);
});

test("it logs out after every kind of failure", async (t) => {
  const cases = [
    [{ results: { login: ["fail"] }, replies: [] }, ["login", "logout"], /Stopped/, 0],
    [{ replies: ["http://127.0.0.1:1", CODE] }, ["login", "logout"], /Stopped/, 0],
    [{ results: { deploy: ["fail"] } }, ["login", "deploy", "logout"], /upload to Cloudflare did not work/, 1],
    [{ results: { deploy: ["nowhere"] } }, ["login", "deploy", "logout"], /no workers\.dev address/, 1],
  ];
  for (const [options, expected, message, requests] of cases) {
    const home = await startHome(t);
    const { calls, error } = await run(t, { home, ...options });
    assert.deepEqual(commands(calls), expected);
    assert.match(error.message, message);
    assert.equal(home.requests.length, requests);
    assert.equal(existsSync(calls[0].home), false);
  }
});

test("a server that is away for a moment is told again, and a refusal ends the setup", async (t) => {
  const away = await startHome(t, { answers: { "/outside/finish": [[null]] } });
  const told = await run(t, { home: away, replies: [away.address, CODE, ""] });
  assert.equal(told.error, null);
  assert.equal(away.requests.length, 3);

  const refusing = await startHome(t, { answers: { "/outside/finish": [[401, { detail: "This setup has ended." }]] } });
  const refused = await run(t, { home: refusing });
  assert.match(refused.said, /This setup has ended/);
  assert.match(refused.error.message, /does not know its address/);
  assert.equal(commands(refused.calls).at(-1), "logout");
});

test("a logout that fails is told", async (t) => {
  const home = await startHome(t);
  const { said, calls } = await run(t, { home, results: { logout: ["fail"] } });
  assert.match(said, /could not confirm the logout/);
  assert.equal(existsSync(calls[0].home), false);
});

test("addresses are read the way people type them", () => {
  assert.equal(serverAddress(" 192.168.1.50:8000 "), "http://192.168.1.50:8000");
  assert.equal(serverAddress("http://192.168.1.50:8000/#/settings/outside"), "http://192.168.1.50:8000");
  assert.equal(serverAddress("https://home.example"), "https://home.example");
  for (const wrong of ["", "ftp://192.168.1.50", "http://", "http://a@b"]) assert.equal(serverAddress(wrong), null);
});

test("only the address of this upload is taken from Wrangler's report", () => {
  const line = (targets) => JSON.stringify({ type: "deploy", targets });
  assert.equal(deployedHost(line(["https://a.example.workers.dev"]), "a"), "a.example.workers.dev");
  assert.equal(deployedHost(line(["https://b.example.workers.dev", "schedule: x"]), "a"), null);
  assert.equal(deployedHost(line(["https://a.example.com"]), "a"), null);
  assert.equal(deployedHost(JSON.stringify({ type: "deploy" }), "a"), null);
  assert.equal(deployedHost("", "a"), null);
});
