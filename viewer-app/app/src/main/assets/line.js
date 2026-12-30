// The invisible part of the app that holds the direct connections with the home. It passes on bytes that it cannot read,
// because the HTTPS inside them ends in the app itself. It loads nothing and shows nothing. LinePage.kt is the other side.
// Every string that carries bytes has one of them in each character.
const links = [];
const STUN = [{ urls: "stun:stun.cloudflare.com:3478" }];
const SEARCH_MS = 1000;
const REST_MS = 100;

function text(buffer) {
  const bytes = new Uint8Array(buffer);
  let all = "";
  for (let at = 0; at < bytes.length; at += 8192) all += String.fromCharCode.apply(null, bytes.subarray(at, at + 8192));
  return all;
}

async function offer(number) {
  const link = new RTCPeerConnection({ iceServers: STUN });
  const channel = link.createDataChannel(String(number));
  let wasOpen = false, isOver = false;
  const over = () => {
    if (isOver) return;
    isOver = true;
    link.close();
    Line.ended(number, wasOpen);
  };
  links[number] = { link, channel };
  channel.binaryType = "arraybuffer";
  channel.onmessage = ({ data }) => { if (typeof data !== "string") Line.take(text(data)); };
  channel.onopen = () => { wasOpen = true; Line.opened(number); };
  channel.onclose = over;
  link.onconnectionstatechange = () => { if (["failed", "closed"].includes(link.connectionState)) over(); };
  try {
    // The useful addresses are there at once. The end of the search can take many seconds
    const found = new Promise((done) => {
      link.onicecandidate = ({ candidate }) => {
        if (!candidate) done();
        else if (candidate.type === "srflx") setTimeout(done, REST_MS);
      };
      setTimeout(done, SEARCH_MS);
    });
    await link.setLocalDescription();
    await found;
    // Home takes only UDP, and the introducer passes on no long messages
    const lines = link.localDescription.sdp.split("\r\n").filter((line) => !/^a=candidate:\S+ \d+ tcp /i.test(line));
    Line.offered(number, lines.join("\r\n"));
  } catch (error) {
    over();
  }
}

function accept(number, sdp) {
  links[number].link.setRemoteDescription({ type: "answer", sdp }).catch(() => links[number].link.close());
}

function put(piece) {
  const open = links.filter(({ channel }) => channel.readyState === "open").map(({ channel }) => channel);
  if (!open.length) return;
  const bytes = Uint8Array.from(piece, (sign) => sign.charCodeAt(0));
  open.reduce((least, each) => (each.bufferedAmount < least.bufferedAmount ? each : least)).send(bytes);
}
