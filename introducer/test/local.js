// Runs the real introducer for the server's tests:  node test/local.js PUBLIC_KEY FOLDER PORT
// It prints its address and ends when its input is closed.
import { startIntroducer } from "./helpers.js";

const [publicKey, folder, port] = process.argv.slice(2);
const ends = [];
const introducer = await startIntroducer({ after: (end) => ends.push(end) }, publicKey, { folder, port: Number(port) });
console.log(introducer.host);
for await (const _ of process.stdin);
for (const end of ends) await end();
