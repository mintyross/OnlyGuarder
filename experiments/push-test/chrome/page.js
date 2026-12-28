const byId = (id) => document.getElementById(id);
const say = (text) => { byId("state").textContent = text; };

async function post(path, value) {
  const answer = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(value) });
  if (!answer.ok) throw new Error(`the computer answered ${answer.status}`);
}

// How far this clock is ahead of the computer's clock, in milliseconds
async function clockAhead() {
  const before = Date.now();
  const computer = Number(await (await fetch("time", { cache: "no-store" })).text());
  return Math.round((before + Date.now()) / 2 - computer);
}

async function showAlerts() {
  const alerts = await allAlerts(), ahead = await clockAhead();
  const results = alerts.map((a) => ({ ...a, delayMs: a.receivedAt - a.sentAt - ahead }));
  byId("alerts").replaceChildren(...results.map((a) => {
    const line = document.createElement("li");
    line.textContent = `#${a.id}, sent ${new Date(a.sentAt).toLocaleTimeString("en-GB")}, `
      + `${(a.delayMs / 1000).toFixed(1)} s, page ${a.pageVisible ? "open" : "not visible"}`;
    return line;
  }));
  await post("results", { browser: navigator.userAgent, clockAheadMs: ahead, alerts: results });
}

async function subscribe() {
  if (await Notification.requestPermission() !== "granted") return say("Alerts are not allowed in Chrome");
  const registration = await navigator.serviceWorker.ready;
  const key = (await (await fetch("key", { cache: "no-store" })).text()).trim();
  const subscription = await registration.pushManager.getSubscription()
    || await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
  await post("subscription", subscription);
  say("Ready. Unplug the cable and lock the phone.");
}

async function end() {
  const registration = await navigator.serviceWorker.ready;
  await (await registration.pushManager.getSubscription())?.unsubscribe();
  await registration.unregister();
  await clearAlerts();
  byId("alerts").replaceChildren();
  byId("allow").disabled = byId("end").disabled = true;
  say("Ended. This device gets no more test alerts.");
}

const guarded = (action) => () => action().catch((error) => say(`Failed: ${error.message}`));

async function start() {
  if (!("serviceWorker" in navigator && "PushManager" in window && "Notification" in window)) {
    return say("This browser cannot receive alerts on this page");
  }
  await navigator.serviceWorker.register("sw.js");
  byId("allow").onclick = guarded(subscribe);
  byId("end").onclick = guarded(end);
  document.addEventListener("visibilitychange", guarded(async () => { if (!document.hidden) await showAlerts(); }));
  await showAlerts();
  if (Notification.permission === "granted") await subscribe();
  else say("Press Allow alerts");
}
guarded(start)();
