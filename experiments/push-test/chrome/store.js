// Keeps the received alerts on the phone, because the cable is unplugged while they arrive.
function withStore(mode, action) {
  return new Promise((resolve, reject) => {
    const opening = indexedDB.open("push-test", 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore("alerts", { autoIncrement: true });
    opening.onerror = () => reject(opening.error);
    opening.onsuccess = () => {
      const change = opening.result.transaction("alerts", mode);
      const request = action(change.objectStore("alerts"));
      change.oncomplete = () => { opening.result.close(); resolve(request.result); };
      change.onabort = () => { opening.result.close(); reject(change.error); };
    };
  });
}
const addAlert = (alert) => withStore("readwrite", (store) => store.add(alert));
const allAlerts = () => withStore("readonly", (store) => store.getAll());
const clearAlerts = () => withStore("readwrite", (store) => store.clear());
