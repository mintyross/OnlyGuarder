// Two address helpers: different public ports for one local port mean a router that relays are needed for.
export const config = { iceServers: [{ urls: "stun:stun.cloudflare.com:3478" }, { urls: "stun:stun.l.google.com:19302" }] };
export const send = (name, value) => fetch("/box/" + name, { method: "POST", body: JSON.stringify(value) });
export async function take(name, seconds) {
  const end = performance.now() + seconds * 1000;
  while (performance.now() < end) {
    const answer = await fetch("/box/" + name);
    if (answer.status === 200) return answer.json();
  }
  throw new Error("nothing arrived: " + name);
}
export const watch = (pc) => {
  const started = performance.now(), seen = { errors: [] };
  pc.addEventListener("icecandidateerror", (e) => seen.errors.push(`${e.url.split(":")[1]} ${e.errorCode} ${e.errorText}`.replace(/\d+(\.\d+){3}/g, "(address)")));
  pc.addEventListener("icegatheringstatechange", () => (seen[pc.iceGatheringState + "Ms"] = Math.round(performance.now() - started)));
  return seen;
};
export const gathered = (pc) => new Promise((done) => {
  const check = () => pc.iceGatheringState === "complete" && done();
  pc.addEventListener("icegatheringstatechange", check); check(); setTimeout(done, 6000);
});
// Counts only, so that no address ends up in a log.
export function candidates(sdp) {
  const lines = [...sdp.matchAll(/a=candidate:\S+ \d (\w+) \d+ (\S+) (\d+) typ (\w+)(?: raddr \S+ rport (\d+))?/g)];
  const count = {}; const ports = {};
  for (const [, transport, address, port, type, base] of lines) {
    if (transport.toLowerCase() !== "udp") continue;
    const kind = type + (address.includes(":") ? "6" : "4"); count[kind] = (count[kind] || 0) + 1;
    if (kind === "srflx4") (ports[base] ||= new Set()).add(port);
  }
  return { ...count, publicPortsPerLocalPort: Math.max(0, ...Object.values(ports).map((p) => p.size)) };
}
