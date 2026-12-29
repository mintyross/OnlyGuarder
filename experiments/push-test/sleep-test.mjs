// Tries on a phone in deep sleep whether alerts arrive and whether the app can then reach the internet.
//   bash build.sh assembleDebug
//   node sleep-test.mjs <serial> [again]      again keeps the installed app and its address
// The phone stays on the cable. It must lie untouched with its screen off, and gets its normal state back at the end.
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const [serial, again] = process.argv.slice(2);
if (!serial) { console.error("node sleep-test.mjs <serial>"); process.exit(2); }
const here = import.meta.dirname, app = "dev.onlyguarder.pushtest", ALERTS = 3;
const apk = path.join(here, "app/build/outputs/apk/debug/app-debug.apk"), address = "subscription-app.json";
const adbFile = path.join(process.env.ANDROID_HOME || path.join(process.env.LOCALAPPDATA || "", "Android/Sdk"), "platform-tools", "adb");
const adb = (...args) => execFileSync(adbFile, ["-s", serial, ...args], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).replaceAll("\r", "");
const shell = (command) => adb("shell", `${command} 2>&1 || true`).trim();
const own = (file) => shell(`run-as ${app} cat files/${file}`);
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const say = (text) => console.log(`${new Date().toLocaleTimeString("en-GB")}  ${text}`);
async function until(check, tries, pause = 1000) {
  for (let i = 0; i < tries; i++) { const value = check(); if (value) return value; await wait(pause); }
  return null;
}
const isAwake = () => /mWakefulness=Awake/.test(shell("dumpsys power"));
const deepState = () => shell("dumpsys deviceidle get deep");
// An alert gives the app a short allowance to use the network. The list has the user ids that have one
const isAllowed = (uid) => new RegExp(`\\b(UID=)?${uid}\\b`).test(shell("dumpsys deviceidle tempwhitelist"));

let changed = false;
function restore() {
  if (!changed) return;
  changed = false;
  for (const command of ["dumpsys deviceidle unforce", "dumpsys battery reset", `am set-standby-bucket ${app} active`]) shell(command);
  say("The phone has its normal state back");
}
process.on("SIGINT", () => { restore(); process.exit(1); });

try {
  if (again !== "again") {
    adb("install", "-r", apk);
    shell(`pm grant ${app} android.permission.POST_NOTIFICATIONS`);
    const before = own("subscription.json");
    shell(`am start -S -n ${app}/.MainActivity --ez register true`);
    const target = await until(() => { const text = own("subscription.json"); return text.startsWith("{") && text !== before && text; }, 20);
    if (!target) throw new Error("the app got no address from Google");
    fs.writeFileSync(path.join(here, "data", address), target);
  }
  if (shell("dumpsys deviceidle whitelist").includes(app)) throw new Error("the app is exempt from battery saving, so the test would prove nothing");
  await wait(2000);
  shell("am start -a android.intent.action.MAIN -c android.intent.category.HOME");

  changed = true;
  shell("dumpsys battery unplug");
  shell(`am set-standby-bucket ${app} rare`);
  shell("input keyevent SLEEP");
  say("Waiting until the screen is off. The power button does it at once");
  // Some phones switch the screen on when the cable seems to be pulled, so it must stay off for a while
  let off = 0;
  if (!(await until(() => (off = isAwake() ? 0 : off + 1) >= 5, 600))) throw new Error("the screen stayed on for ten minutes");
  const old = own("log.txt").length;
  const uid = /uid:(\d+)/.exec(shell(`pm list packages -U ${app}`))[1];
  let good = 0;
  for (let i = 1; i <= ALERTS; i++) {
    if (isAwake()) throw new Error("the screen was switched on");
    shell("dumpsys deviceidle force-idle");
    if (deepState() !== "IDLE") throw new Error(`no deep sleep, but ${deepState()}`);
    // A left-over allowance would hide a refusal
    if (!(await until(() => !isAllowed(uid), 90))) throw new Error("the allowance of the last alert did not end");
    await wait(3000);
    if (deepState() !== "IDLE") throw new Error("the deep sleep ended by itself");
    const { stdout: sent, status } = spawnSync(process.execPath, [path.join(here, "send.mjs"), "send", "0", address], { encoding: "utf8" });
    if (status) throw new Error(`the alert was not sent: ${sent.trim()}`);
    const id = /#(\d+)/.exec(sent)[1];
    say(`Alert ${i} of ${ALERTS} sent: ${sent.trim()}`);
    const lines = () => own("log.txt").slice(old).split("\n").filter((line) => line.includes(`#${id} `));
    await until(() => lines().length >= 2, 30);
    for (const line of lines()) console.log(`          ${line.slice(21)}`);
    const text = lines().join("\n");
    if (/Received .*screen off/.test(text) && /answer 200 .*deep sleep true/.test(text)) good++;
    else console.log("          FAILED");
  }
  say(`${good} of ${ALERTS} alerts arrived in deep sleep and could be confirmed`);
  if (good < ALERTS) process.exitCode = 1;
} catch (error) {
  say(`Stopped: ${error.stderr || error.message}`);
  process.exitCode = 1;
} finally {
  restore();
}
