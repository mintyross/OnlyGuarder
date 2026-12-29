import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { setTimeout as wait } from "node:timers/promises";
import { REASONS, Service } from "../service.js";
import { buildOf, checksum, FOLDER } from "../steps.js";
import { fakeCloudflare, TEXTS } from "./fake-cloudflare.js";
import { connect, newKey, proof, startIntroducer } from "./helpers.js";

const { publicKey } = newKey();
const HOST = "introducer-0123456789abcdef0123.example.workers.dev";
const ONE = "1".repeat(32);
const TWO = "2".repeat(32);

// Plays the home server and the person in the viewer. answers has what is answered to each step, one after the other, and
// a function gets the request. Steps are noted once, and again only when they have changed
async function start(t, { host = null, answers = {}, replies, refuses = {} } = {}) {
  const [steps, finished] = [[], []];
  const server = createServer(async (request, response) => {
    const { ticket, ...body } = JSON.parse(Buffer.concat(await request.toArray()).toString());
    const send = (status, reply) => { response.writeHead(status, { "Content-Type": "application/json" }); response.end(JSON.stringify(reply)); };
    assert.equal(ticket, "a ticket");
    if (refuses[request.url]) return refuses[request.url] === "away" ? request.socket.destroy() : send(401, { detail: "This setup has ended." });
    if (request.url === "/outside/finish") { finished.push(body.host); return send(200, { ok: true }); }
    if (JSON.stringify(steps.at(-1)) !== JSON.stringify(body)) steps.push(body);
    const waiting = answers[body.step];
    return send(200, (Array.isArray(waiting) ? waiting.shift() : waiting) ?? {});
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const folder = await mkdtemp(join(tmpdir(), "service-test-"));
  t.after(async () => {
    server.closeAllConnections();
    server.close();
    await rm(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 50 });
  });
  writeFileSync(join(folder, "setup.json"), JSON.stringify({ server: `http://127.0.0.1:${server.address().port}`, ticket: "a ticket", public_key: publicKey, host }));
  const cloudflare = fakeCloudflare(folder, replies);
  const logged = [];
  const service = () => new Service({ folder, program: cloudflare.program, toldEveryMs: 20, serverAwayMs: 400, log: (text) => logged.push(text) });
  return { ...cloudflare, folder, steps, finished, refuses, logged, service };
}

async function runAll(t, options) {
  const all = await start(t, options);
  await all.service().run();
  const isOut = await all.service().logOut();
  return { ...all, isOut, commands: all.calls().map(({ args }) => args[0]), told: all.steps.map(({ step }) => step) };
}

const nameIn = ({ args }) => args[args.indexOf("--name") + 1];

test("a new home gets an introducer, and the person only approves the code", async (t) => {
  process.env.CLOUDFLARE_API_TOKEN = "of another account";
  t.after(() => { delete process.env.CLOUDFLARE_API_TOKEN; });
  const before = Math.floor(Date.now() / 1000);
  const { calls, commands, steps, told, finished, isOut, logged } = await runAll(t);
  assert.deepEqual(commands, ["login", "deployments", "deploy", "logout"]);
  assert.deepEqual(told, ["preparing", "code", "installing", "logging_out", "done"]);
  assert.deepEqual(calls()[0].args, ["login", "--device", "--browser=false", "--scopes", "account:read", "workers_scripts:write"]);
  assert.equal(steps[1].code, "AkharHH9");
  assert.ok(steps[1].ends_at >= before + 300 && steps[1].ends_at <= before + 330);
  assert.deepEqual(steps.at(-1), { step: "done", logged_out: true });
  assert.equal(isOut, true);

  const { args } = calls()[2];
  assert.match(nameIn(calls()[2]), /^introducer-[0-9a-f]{20}$/);
  assert.deepEqual(finished, [`${nameIn(calls()[2])}.example.workers.dev`]);
  assert.deepEqual(args.filter((_, index) => args[index - 1] === "--var"), [`SERVER_PUBLIC_KEY:${publicKey}`, `BUILD:${buildOf(FOLDER)}`]);
  for (const { variables } of calls()) assert.ok(!variables.includes("CLOUDFLARE_API_TOKEN"));
  // The code belongs to the person in the viewer and not into the log
  assert.doesNotMatch(logged.join("\n"), /AkharHH9/);
});

test("the present introducer is updated at its address", async (t) => {
  const { calls, finished, told } = await runAll(t, { host: HOST, replies: { deployments: [{ text: "{}" }] } });
  assert.equal(nameIn(calls()[1]), HOST.split(".")[0]);
  assert.equal(nameIn(calls()[2]), HOST.split(".")[0]);
  assert.deepEqual(finished, [HOST]);
  assert.ok(!told.includes("other_account"));
});

test("an expired or refused code can be renewed, and nothing else is asked for again", async (t) => {
  const login = [{ text: TEXTS.code + TEXTS.expired, fails: true }, { text: TEXTS.code + TEXTS.denied, fails: true }, { text: TEXTS.code, logsIn: true, waitMs: 150 }];
  const { commands, steps } = await runAll(t, { replies: { login }, answers: { code_ended: [{}, { again: true }, { again: "yes" }, { again: true }] } });
  assert.deepEqual(commands, ["login", "login", "login", "deployments", "deploy", "logout"]);
  assert.deepEqual(steps.filter(({ step }) => step === "code_ended"), [{ step: "code_ended", refused: false }, { step: "code_ended", refused: true }]);
  assert.equal(steps.at(-1).step, "done");
});

test("with several accounts, the one with the present introducer is found without a question", async (t) => {
  const many = { text: TEXTS.many([["First", ONE], ["Second", TWO]]), fails: true };
  const missing = { text: TEXTS.missing, fails: true };
  const { calls, told, finished } = await runAll(t, { host: HOST, replies: { deployments: [many, missing, { text: "{}" }] } });
  assert.deepEqual(calls().map(({ account }) => account), [null, null, ONE, TWO, TWO, null]);
  assert.ok(!told.includes("accounts") && !told.includes("other_account"));
  assert.deepEqual(finished, [HOST]);
});

test("a new home with several accounts is asked, and only a shown one can be chosen", async (t) => {
  const many = { text: TEXTS.many([["Fir\u202est` `", ONE], ["x".repeat(300), TWO]]), fails: true };
  const answers = { accounts: [{ account: 2 }, { account: -1 }, { account: "1" }, { account: ONE }, {}, { account: 1 }] };
  const { calls, steps, told } = await runAll(t, { answers, replies: { deployments: [many] } });
  assert.deepEqual(steps.find(({ step }) => step === "accounts").names, ["Fir st` `", "x".repeat(100)]);
  assert.equal(answers.accounts.length, 0);
  assert.equal(calls().find(({ args }) => args[0] === "deploy").account, TWO);
  assert.ok(!told.includes("other_account"));
});

test("an account without the present introducer gets a second one only after a question", async (t) => {
  const going = await runAll(t, { host: HOST, answers: { other_account: [{}, { go_on: 1 }, { go_on: true }] } });
  assert.deepEqual(going.commands, ["login", "deployments", "deploy", "logout"]);
  const stopping = await runAll(t, { host: HOST, answers: { other_account: [{}, { stop: true }] } });
  assert.deepEqual(stopping.commands, ["login", "deployments", "logout"]);
  assert.deepEqual(stopping.steps.at(-1), { step: "failed", logged_out: true, reason: "stopped" });
  assert.deepEqual(stopping.finished, []);
});

test("an account without a workers.dev name can get one meanwhile, and the introducer keeps its name", async (t) => {
  const { calls, told, finished } = await runAll(t, { replies: { deploy: [{ text: TEXTS.noName, fails: true }, {}] }, answers: { no_name: [{}, { again: true }] } });
  const uploads = calls().filter(({ args }) => args[0] === "deploy");
  assert.equal(uploads.length, 2);
  assert.equal(nameIn(uploads[0]), nameIn(uploads[1]));
  assert.deepEqual(told, ["preparing", "code", "installing", "no_name", "installing", "logging_out", "done"]);
  assert.equal(finished.length, 1);
});

test("every failure has its reason and ends with a logout", async (t) => {
  const failure = { text: "Something else [code: 10000]", fails: true };
  const cases = [
    [{ replies: { login: [failure] } }, "login", ["login", "logout"]],
    [{ replies: { deployments: [failure] } }, "account", ["login", "deployments", "logout"]],
    [{ replies: { deploy: [failure] } }, "upload", ["login", "deployments", "deploy", "logout"]],
    [{ replies: { deploy: [{ isNowhere: true }] } }, "upload", ["login", "deployments", "deploy", "logout"]],
    [{ refuses: { "/outside/finish": "refused" } }, "server", ["login", "deployments", "deploy", "logout"]],
  ];
  await Promise.all(cases.map(async ([options, reason, expected]) => {
    const { commands, steps, finished } = await runAll(t, options);
    assert.deepEqual(commands, expected, reason);
    assert.deepEqual(steps.at(-1), { step: "failed", logged_out: true, reason });
    assert.deepEqual(finished, []);
    assert.ok(REASONS.includes(reason));
  }));
});

test("a stop works in every step and ends Wrangler with all its processes", async (t) => {
  const slow = { waitMs: 1500 };
  const many = { text: TEXTS.many([["First", ONE], ["Second", TWO]]), fails: true };
  const cases = [
    ["code", { replies: { login: [{ text: TEXTS.code, ...slow, logsIn: true }] } }, "login"],
    ["code_ended", { replies: { login: [{ text: TEXTS.expired, fails: true }] } }],
    ["installing", { replies: { deployments: [{ ...slow }] } }, "deployments"],
    ["accounts", { replies: { deployments: [many] } }],
    ["other_account", { host: HOST }],
    ["no_name", { replies: { deploy: [{ text: TEXTS.noName, fails: true }] } }],
  ];
  await Promise.all(cases.map(async ([step, options, running]) => {
    const all = await start(t, { ...options, answers: { [step]: { stop: true } } });
    await all.service().run();
    assert.equal(all.steps.at(-1).step, step);
    assert.deepEqual(JSON.parse(readFileSync(join(all.folder, "outcome.json"))), { step: "failed", reason: "stopped" });
    // The second process of Wrangler would end its work now. Windows cannot end both, and is only used for the tests
    if (running && process.platform !== "win32") { await wait(1800); assert.ok(!all.ended().includes(running), step); }
    await all.service().logOut();
    assert.equal(all.calls().at(-1).args[0], "logout");
    assert.equal(all.steps.at(-1).reason, "stopped");
  }));
});

test("a logout is tried again, and an unconfirmed one is told", async (t) => {
  const later = await runAll(t, { replies: { logout: [{ fails: true }, { text: TEXTS.loggedOut }] } });
  assert.deepEqual(later.steps.at(-1), { step: "done", logged_out: true });
  const never = await runAll(t, { replies: { logout: [{ text: "no answer", fails: true }] } });
  assert.deepEqual(never.steps.at(-1), { step: "done", logged_out: false });
  assert.equal(never.commands.filter((name) => name === "logout").length, 3);
  // An end without an error is no proof
  const silent = await runAll(t, { replies: { logout: [{ text: "something new" }] } });
  assert.equal(silent.steps.at(-1).logged_out, false);
});

test("without the server the setup ends, and the login too", async (t) => {
  for (const how of ["away", "refused"]) {
    // Both, because a quick computer can reach the last request before the server counts as away
    const all = await start(t, { refuses: { "/outside/progress": how, "/outside/finish": how } });
    await all.service().run();
    assert.deepEqual(all.finished, []);
    assert.equal(JSON.parse(readFileSync(join(all.folder, "outcome.json"))).reason, "server");
    assert.equal(await all.service().logOut(), true);
    assert.equal(all.calls().at(-1).args[0], "logout");
  }
});

test("a setup that was killed is told as interrupted", async (t) => {
  const all = await start(t);
  assert.equal(existsSync(join(all.folder, "outcome.json")), false);
  await all.service().logOut();
  assert.deepEqual(all.steps.at(-1), { step: "failed", logged_out: true, reason: "interrupted" });
});

test("the installed Wrangler still has the texts that the setup looks for", () => {
  const wrangler = readFileSync(join(FOLDER, "node_modules/wrangler/wrangler-dist/cli.js"), "utf8");
  for (const text of [
    "and enter the code:", "You have ${toHumanPeriod(maxDurationSeconds)} to approve this request.", "Device code expired before the request was approved", "Consent denied.",
    "More than one account available but unable to select one in non-interactive mode.", "`  \\`${redactAccountName ? \"(redacted)\" : account.name}\\`: \\`${account.id}\\``",
    "error.code === 10007 || error.code === 10090", "or register a workers.dev subdomain here:", "Successfully logged out.", "Not logged in, exiting...",
  ]) assert.ok(wrangler.includes(text), text);
});

test("the checksum of the code is the same as on the server, and line endings do not count", () => {
  const { files, checksum: expected } = JSON.parse(readFileSync(new URL("../../server/tests/build_example.json", import.meta.url), "utf8"));
  assert.equal(checksum(files), expected);
  assert.equal(checksum(Object.fromEntries(Object.entries(files).map(([name, text]) => [name, text.replaceAll("\n", "\r\n")]))), expected);
  assert.notEqual(checksum({ ...files, "src/new.js": "" }), expected);
  assert.match(buildOf(FOLDER), /^[0-9a-f]{16}$/);
});

test("the introducer reports its build", async (t) => {
  const home = newKey();
  const introducer = await startIntroducer(t, home.publicKey, { bindings: { BUILD: "0123456789abcdef" } });
  const connection = await connect(introducer, proof(introducer, home.privateKey));
  assert.deepEqual(await connection.next(), { type: "hello", version: 4, build: "0123456789abcdef" });
});
