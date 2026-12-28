// Chrome starts this file when an alert arrives, also when the page is closed.
importScripts("store.js");

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("push", (event) => event.waitUntil(receive(event.data, Date.now())));

async function receive(data, receivedAt) {
  let alert;
  try { alert = data.json(); } catch { alert = { id: 0, sentAt: receivedAt, title: "Unreadable alert", text: "" }; }
  const seconds = ((receivedAt - alert.sentAt) / 1000).toFixed(1);
  // A failure in the log must not hide the notification
  await Promise.allSettled([
    self.registration.showNotification(alert.title, {
      body: `${alert.text} #${alert.id}, arrived after ${seconds} s`, vibrate: [300, 150, 300], timestamp: alert.sentAt }),
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((pages) => addAlert({
      id: alert.id, sentAt: alert.sentAt, receivedAt, pageVisible: pages.some((p) => p.visibilityState === "visible") })),
  ]).then((results) => { if (results[0].status === "rejected") throw results[0].reason; });
}

self.addEventListener("notificationclick", (event) => event.notification.close());
