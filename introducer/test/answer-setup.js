// Runs the setup tool for the server's tests, with a program that acts as Wrangler:
//   node test/answer-setup.js FOLDER SERVER CODE
// It prints the commands that Wrangler was given.
import { setUp } from "../setup.js";
import { fakeWrangler } from "./fake-wrangler.js";

const [folder, ...answers] = process.argv.slice(2);
const { program, calls } = fakeWrangler(folder);
await setUp({
  program,
  say: () => {},
  ask: async (question) => {
    if (!answers.length) throw new Error(`no answer left for: ${question}`);
    return answers.shift();
  },
});
console.log(JSON.stringify(calls().map(({ args }) => args)));
