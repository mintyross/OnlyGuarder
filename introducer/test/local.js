// Runs the real introducer for the server's tests:  node test/local.js PUBLIC_KEY FOLDER PORT [ENTRY] [SENT]
// ENTRY is a file such as test/fast.js. With SENT, nothing goes to Google, and every message becomes a line of that file.
// It prints its address and ends when its input is closed.
import { appendFileSync } from "node:fs";
import { startIntroducer } from "./helpers.js";

const [publicKey, folder, port, entry, sent] = process.argv.slice(2);
const google = sent && (async (request) => {
  const body = Buffer.from(await request.arrayBuffer()).toString("base64url");
  appendFileSync(sent, `${JSON.stringify({ address: request.url, authorization: request.headers.get("Authorization"), body })}\n`);
  return new Response(null, { status: 201 });
});
const ends = [];
const introducer = await startIntroducer({ after: (end) => ends.push(end) }, publicKey, { folder, port: Number(port), entry, google });
console.log(introducer.host);
for await (const _ of process.stdin);
for (const end of ends) await end();
