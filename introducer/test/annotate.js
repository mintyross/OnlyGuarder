// Names every failed test as an annotation of GitHub, because the log there can be read only after a login
import { relative } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const escape = (text) => text.replaceAll("%", "%25").replaceAll("\r", "%0D").replaceAll("\n", "%0A");
const escapePart = (text) => escape(text).replaceAll(":", "%3A").replaceAll(",", "%2C");

export default async function* annotate(source) {
  for await (const { type, data } of source) {
    const error = data?.details?.error;
    // A file or a group only repeats that a test in it has failed
    if (type !== "test:fail" || error?.failureType === "subtestsFailed") continue;
    const reason = String(error?.cause?.message ?? error?.message ?? "no reason given").slice(0, 1000);
    const file = data.file ? relative(ROOT, data.file).replaceAll("\\", "/") : "";
    yield `\n::error file=${escapePart(file)},line=${data.line ?? 1},title=${escapePart(data.name)}::${escape(reason)}\n`;
  }
}
