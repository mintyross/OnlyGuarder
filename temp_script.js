
const SETTINGS_SECTIONS = { storage: "Storage and alerts", cameras: "Cameras and rooms", accounts: "Accounts and groups", server: "Server" };
const LAYOUT_POLL_MS = 10000;
const DASHBOARD_POLL_MS = 10000;
const SNAPSHOT_POLL_MS = 2000;
const SESSION_TICK_MS = 10000;
const SESSION_PROMPT_MS = 30 * 60 * 1000;   // the extend prompt appears in the last 30 minutes only
const SENSITIVITY_LABELS = { low: "Low", medium: "Medium", high: "High", maximum: "Maximum" };
const RESOLUTION_LABELS = { "": "Keep the current size", SD: "480p", HD: "720p", FULL_HD: "1080p" };
const PRE_ROLL_S = 2;

const $ = (id) => document.getElementById(id);
const view = $("view");
const statusLine = $("status");

let me = null;               // { username, is_admin } once logged in
let sessionEndsAt = 0;       // milliseconds
let layout = null;
let layoutKey = "";
let lastMotionKey = "";
let cameraTab = "events";    // the list last open on a camera page
let controlNote = null;      // { guard, text } shown in the controls after a change
let updateTimer = null;      // polls a running server update while its page is open
let dashboardTimer = null;   // polls stats and notifications while the dashboard is open
let dashboardRefresh = null; // set while the dashboard is the open page
let eventsRefresh = null;    // set while the events view is open
let snapshotPollMs = Number(localStorage.getItem("snapshotPollMs") || "2000");
let snapshotTimer = null;
function setSnapshotPollMs(ms) {
  snapshotPollMs = ms;
  try { localStorage.setItem("snapshotPollMs", String(ms)); } catch (e) {}
  if (snapshotTimer) clearInterval(snapshotTimer);
  snapshotTimer = setInterval(() => { if (me) refreshSnapshots(); }, snapshotPollMs);
}
let notificationsData = { items: [], unread: 0 };
let renderToken = 0;
let eventMode = localStorage.getItem("eventMode") || "details";

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function svgEl(tag, attrs) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, String(value));
  return node;
}

function button(text, className, onClick) {
  const node = el("button", className || "", text);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function option(value, text) {
  const node = el("option", "", text);
  node.value = value;
  return node;
}

function setStatus(text, isAlert = false) {
  statusLine.textContent = text;
  statusLine.className = isAlert ? "status alert" : "status";
}

async function api(method, path, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  let data = {};
  try { data = await response.json(); } catch (error) { /* empty reply */ }
  if (!response.ok) {
    const failure = new Error(typeof data.detail === "string" ? data.detail : `Request failed (${response.status})`);
    failure.status = response.status;
    throw failure;
  }
  return data;
}

function isAdmin() {
  return Boolean(me && me.is_admin);
}

function camera(guard) {
  return layout ? layout.cameras.find((c) => c.guard_id === guard) || null : null;
}

function roomById(id) {
  return layout ? layout.rooms.find((r) => r.id === id) || null : null;
}

function camerasOfRoom(roomId) {
  return layout ? layout.cameras.filter((c) => c.room_id === roomId) : [];
}

function nameOf(cam) {
  return cam.label || cam.guard_id;
}

function roomNameOf(cam) {
  const room = cam.room_id === null ? null : roomById(cam.room_id);
  return room ? room.name : "No room";
}

function sensitivityOf(cam) {
  return SENSITIVITY_LABELS[cam.motion_sensitivity] || "Medium";
}

function timeText(seconds) {
  return new Date(seconds * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "medium" });
}

function durationText(seconds) {
  const total = Math.max(1, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return minutes ? `${minutes} min ${rest} s` : `${rest} s`;
}

function sinceText(epoch, nowSeconds = Date.now() / 1000) {
  if (!epoch) return "Never";
  const elapsed = Math.max(0, Math.round(nowSeconds - epoch));
  if (elapsed < 60) return "Just now";
  const minutes = Math.floor(elapsed / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} d ago`;
}

function sizeText(bytes) {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(2)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.round(bytes / 1000)} kB`;
}

// Notifications: the bell in the top bar, its panel, and the dashboard column

function notifRow(item) {
  const row = el("button", "notif-row");
  row.type = "button";
  const head = el("div", "head");
  head.append(el("span", "kind", item.muted ? `${item.kind} · muted` : item.kind), el("span", "", item.title));
  row.append(
    el("div", "when", sinceText(item.created_at)),
    head,
    el("div", "body", item.message),
  );
  row.addEventListener("click", async () => {
    hideNotifPanel();
    try {
      await api("POST", "/notifications/seen", { up_to_id: item.id });
      await refreshNotifications();
    } catch (error) {
      setStatus(error.message, true);
    }
    openNotification(item);
  });
  return row;
}

async function openNotification(item) {
  if (item.kind !== "motion" || !item.ref_id) {
    location.hash = `#/camera/${encodeURIComponent(item.guard_id)}`;
    return;
  }
  const cam = camera(item.guard_id) || { guard_id: item.guard_id, label: "", room_id: null };
  try {
    const found = await loadIncidents([cam], {
      camera: item.guard_id,
      from: item.created_at - 1800,
      to: item.created_at + 60,
    });
    const match = found.find((entry) => entry.incident.id === item.ref_id)
      || found.find((entry) => entry.incident.started_at <= item.created_at + 2 && entry.incident.ended_at >= item.created_at - 120)
      || found[0];
    if (!match) {
      setStatus("No incident matches this notification.", true);
      return;
    }
    const segment = segmentFor(match);
    if (!segment) {
      createPlayer().message(`No footage covers this incident from ${nameOf(cam)}. It may have been removed.`);
      return;
    }
    const offset = Math.max(0, match.incident.started_at - segment.started_at - PRE_ROLL_S);
    createPlayer().playIncident(cam.guard_id, match.incident, segment, offset,
      `${item.title} · ${timeText(match.incident.started_at)}`, match.segments);
  } catch (error) {
    setStatus(error.message, true);
  }
}

function hideNotifPanel() {
  $("notif-panel").hidden = true;
}

function renderNotifPanel() {
  const panel = $("notif-panel");
  panel.textContent = "";
  const head = el("div", "panel-head");
  head.append(el("h2", "", "Notifications"), el("span", "muted", `${notificationsData.unread} unread`));
  panel.append(head);
  if (notificationsData.items.length === 0) {
    panel.append(el("p", "muted", "No notifications yet."));
    return;
  }
  for (const item of notificationsData.items.slice(0, 40)) panel.append(notifRow(item));
}

async function refreshNotifications(markSeen = false) {
  try {
    const data = await api("GET", "/notifications?limit=100");
    notificationsData = data;
    const count = $("bell-count");
    count.textContent = data.unread > 9 ? "9+" : String(data.unread);
    count.hidden = data.unread === 0;
    if (!$("notif-panel").hidden) renderNotifPanel();
    const column = $("dashboard-notifs");
    if (column) {
      column.textContent = "";
      if (data.items.length === 0) column.append(el("p", "muted", "No notifications yet."));
      else for (const item of data.items.slice(0, 20)) column.append(notifRow(item));
    }
    if (markSeen && data.items.length > 0 && data.unread > 0) {
      await api("POST", "/notifications/seen", { up_to_id: data.items[0].id });
      notificationsData.unread = 0;
      count.hidden = true;
      if (!$("notif-panel").hidden) renderNotifPanel();
    }
  } catch (error) {
    if (error.status === 401) showLogin("Your session ended. Log in again.");
  }
}

$("bell").addEventListener("click", async (event) => {
  event.stopPropagation();
  const panel = $("notif-panel");
  const opening = panel.hidden;
  panel.hidden = !opening;
  if (opening) await refreshNotifications(true);
});

document.addEventListener("click", (event) => {
  const panel = $("notif-panel");
  if (panel.hidden) return;
  if (!panel.contains(event.target) && !$("bell").contains(event.target)) hideNotifPanel();
});

function snapshotUrl(guard) {
  return `/guards/${encodeURIComponent(guard)}/snapshot?t=${Date.now()}`;
}

function refreshSnapshots() {
  // Only pictures on the open page are refreshed, so no camera is polled for a page nobody is looking at
  for (const img of view.querySelectorAll("img[data-guard]")) {
    if (img.dataset.busy === "1") continue;
    img.dataset.busy = "1";
    img.src = snapshotUrl(img.dataset.guard);
  }
}

function isOnline(cam) {
  return Boolean(cam.online);
}

// Camera pictures

function snapshotNode(cam, alt) {
  if (cam.snapshot_at === null) {
    return el("div", "empty", "Waiting for the first picture from this camera.");
  }
  const img = el("img");
  img.alt = alt;
  img.dataset.guard = cam.guard_id;
  img.dataset.busy = "1";
  img.onload = () => { img.dataset.busy = "0"; };
  img.onerror = () => { img.dataset.busy = "0"; };
  img.src = snapshotUrl(cam.guard_id);
  return img;
}

// A room's general view that is offline borrows the picture of another online camera of the room
function tilePicture(cam) {
  if (cam.removed) return { shown: null, note: "This camera was removed. Its recorded footage remains." };
  if (isOnline(cam)) return { shown: cam, note: null };
  if (!cam.general_view || cam.room_id === null) return { shown: null, note: "This camera is offline." };
  const other = camerasOfRoom(cam.room_id).find((c) => isOnline(c)) || null;
  if (!other) return { shown: null, note: "No camera of this room is online right now." };
  return { shown: other, note: `The general view is offline, showing ${nameOf(other)}.` };
}

function cameraCard(cam) {
  const card = el("a", "card camera-card");
  card.href = `#/camera/${encodeURIComponent(cam.guard_id)}`;
  const picture = tilePicture(cam);
  const box = el("div", "preview");
  box.append(picture.shown
    ? snapshotNode(picture.shown, `${nameOf(picture.shown)} picture`)
    : el("div", "empty", picture.note));
  const badgeClass = cam.removed ? "badge" : (isOnline(cam) ? "badge live" : "badge");
  const badgeLabel = cam.removed ? "Removed" : (isOnline(cam) ? "Live" : "Offline");
  box.append(el("span", badgeClass, badgeLabel));
  const body = el("div", "card-body");
  body.append(el("strong", "", nameOf(cam)), el("span", "", cam.removed ? "Removed camera" : `${sensitivityOf(cam)} sensitivity`));
  if (picture.shown && picture.note) body.append(el("span", "warn", picture.note));
  card.append(box, body);
  return card;
}

function renderCameras(query = new URLSearchParams()) {
  view.append(el("h1", "page-title", "Cameras"));
  const offlineFirst = query.get("offline") === "1";
  const active = layout.cameras.filter((c) => !c.removed);
  const removed = layout.cameras.filter((c) => c.removed);
  const order = (list) => offlineFirst
    ? list.slice().sort((a, b) => Number(isOnline(a)) - Number(isOnline(b)))
    : list;
  const sections = layout.rooms.map((room) => ({ room, title: room.name, cameras: order(active.filter((c) => c.room_id === room.id)) }));
  const loose = active.filter((c) => c.room_id === null || roomById(c.room_id) === null);
  if (loose.length > 0) sections.push({ room: null, title: "Not in a room", cameras: loose });
  if (removed.length > 0) sections.push({ room: null, title: "Removed cameras", cameras: removed });
  if (sections.length === 0) {
    view.append(el("p", "muted", isAdmin()
      ? "No cameras yet. Pair a phone in Settings, under Cameras and rooms."
      : "No cameras are shared with your account yet."));
    return;
  }
  for (const section of sections) {
    const head = el("div", "section-head");
    head.append(el("h2", "", section.title));
    if (section.room && section.cameras.length > 0) {
      const events = el("a", "", "Room events");
      events.href = `#/events?room=${section.room.id}`;
      head.append(events);
    }
    view.append(head);
    if (section.cameras.length === 0) {
      view.append(el("p", "muted", "No cameras in this room yet."));
      continue;
    }
    const grid = el("div", "grid");
    // The general view of a room comes first unless offline cameras were requested first
    const sorted = offlineFirst
      ? section.cameras
      : section.cameras.slice().sort((a, b) => Number(b.general_view) - Number(a.general_view));
    for (const cam of sorted) grid.append(cameraCard(cam));
    view.append(grid);
  }
}

// Motion events and footage

// One footage player for the whole page. It pops up over the page and is closed with its button, a click outside it or Escape
let footagePlayer = null;

function createPlayer() {
  if (footagePlayer) return footagePlayer;
  const backdrop = el("div", "modal-backdrop");
  backdrop.hidden = true;
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  const caption = el("div", "caption", "");
  const video = el("video");
  video.controls = true;
  video.preload = "metadata";
  const actions = el("div", "row");
  const hide = () => {
    video.pause();
    video.onerror = null;
    video.onloadedmetadata = null;
    video.removeAttribute("src");
    video.load();
    actions.textContent = "";
    backdrop.hidden = true;
  };
  head.append(caption, button("Close", "secondary small", () => hide()));
  box.append(head, video, actions);
  backdrop.append(box);
  document.body.append(backdrop);
  backdrop.addEventListener("click", (event) => {
    if (event.target === backdrop) hide();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !backdrop.hidden) hide();
  });

  const attachDelete = (guard, segment) => {
    if (!isAdmin() || !segment) return;
    actions.append(button("Delete this footage", "danger small", async () => {
      if (!confirm("Delete this footage for good? It cannot be undone.")) return;
      try {
        await api("DELETE", `/admin/guards/${encodeURIComponent(guard)}/segments/${segment.id}`);
        video.removeAttribute("src");
        video.load();
        caption.textContent = "The footage was deleted.";
        actions.textContent = "";
      } catch (error) {
        setStatus(error.message, true);
      }
    }));
  };

  const attachKeep = (guard, from, to) => {
    if (!isAdmin()) return;
    const keep = button("Keep", "secondary small", async () => {
      try {
        await api("PUT", `/admin/guards/${encodeURIComponent(guard)}/protect`, { from, to, protected: true });
        keep.disabled = true;
        keep.textContent = "Kept";
        setStatus("This footage is kept. The storage limit will not remove it.");
      } catch (error) {
        setStatus(error.message, true);
      }
    });
    actions.append(keep);
  };

  const downloadSegments = (guard, segments) => {
    segments.forEach((segment, index) => {
      setTimeout(() => {
        const link = el("a");
        link.href = `/guards/${encodeURIComponent(guard)}/segments/${segment.id}/video?download=1`;
        document.body.append(link);
        link.click();
        link.remove();
      }, index * 250);
    });
  };

  footagePlayer = {
    play(guard, segment, offsetSeconds, text) {
      video.onerror = null;
      video.onloadedmetadata = () => {
        if (offsetSeconds > 0) video.currentTime = offsetSeconds;
      };
      video.src = `/guards/${encodeURIComponent(guard)}/segments/${segment.id}/video`;
      caption.textContent = text;
      actions.textContent = "";
      actions.append(button("Open in timeline", "secondary small", () => {
        hide();
        location.hash = `#/camera/${encodeURIComponent(guard)}?t=${Math.floor(segment.started_at + offsetSeconds)}`;
      }));
      actions.append(button("Download", "secondary small", () => downloadSegments(guard, [segment])));
      attachKeep(guard, segment.started_at, segment.ended_at);
      attachDelete(guard, segment);
      backdrop.hidden = false;
    },
    playIncident(guard, incident, fallbackSegment, fallbackOffset, text, coveringSegments = null) {
      const clipQuery = incident.event_count > 1 ? `?to=${encodeURIComponent(incident.ended_at)}` : "";
      video.onloadedmetadata = null;
      video.onerror = () => {
        video.onerror = null;
        if (!fallbackSegment) return;
        video.onloadedmetadata = () => {
          if (fallbackOffset > 0) video.currentTime = fallbackOffset;
        };
        video.src = `/guards/${encodeURIComponent(guard)}/segments/${fallbackSegment.id}/video`;
      };
      video.src = `/guards/${encodeURIComponent(guard)}/events/${incident.id}/video${clipQuery}`;
      caption.textContent = text;
      actions.textContent = "";
      actions.append(button("Open in timeline", "secondary small", () => {
        hide();
        location.hash = `#/camera/${encodeURIComponent(guard)}?t=${Math.floor(incident.started_at)}`;
      }));
      actions.append(button("Download", "secondary small", () => {
        const link = document.createElement("a");
        link.href = `/guards/${encodeURIComponent(guard)}/events/${incident.id}/video${clipQuery}${clipQuery ? "&" : "?"}download=1`;
        link.download = "";
        document.body.append(link);
        link.click();
        link.remove();
      }));
      attachKeep(guard, incident.started_at, incident.ended_at);
      attachDelete(guard, fallbackSegment);
      backdrop.hidden = false;
    },
    message(text) {
      video.onerror = null;
      video.onloadedmetadata = null;
      video.removeAttribute("src");
      video.load();
      caption.textContent = text;
      actions.textContent = "";
      backdrop.hidden = false;
    },
    hide,
  };
  return footagePlayer;
}

function localDayStart(value) {
  if (/^\d+(\.\d+)?$/.test(value)) return Number(value);
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d, 0, 0, 0, 0).getTime() / 1000;
}

function localDayEnd(value) {
  if (/^\d+(\.\d+)?$/.test(value)) return Number(value);
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d, 23, 59, 59, 999).getTime() / 1000;
}

function todayDateText() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

async function loadIncidents(cams, filters = {}) {
  const params = new URLSearchParams({ limit: "200" });
  if (filters.camera) params.set("guard_id", filters.camera);
  if (filters.room) params.set("room_id", filters.room);
  if (filters.from) params.set("from", String(localDayStart(filters.from)));
  if (filters.to) params.set("to", String(localDayEnd(filters.to)));
  if (filters.min_score !== undefined && filters.min_score !== "") params.set("min_score", String(filters.min_score));

  const [incidents, segmentsByGuard] = await Promise.all([
    api("GET", `/incidents?${params}`),
    Promise.all(cams.map(async (cam) => [cam.guard_id, await api("GET", `/guards/${encodeURIComponent(cam.guard_id)}/segments`)])),
  ]);
  const segmentMap = Object.fromEntries(segmentsByGuard);
  return incidents.map((incident) => ({
    cam: camera(incident.guard_id) || { guard_id: incident.guard_id, label: "", room_id: null },
    incident,
    segments: segmentMap[incident.guard_id] || [],
  }));
}

async function recentIncidentItems(limit) {
  const incidents = await api("GET", `/incidents?limit=${limit}`);
  const guardIds = [...new Set(incidents.map((inc) => inc.guard_id))];
  const segmentsByGuard = await Promise.all(guardIds.map(async (guard) => [
    guard,
    await api("GET", `/guards/${encodeURIComponent(guard)}/segments`),
  ]));
  const segmentMap = Object.fromEntries(segmentsByGuard);
  return incidents.map((incident) => ({
    cam: camera(incident.guard_id) || { guard_id: incident.guard_id, label: "", room_id: null },
    incident,
    segments: segmentMap[incident.guard_id] || [],
  }));
}

function segmentFor(item) {
  return item.segments.find((s) => s.started_at < item.incident.ended_at && s.ended_at > item.incident.started_at) || null;
}

function eventItem(item, player, showCamera, asTile) {
  const { cam, incident } = item;
  const button_ = el("button", asTile ? "event tile" : "event");
  button_.type = "button";
  const when = el("span", "when", timeText(incident.started_at));
  const meta = [
    showCamera ? nameOf(cam) : null,
    incident.event_count > 1 ? `${incident.event_count} events` : null,
    `score ${incident.max_score.toFixed(2)}`,
    durationText(incident.ended_at - incident.started_at),
  ].filter(Boolean).join(" · ");
  const picSrc = `/guards/${encodeURIComponent(cam.guard_id)}/events/${incident.picture_event_id}/picture`;

  if (asTile) {
    // The text sits over the bottom of the square, on top of the event's picture
    const pic = el("img", "tile-pic");
    pic.loading = "lazy";
    pic.alt = "";
    pic.src = picSrc;
    pic.addEventListener("error", () => pic.remove());
    const text = el("span", "tile-text");
    text.append(when, el("span", "meta", meta));
    button_.append(pic, text);
  } else {
    const thumb = el("img", "event-thumb");
    thumb.loading = "lazy";
    thumb.alt = "";
    thumb.src = picSrc;
    thumb.addEventListener("error", () => { thumb.hidden = true; });
    const details = el("span", "event-details");
    details.append(when, el("span", "meta", meta));
    button_.append(thumb, details);
  }
  button_.addEventListener("click", () => {
    const segment = segmentFor(item);
    if (!segment) {
      player.message(`No footage covers this incident from ${nameOf(cam)}. It may have been removed.`);
      return;
    }
    const offset = Math.max(0, incident.started_at - segment.started_at - PRE_ROLL_S);
    player.playIncident(cam.guard_id, incident, segment, offset,
      `Motion from ${nameOf(cam)} at ${timeText(incident.started_at)}`, item.segments);
  });
  return button_;
}

function footageItem(cam, segment) {
  const button_ = el("button", "event");
  button_.type = "button";
  const motion = segment.motion_events > 0 ? `${segment.motion_events} motion` : "no motion";
  button_.append(
    el("span", "when", timeText(segment.started_at)),
    el("span", "meta", `${nameOf(cam)} · ${durationText(segment.ended_at - segment.started_at)} · ${motion}${segment.watermarked ? " · stamped" : ""}`),
  );
  return button_;
}

function eventsView(container, cams, { showCamera, title, filters = {} }) {
  container.append(el("h2", "", title));
  const player = createPlayer();
  const toolbar = el("div", "toolbar");
  const modes = el("div", "segmented");
  const details = button("Details", "", () => setMode("details"));
  const grid = button("Grid", "", () => setMode("grid"));
  modes.append(details, grid);
  toolbar.append(modes);
  container.append(toolbar);
  const list = el("div", "", "Loading…");
  container.append(list);

  const token = ++renderToken;
  let items = [];
  let loaded = false;
  eventsRefresh = () => {
    if (token !== renderToken) return;
    loadIncidents(cams, filters).then((found) => {
      if (token !== renderToken) return;
      items = found;
      loaded = true;
      draw();
    }).catch(() => {});
  };
  const draw = () => {
    if (!loaded) return;
    list.textContent = "";
    if (items.length === 0) {
      list.append(el("p", "muted", "No incidents match this filter."));
      return;
    }
    const holder = el("div", eventMode === "grid" ? "event-grid" : "event-list");
    for (const item of items.slice(0, 200)) holder.append(eventItem(item, player, showCamera, eventMode === "grid"));
    list.append(holder);
    if (items.length > 200) list.append(el("p", "muted", "Showing the newest 200 incidents."));
  };
  const setMode = (mode) => {
    eventMode = mode;
    try { localStorage.setItem("eventMode", mode); } catch (error) { /* storage is optional */ }
    details.classList.toggle("on", mode === "details");
    grid.classList.toggle("on", mode === "grid");
    draw();
  };
  setMode(eventMode);

  loadIncidents(cams, filters).then((found) => {
    if (token !== renderToken) return;
    items = found;
    loaded = true;
    draw();
  }).catch((error) => {
    if (token !== renderToken) return;
    list.textContent = error.message;
    list.className = "status alert";
  });
}

function footageView(container, cam) {
  container.append(el("h2", "", "Footage"));
  const player = createPlayer();
  const list = el("div", "event-list", "Loading…");
  container.append(list);
  const token = ++renderToken;
  api("GET", `/guards/${encodeURIComponent(cam.guard_id)}/segments`).then((segments) => {
    if (token !== renderToken) return;
    list.textContent = "";
    if (segments.length === 0) {
      list.append(el("p", "muted", "No footage yet."));
      return;
    }
    for (const segment of segments.slice().reverse().slice(0, 200)) {
      const row = footageItem(cam, segment);
      row.addEventListener("click", () => {
        player.play(cam.guard_id, segment, 0, `${nameOf(cam)} · ${timeText(segment.started_at)}`);
      });
      list.append(row);
    }
  }).catch((error) => {
    if (token !== renderToken) return;
    list.textContent = error.message;
    list.className = "status alert";
  });
}

function dateTextFromEpoch(epochSeconds) {
  const d = new Date(epochSeconds * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function shiftDateText(dateText, deltaDays) {
  const [y, m, d] = dateText.split("-").map(Number);
  const next = new Date(y, m - 1, d + deltaDays);
  return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, "0")}-${String(next.getDate()).padStart(2, "0")}`;
}

// Playback v1 alternates two <video> elements so the next one-minute segment is preloaded
function createTimelinePlayer(guard, frameEl, liveNode, onTime, onState) {
  const makeVideo = () => {
    const v = el("video");
    v.playsInline = true;
    v.preload = "auto";
    v.hidden = true;
    return v;
  };
  const videos = [makeVideo(), makeVideo()];
  frameEl.append(videos[0], videos[1]);

  let segments = [];
  let activeSlot = 0;
  let segIndex = -1;
  let live = true;
  let playing = false;
  let muted = false;
  let currentEpoch = null;

  const activeVideo = () => videos[activeSlot];
  const standbyVideo = () => videos[1 - activeSlot];
  const segUrl = (seg) => `/guards/${encodeURIComponent(guard)}/segments/${seg.id}/video`;

  const preloadNext = (idx) => {
    const nextSeg = segments[idx + 1] || null;
    const standby = standbyVideo();
    standby.hidden = true;
    standby.pause();
    if (nextSeg) {
      if (standby.dataset.segId !== String(nextSeg.id)) {
        standby.dataset.segId = String(nextSeg.id);
        standby.src = segUrl(nextSeg);
        standby.load();
      }
    } else {
      standby.dataset.segId = "";
      standby.removeAttribute("src");
    }
  };

  const syncVisibility = () => {
    liveNode.hidden = !live;
    activeVideo().hidden = live;
    standbyVideo().hidden = true;
  };

  const bindVideoEvents = (slot) => {
    const v = videos[slot];
    v.addEventListener("timeupdate", () => {
      if (slot !== activeSlot || live || segIndex < 0) return;
      const seg = segments[segIndex];
      if (!seg) return;
      currentEpoch = seg.started_at + v.currentTime;
      onTime(currentEpoch);
    });
    v.addEventListener("ended", () => {
      if (slot !== activeSlot || live) return;
      const nextIdx = segIndex + 1;
      if (nextIdx >= segments.length) {
        playing = false;
        onState();
        return;
      }
      activeSlot = 1 - activeSlot;
      segIndex = nextIdx;
      const nextVideo = activeVideo();
      nextVideo.muted = muted;
      if (nextVideo.dataset.segId !== String(segments[nextIdx].id)) {
        nextVideo.dataset.segId = String(segments[nextIdx].id);
        nextVideo.src = segUrl(segments[nextIdx]);
      }
      nextVideo.currentTime = 0;
      syncVisibility();
      preloadNext(nextIdx);
      currentEpoch = segments[nextIdx].started_at;
      onTime(currentEpoch);
      if (playing) nextVideo.play().catch(() => {});
      onState();
    });
  };
  bindVideoEvents(0);
  bindVideoEvents(1);

  const seek = (epoch, autoPlay = true) => {
    if (segments.length === 0) return false;
    let idx = segments.findIndex((s) => s.started_at <= epoch && s.ended_at > epoch);
    if (idx < 0) idx = segments.findIndex((s) => s.ended_at > epoch);
    if (idx < 0) idx = segments.length - 1;
    const seg = segments[idx];
    const offset = Math.max(0, Math.min(seg.ended_at - seg.started_at, epoch - seg.started_at));
    live = false;
    playing = autoPlay;
    const v = activeVideo();
    v.muted = muted;
    if (segIndex !== idx || v.dataset.segId !== String(seg.id)) {
      segIndex = idx;
      v.dataset.segId = String(seg.id);
      v.src = segUrl(seg);
      v.onloadedmetadata = () => {
        v.onloadedmetadata = null;
        v.currentTime = offset;
        if (playing) v.play().catch(() => {});
      };
    } else {
      v.currentTime = offset;
      if (playing) v.play().catch(() => {});
    }
    preloadNext(idx);
    syncVisibility();
    currentEpoch = seg.started_at + offset;
    onTime(currentEpoch);
    onState();
    return true;
  };

  return {
    loadDay(nextSegments) {
      segments = nextSegments || [];
      segIndex = -1;
      if (live) {
        currentEpoch = null;
        onTime(null);
      }
      onState();
    },
    seek,
    play() {
      if (live) {
        if (segments.length > 0) seek(segments[0].started_at, true);
        return;
      }
      playing = true;
      activeVideo().play().catch(() => {});
      onState();
    },
    pause() {
      playing = false;
      activeVideo().pause();
      onState();
    },
    togglePlay() {
      if (live || !playing) this.play();
      else this.pause();
    },
    toggleMute() {
      muted = !muted;
      videos[0].muted = muted;
      videos[1].muted = muted;
      onState();
      return muted;
    },
    toggleFullscreen() {
      if (document.fullscreenElement === frameEl) document.exitFullscreen().catch(() => {});
      else if (frameEl.requestFullscreen) frameEl.requestFullscreen().catch(() => {});
    },
    goLive() {
      live = true;
      playing = false;
      segIndex = -1;
      currentEpoch = null;
      videos[0].pause();
      videos[1].pause();
      syncVisibility();
      onTime(null);
      onState();
    },
    isLive: () => live,
    isPlaying: () => playing,
    isMuted: () => muted,
    currentTime: () => currentEpoch,
    destroy() {
      videos[0].pause();
      videos[1].pause();
      videos[0].removeAttribute("src");
      videos[1].removeAttribute("src");
    },
  };
}

let cameraCleanup = null;

function stopCameraPage() {
  if (cameraCleanup) {
    cameraCleanup();
    cameraCleanup = null;
  }
}

function renderCamera(guard, query = new URLSearchParams()) {
  const cam = camera(guard);
  const back = el("a", "crumb", "← Cameras");
  back.href = "#/cameras";
  view.append(back);
  if (!cam) {
    view.append(el("p", "muted", "This camera is not available to your account."));
    return;
  }
  view.append(el("h1", "page-title", nameOf(cam)));
  view.append(el("p", "muted", cam.removed
    ? "Removed camera · recorded footage only"
    : `${roomNameOf(cam)} · ${isOnline(cam) ? "online" : "offline"}`));

  const page = el("div", "camera-page");
  const live = el("div", "cam-live");
  const frame = el("div", "live-frame");
  const liveNode = cam.removed
    ? el("div", "empty", "This camera was removed. Recorded footage and events remain below.")
    : (isOnline(cam) ? snapshotNode(cam, `${nameOf(cam)} live`) : el("div", "empty", "This camera is offline."));
  frame.append(liveNode);

  const playerBar = el("div", "player-bar");
  const liveBtn = button("Live", "secondary small", () => engine.goLive());
  const playBtn = button("Play", "small", () => engine.togglePlay());
  const muteBtn = button("Mute", "secondary small", () => engine.toggleMute());
  const fsBtn = button("Full screen", "secondary small", () => engine.toggleFullscreen());
  const fpsSelect = el("select", "secondary small");
  for (const [label, ms] of [["0.5 FPS", 2000], ["1 FPS", 1000], ["2 FPS", 500], ["5 FPS", 200], ["10 FPS", 100]]) {
    const opt = el("option", "", label);
    opt.value = ms;
    if (snapshotPollMs === ms) opt.selected = true;
    fpsSelect.append(opt);
  }
  fpsSelect.addEventListener("change", () => {
    setSnapshotPollMs(Number(fpsSelect.value));
  });
  const timeReadout = el("span", "muted", "Live");
  playerBar.append(liveBtn, playBtn, muteBtn, fsBtn, fpsSelect, el("span", "spacer"), timeReadout);

  const tlPanel = el("section", "panel timeline-panel");
  const initialT = query.get("t");
  let activeDay = initialT && /^\d+(\.\d+)?$/.test(initialT) ? dateTextFromEpoch(Number(initialT)) : todayDateText();
  let pendingSeek = initialT && /^\d+(\.\d+)?$/.test(initialT) ? Number(initialT) : null;

  const dayNav = el("div", "day-nav");
  const prevDayBtn = button("←", "secondary small", () => loadDay(shiftDateText(activeDay, -1)));
  const dayInput = textInput("date", activeDay);
  const nextDayBtn = button("→", "secondary small", () => loadDay(shiftDateText(activeDay, 1)));
  const todayBtn = button("Today", "secondary small", () => loadDay(todayDateText()));
  const dayStatus = el("span", "muted", "");
  dayNav.append(prevDayBtn, dayInput, nextDayBtn, todayBtn, dayStatus);

  const tlWrap = el("div", "timeline-wrap");
  const tlTrack = el("div", "timeline-track");
  const playhead = el("div", "tl-playhead");
  playhead.hidden = true;
  tlTrack.append(playhead);
  const ticks = el("div", "tl-ticks");
  for (const label of ["00:00", "06:00", "12:00", "18:00", "24:00"]) ticks.append(el("span", "", label));
  tlWrap.append(tlTrack, ticks);
  tlPanel.append(dayNav, tlWrap);

  const tip = el("div", "tl-tip");
  tip.hidden = true;
  const tipImg = el("img");
  tipImg.alt = "";
  const tipTime = el("div", "");
  const tipMeta = el("div", "tl-tip-meta");
  const tipBody = el("div", "tl-tip-body");
  tipBody.append(tipTime, tipMeta);
  tip.append(tipImg, tipBody);
  document.body.append(tip);

  const side = el("aside", "cam-side");
  const info = el("section", "panel");
  const stats = el("div", "stats");
  const stat = (label, value) => {
    const box = el("div", "stat");
    box.append(el("span", "", label), el("strong", "", value));
    return box;
  };
  if (cam.removed) {
    stats.append(
      stat("Status", "Removed"),
      stat("Last event", cam.last_event_at ? timeText(cam.last_event_at) : "None"),
    );
  } else {
    stats.append(
      stat("Connection", isOnline(cam) ? "Online" : "Offline"),
      stat("Recording", cam.recording === null ? "Unknown" : (cam.recording ? "On" : "Paused")),
      stat("Phone", cam.moving ? "Moving" : "Still"),
      stat("Sensitivity", sensitivityOf(cam)),
      // The layout reports when the phone itself last moved, not when motion was last seen
      stat("Last phone movement", cam.last_motion_at ? timeText(cam.last_motion_at) : "None yet"),
    );
  }
  info.append(el("h2", "", "Camera"), stats);
  side.append(info);
  if (cam.removed) {
    side.append(el("p", "muted", "This camera was removed. Its recorded footage stays until deleted or cleared by the storage limit."));
  } else {
    side.append(isAdmin()
      ? controlPanel(cam)
      : el("p", "muted", "Only admin users can change this camera."));
  }

  const dayIncPanel = el("section", "panel");
  const dayIncList = el("div", "event-list");
  dayIncPanel.append(el("h2", "", "Incidents of the day"), dayIncList);
  side.append(dayIncPanel);

  let dayStartEpoch = localDayStart(activeDay);
  const DAY_SECONDS = 86400;

  const updatePlayhead = (epoch) => {
    if (epoch === null) {
      playhead.hidden = true;
      timeReadout.textContent = "Live";
      return;
    }
    const pct = Math.max(0, Math.min(100, ((epoch - dayStartEpoch) / DAY_SECONDS) * 100));
    playhead.style.left = `${pct}%`;
    playhead.hidden = false;
    timeReadout.textContent = timeText(epoch);
  };

  const updateBarControls = () => {
    liveBtn.disabled = engine.isLive();
    liveBtn.classList.toggle("on", engine.isLive());
    playBtn.textContent = engine.isPlaying() ? "Pause" : "Play";
    muteBtn.textContent = engine.isMuted() ? "Unmute" : "Mute";
  };

  const engine = createTimelinePlayer(guard, frame, liveNode, updatePlayhead, updateBarControls);
  updateBarControls();

  const drawTimeline = (data) => {
    tlTrack.querySelectorAll(".tl-seg, .tl-inc").forEach((n) => n.remove());
    for (const seg of data.segments) {
      const s = Math.max(dayStartEpoch, seg.started_at);
      const e = Math.min(dayStartEpoch + DAY_SECONDS, seg.ended_at);
      if (e <= s) continue;
      const block = el("div", "tl-seg");
      block.style.left = `${((s - dayStartEpoch) / DAY_SECONDS) * 100}%`;
      block.style.width = `${Math.max(0.25, ((e - s) / DAY_SECONDS) * 100)}%`;
      tlTrack.append(block);
    }
    for (const inc of data.incidents) {
      const pos = Math.max(0, Math.min(100, ((inc.started_at - dayStartEpoch) / DAY_SECONDS) * 100));
      const mark = el("button", "tl-inc");
      mark.type = "button";
      mark.style.left = `${pos}%`;
      mark.setAttribute("aria-label", `Incident at ${timeText(inc.started_at)}`);
      const showTip = () => {
        const rect = mark.getBoundingClientRect();
        tipImg.hidden = false;
        tipImg.onerror = () => { tipImg.hidden = true; };
        tipImg.src = `/guards/${encodeURIComponent(guard)}/events/${inc.picture_event_id}/picture`;
        tipTime.textContent = timeText(inc.started_at);
        tipMeta.textContent = `score ${inc.max_score.toFixed(2)} · ${durationText(inc.ended_at - inc.started_at)}`;
        tip.style.left = `${Math.max(8, Math.min(window.innerWidth - 184, rect.left - 80))}px`;
        tip.style.top = `${Math.max(8, rect.top - 150)}px`;
        tip.hidden = false;
      };
      const hideTip = () => { tip.hidden = true; };
      mark.addEventListener("mouseenter", showTip);
      mark.addEventListener("focus", showTip);
      mark.addEventListener("mouseleave", hideTip);
      mark.addEventListener("blur", hideTip);
      mark.addEventListener("click", (event) => {
        event.stopPropagation();
        hideTip();
        engine.seek(inc.started_at, true);
      });
      tlTrack.append(mark);
    }

    dayIncList.textContent = "";
    if (data.incidents.length === 0) {
      dayIncList.append(el("p", "muted", "No incidents on this day."));
    } else {
      for (const inc of data.incidents.slice().reverse()) {
        const row = el("button", "event");
        row.type = "button";
        row.append(
          el("span", "when", timeText(inc.started_at)),
          el("span", "meta", `score ${inc.max_score.toFixed(2)} · ${durationText(inc.ended_at - inc.started_at)}`),
        );
        row.addEventListener("click", () => engine.seek(inc.started_at, true));
        dayIncList.append(row);
      }
    }
    dayStatus.textContent = data.segments.length === 0 ? "No footage on this day" : "";
  };

  const token = renderToken;
  const loadDay = async (dateText) => {
    activeDay = dateText;
    dayInput.value = dateText;
    dayStartEpoch = localDayStart(dateText);
    const dayEndEpoch = localDayEnd(dateText);
    dayStatus.textContent = "Loading…";
    try {
      const data = await api("GET", `/guards/${encodeURIComponent(guard)}/timeline?from=${dayStartEpoch}&to=${dayEndEpoch}`);
      if (token !== renderToken) return;
      engine.loadDay(data.segments);
      drawTimeline(data);
      if (pendingSeek !== null) {
        const target = pendingSeek;
        pendingSeek = null;
        engine.seek(target, true);
      }
      dayStatus.textContent = data.segments.length === 0 ? "No footage on this day" : "";
    } catch (error) {
      if (token !== renderToken) return;
      dayStatus.textContent = error.message || "Failed to load timeline";
      if (pendingSeek !== null) pendingSeek = null;
    }
  };
  dayInput.addEventListener("change", () => { if (dayInput.value) loadDay(dayInput.value); });

  const seekAtClientX = (clientX) => {
    const rect = tlTrack.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    engine.seek(dayStartEpoch + ratio * DAY_SECONDS, true);
  };
  let dragging = false;
  tlTrack.addEventListener("pointerdown", (event) => {
    if (event.target.classList.contains("tl-inc")) return;
    dragging = true;
    tlTrack.setPointerCapture(event.pointerId);
    seekAtClientX(event.clientX);
  });
  tlTrack.addEventListener("pointermove", (event) => {
    if (dragging) seekAtClientX(event.clientX);
  });
  tlTrack.addEventListener("pointerup", () => { dragging = false; });

  const onKeyDown = (event) => {
    const tag = document.activeElement ? document.activeElement.tagName : "";
    if (["INPUT", "SELECT", "TEXTAREA"].includes(tag)) return;
    if (document.querySelector(".modal-backdrop:not([hidden])")) return;
    const key = event.key.toLowerCase();
    if (event.code === "Space" || key === "k") {
      event.preventDefault();
      engine.togglePlay();
    } else if (key === "j") {
      event.preventDefault();
      const t = engine.currentTime();
      if (t !== null) engine.seek(t - 10, engine.isPlaying());
    } else if (key === "l") {
      event.preventDefault();
      const t = engine.currentTime();
      if (t !== null) engine.seek(t + 10, engine.isPlaying());
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      const t = engine.currentTime();
      if (t !== null) engine.seek(t - 5, engine.isPlaying());
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      const t = engine.currentTime();
      if (t !== null) engine.seek(t + 5, engine.isPlaying());
    } else if (key === "f") {
      event.preventDefault();
      engine.toggleFullscreen();
    } else if (key === "m") {
      event.preventDefault();
      engine.toggleMute();
    }
  };
  document.addEventListener("keydown", onKeyDown);
  cameraCleanup = () => {
    document.removeEventListener("keydown", onKeyDown);
    engine.destroy();
    tip.remove();
  };

  live.append(frame, playerBar, tlPanel);

  const lists = el("div", "cam-lists");
  const tabs = el("div", "toolbar");
  const segmented = el("div", "segmented");
  const eventsTab = button("Motion events", "", () => showTab("events"));
  const footageTab = button("Footage", "", () => showTab("footage"));
  segmented.append(eventsTab, footageTab);
  tabs.append(segmented);
  const content = el("div");
  lists.append(tabs, content);
  const showTab = (tab) => {
    cameraTab = tab;
    renderToken++;
    eventsTab.classList.toggle("on", tab === "events");
    footageTab.classList.toggle("on", tab === "footage");
    content.textContent = "";
    if (tab === "events") {
      eventsView(content, [cam], { showCamera: false, title: "Motion events", filters: { camera: cam.guard_id } });
    } else {
      footageView(content, cam);
    }
  };
  page.append(live, side, lists);
  view.append(page);
  showTab(cameraTab);
  loadDay(activeDay);
}

function renderEvents(query) {
  view.append(el("h1", "page-title", "Events"));
  const cams = layout.cameras;
  if (cams.length === 0) {
    view.append(el("p", "muted", "No cameras are shared with your account yet."));
    return;
  }
  const day = query.get("day");
  const today = day === "today" ? todayDateText() : "";
  const chosenCamera = query.get("camera") || "";
  const chosenRoom = query.get("room") || "";
  const chosenFrom = query.get("from") || today;
  const chosenTo = query.get("to") || today;
  const chosenMinScore = query.get("min_score") || "";

  const cameraSelect = el("select");
  cameraSelect.append(option("", "All cameras"));
  for (const cam of cams) cameraSelect.append(option(cam.guard_id, cam.removed ? `${nameOf(cam)} (removed)` : nameOf(cam)));
  cameraSelect.value = chosenCamera;

  const roomSelect = el("select");
  roomSelect.append(option("", "All rooms"));
  for (const room of layout.rooms) roomSelect.append(option(String(room.id), room.name));
  roomSelect.value = chosenRoom;

  const fromInput = textInput("date", chosenFrom);
  const toInput = textInput("date", chosenTo);
  const scoreInput = textInput("number", chosenMinScore, "0");
  scoreInput.min = "0";
  scoreInput.max = "1";
  scoreInput.step = "0.05";

  // The filters are kept in the address, so a filtered list can be linked to and survives a reload.
  // Choosing a camera clears the room and the other way round, so the two never contradict each other.
  const applyFilters = (changed) => {
    const next = new URLSearchParams();
    const camVal = changed === "room" ? "" : cameraSelect.value;
    const roomVal = changed === "camera" ? "" : roomSelect.value;
    if (camVal) next.set("camera", camVal);
    if (roomVal) next.set("room", roomVal);
    if (fromInput.value) next.set("from", fromInput.value);
    if (toInput.value) next.set("to", toInput.value);
    if (scoreInput.value !== "") next.set("min_score", scoreInput.value);
    const qs = next.toString();
    location.hash = qs ? `#/events?${qs}` : "#/events";
  };
  cameraSelect.addEventListener("change", () => applyFilters("camera"));
  roomSelect.addEventListener("change", () => applyFilters("room"));
  fromInput.addEventListener("change", () => applyFilters("from"));
  toInput.addEventListener("change", () => applyFilters("to"));
  scoreInput.addEventListener("change", () => applyFilters("min_score"));

  const picker = el("div", "toolbar filters");
  picker.append(
    field("Camera", cameraSelect),
    field("Room", roomSelect),
    field("From day", fromInput),
    field("To day", toInput),
    field("Min score", scoreInput),
  );
  view.append(picker);

  const chosen = cams.filter((c) => (!chosenCamera || c.guard_id === chosenCamera)
    && (!chosenRoom || String(c.room_id) === chosenRoom));
  if (chosen.length === 0) {
    view.append(el("p", "muted", "No camera matches this filter."));
    return;
  }
  const holder = el("div");
  view.append(holder);
  const room = chosenRoom ? roomById(Number(chosenRoom)) : null;
  const title = chosenCamera ? nameOf(chosen[0]) : (room ? `Events in ${room.name}` : "Events from every camera");
  eventsView(holder, chosen, {
    showCamera: !chosenCamera,
    title,
    filters: {
      camera: chosenCamera,
      room: chosenRoom,
      from: chosenFrom,
      to: chosenTo,
      min_score: chosenMinScore,
    },
  });
}

// Dashboard: numbers, strips and notifications, refreshed only while this page is open

function renderDashboard() {
  view.append(el("h1", "page-title", "Dashboard"));
  const cards = el("div", "dash-cards");
  const lower = el("div", "dash-lower");
  const left = el("div", "dash-grid");
  const right = el("div", "notif-column");
  lower.append(left, right);
  view.append(cards, lower);

  const camCard = button("", "dash-card", () => { location.hash = "#/cameras?offline=1"; });
  const gauge = svgEl("svg", { class: "gauge", viewBox: "0 0 74 74" });
  const gaugeCirc = 2 * Math.PI * 30;
  gauge.append(
    svgEl("circle", { class: "track", cx: 37, cy: 37, r: 30 }),
    svgEl("circle", { class: "value", cx: 37, cy: 37, r: 30,
      "stroke-dasharray": gaugeCirc.toFixed(2), "stroke-dashoffset": gaugeCirc.toFixed(2) }),
  );
  const camBig = el("div", "big", "…");
  const camFoot = el("div", "foot", "");
  const gaugeRow = el("div", "gauge-row");
  gaugeRow.append(gauge, camBig);
  camCard.append(el("h3", "", "Cameras online"), gaugeRow, camFoot);
  cards.append(camCard);

  const incCard = button("", "dash-card", () => { location.hash = "#/events?day=today"; });
  const incBig = el("div", "big", "…");
  const compare = el("div", "compare");
  const todayBar = el("div", "bar");
  const yestBar = el("div", "bar yesterday");
  const todayLabel = el("div", "foot", "Today");
  const yestLabel = el("div", "foot", "Yesterday");
  compare.append(todayLabel, todayBar, yestLabel, yestBar);
  const spark = svgEl("svg", { class: "spark", viewBox: "0 0 240 34", preserveAspectRatio: "none" });
  const sparkBars = [];
  for (let hour = 0; hour < 24; hour++) {
    const rect = svgEl("rect", { x: hour * 10, y: 30, width: 8, height: 4, rx: 1 });
    sparkBars.push(rect);
    spark.append(rect);
  }
  incCard.append(el("h3", "", "Incidents"), incBig, compare, spark);
  cards.append(incCard);

  let storageUi = null;
  if (isAdmin()) {
    const card = button("", "dash-card", () => { location.hash = "#/settings/storage"; });
    const big = el("div", "big", "…");
    const meter = el("div", "meter");
    const fill = el("div", "fill");
    meter.append(fill);
    for (const mark of [25, 50, 75]) {
      const line = el("div", "mark");
      line.style.left = `${mark}%`;
      meter.append(line);
    }
    const foot = el("div", "foot", "");
    const warning = el("div", "foot warn", "");
    warning.hidden = true;
    card.append(el("h3", "", "Storage"), big, meter, foot, warning);
    cards.append(card);
    storageUi = { card, big, meter, fill, foot, warning };
  }

  const motionCard = el("div", "dash-card");
  const motionRows = el("div", "event-list");
  motionCard.append(el("h3", "", "Last motion per camera"), motionRows);
  cards.append(motionCard);

  const stripsPanel = el("section", "panel");
  const strips = el("div", "dash-grid");
  stripsPanel.append(el("h2", "", "24-hour motion"), strips);
  const recentPanel = el("section", "panel");
  const recentTiles = el("div", "event-grid");
  recentPanel.append(el("h2", "", "Recent incidents"), recentTiles);
  left.append(stripsPanel, recentPanel);

  const notifPanel = el("section", "panel");
  const notifList = el("div", "notif-column");
  notifList.id = "dashboard-notifs";
  notifPanel.append(el("h2", "", "Notifications"), notifList);
  right.append(notifPanel);

  if (isAdmin()) {
    const alerts = el("section", "panel");
    const note = el("div", "muted", "");
    const segmented = el("div", "segmented");
    const home = button("Home", "", () => setAlertsMode("home"));
    const away = button("Away", "", () => setAlertsMode("away"));
    segmented.append(home, away);
    const showMode = (mode) => {
      home.classList.toggle("on", mode === "home");
      away.classList.toggle("on", mode === "away");
    };
    const setAlertsMode = async (mode) => {
      try {
        await api("PUT", "/admin/alerts-mode", { mode });
        showMode(mode);
        note.textContent = mode === "home"
          ? "Home: notifications are recorded without pushing alerts."
          : "Away: notifications and push alerts are on.";
      } catch (error) {
        note.textContent = error.message;
      }
    };
    alerts.append(
      el("h2", "", "Alerts"),
      el("p", "muted", "Home turns off push alerts; recording and notifications continue."),
      el("div", "mode-switch", segmented),
      note,
    );
    right.append(alerts);
  }

  const drawStats = (stats) => {
    const { cameras_online: online, cameras_total: total } = stats;
    camBig.textContent = `${online} of ${total}`;
    const offline = Math.max(0, total - online);
    camFoot.textContent = total === 0
      ? "No cameras yet"
      : (offline === 0 ? "All cameras online" : `${offline} camera${offline === 1 ? "" : "s"} offline`);
    camCard.title = `${online} of ${total} cameras online`;
    const ratio = total > 0 ? online / total : 0;
    gauge.querySelector(".value").setAttribute("stroke-dashoffset", (gaugeCirc * (1 - ratio)).toFixed(2));

    incBig.textContent = String(stats.incidents_today);
    const maxCount = Math.max(1, stats.incidents_today, stats.incidents_yesterday);
    todayBar.style.width = `${(stats.incidents_today / maxCount) * 100}%`;
    yestBar.style.width = `${(stats.incidents_yesterday / maxCount) * 100}%`;
    todayLabel.textContent = `Today: ${stats.incidents_today}`;
    yestLabel.textContent = `Yesterday: ${stats.incidents_yesterday}`;
    incCard.title = `${stats.incidents_today} incidents today, ${stats.incidents_yesterday} yesterday`;
    const peak = Math.max(1, ...stats.hourly_today, ...stats.hourly_yesterday);
    sparkBars.forEach((rect, hour) => {
      const height = Math.round((stats.hourly_today[hour] / peak) * 26);
      rect.setAttribute("y", String(30 - height));
      rect.setAttribute("height", String(Math.max(2, height)));
    });
    spark.title = `Hourly incidents today: ${stats.hourly_today.join(", ")}`;

    if (storageUi && stats.storage) {
      const s = stats.storage;
      const usedRatio = s.quota_bytes ? s.used_bytes / s.quota_bytes : 0;
      storageUi.big.textContent = sizeText(s.used_bytes);
      storageUi.meter.hidden = s.quota_bytes === null;
      storageUi.fill.style.width = `${Math.min(100, usedRatio * 100)}%`;
      storageUi.fill.className = `fill${usedRatio >= 0.95 ? " full" : usedRatio >= 0.8 ? " warn" : ""}`;
      let forecast = "";
      if (s.quota_bytes !== null) {
        if (s.forecast_days !== null) {
          forecast = s.forecast_kind === "keeps"
            ? `Keeps about ${s.forecast_days} days of footage`
            : `Full in about ${s.forecast_days} days`;
        } else {
          forecast = "No recent growth to forecast";
        }
      }
      const details = [
        s.quota_bytes === null ? "No storage limit set" : `of ${sizeText(s.quota_bytes)} (${Math.round(usedRatio * 100)}%)`,
        s.protected_bytes ? `${sizeText(s.protected_bytes)} kept` : null,
        forecast || null,
      ].filter(Boolean).join(" · ");
      storageUi.foot.textContent = details;
      storageUi.card.title = `${sizeText(s.used_bytes)} used${s.quota_bytes === null ? ", no limit" : ` of ${sizeText(s.quota_bytes)}`}${s.protected_bytes ? `, ${sizeText(s.protected_bytes)} kept` : ""}`;
      storageUi.warning.hidden = !s.over_quota_protected;
      if (s.over_quota_protected) storageUi.warning.textContent = "Kept footage is above the limit; new uploads are still accepted.";
    }

    motionRows.textContent = "";
    const now = Date.now() / 1000;
    for (const row of stats.last_motion) {
      const item = button("", "motion-row", () => {
        location.hash = `#/camera/${encodeURIComponent(row.guard_id)}${row.last_event_at ? `?t=${Math.floor(row.last_event_at)}` : ""}`;
      });
      const strip = el("div", "strip");
      const fill = el("div", "fill");
      const elapsed = row.last_event_at ? Math.max(0, now - row.last_event_at) : 86400 * 2;
      fill.style.width = `${Math.max(0, 100 - (elapsed / 86400) * 100)}%`;
      strip.append(fill);
      item.append(el("span", "", row.label || row.guard_id), strip, el("span", "since", sinceText(row.last_event_at, now)));
      item.title = row.last_event_at ? `Last motion: ${timeText(row.last_event_at)}` : "No motion recorded yet";
      motionRows.append(item);
    }

    strips.textContent = "";
    const activity = Object.fromEntries(stats.activity.map((row) => [row.guard_id, row.buckets]));
    for (const row of stats.last_motion) {
      const box = el("div");
      const head = el("div", "panel-head");
      const totalEvents = (activity[row.guard_id] || []).reduce((sum, count) => sum + count, 0);
      head.append(el("span", "", row.label || row.guard_id), el("span", "muted", `${totalEvents} event${totalEvents === 1 ? "" : "s"}`));
      const strip = el("div", "day-strip");
      for (let hour = 0; hour < 24; hour++) {
        const count = (activity[row.guard_id] || [])[hour] || 0;
        const cell = button("", count > 0 ? "has-motion" : "", () => {
          location.hash = `#/camera/${encodeURIComponent(row.guard_id)}?t=${Math.floor(stats.day_start + hour * 3600)}`;
        });
        cell.title = `${row.label || row.guard_id} · ${String(hour).padStart(2, "0")}:00 · ${count} motion event${count === 1 ? "" : "s"}`;
        strip.append(cell);
      }
      box.append(head, strip);
      strips.append(box);
    }
  };

  const token = renderToken;
  const load = async () => {
    const day = localDayStart(todayDateText());
    const [stats] = await Promise.all([api("GET", `/stats?day_start=${day}`), refreshNotifications()]);
    if (token !== renderToken) return;
    drawStats(stats);
  };
  dashboardRefresh = load;
  load().catch((error) => { if (token === renderToken) setStatus(error.message, true); });
  if (isAdmin()) {
    api("GET", "/admin/settings").then((settings) => {
      if (token !== renderToken) return;
      const home = right.querySelector(".mode-switch button");
      const away = right.querySelectorAll(".mode-switch button")[1];
      const mode = settings.alerts_mode || "away";
      home.classList.toggle("on", mode === "home");
      away.classList.toggle("on", mode === "away");
    }).catch(() => {});
  }
  recentIncidentItems(12).then((items) => {
    if (token !== renderToken) return;
    recentTiles.textContent = "";
    if (items.length === 0) recentTiles.append(el("p", "muted", "No incidents yet."));
    else for (const item of items) recentTiles.append(eventItem(item, createPlayer(), true, true));
  }).catch((error) => {
    if (token !== renderToken) return;
    recentTiles.textContent = error.message;
  });
}

function controlPanel(cam) {
  const panel = el("section", "panel");
  const state = el("div", "muted", "");
  const pending = cam.recording !== null && cam.recording !== cam.desired_recording;
  if (controlNote && controlNote.guard === cam.guard_id) state.textContent = controlNote.text;
  else if (pending) state.textContent = "Waiting for the phone to apply the recording change.";

  const pauseLabel = cam.desired_recording ? "Pause recording" : "Resume recording";
  const pause = button(pauseLabel, "secondary", async () => {
    await sendControl(cam.guard_id, { recording: !cam.desired_recording, resolution: cam.desired_resolution }, state,
      cam.desired_recording ? "Recording pauses within about 30 seconds." : "Recording resumes within about 30 seconds.");
  });

  const size = el("select");
  for (const [value, text] of Object.entries(RESOLUTION_LABELS)) size.append(option(value, text));
  size.value = cam.desired_resolution || "";
  size.addEventListener("change", () => sendControl(cam.guard_id, {
    recording: cam.desired_recording,
    resolution: size.value === "" ? null : size.value,
  }, state, "Recording size changes within about 30 seconds."));

  const sensitivity = el("select");
  for (const [value, text] of Object.entries(SENSITIVITY_LABELS)) sensitivity.append(option(value, text));
  sensitivity.value = cam.motion_sensitivity;
  sensitivity.addEventListener("change", async () => {
    try {
      await api("PUT", `/admin/guards/${encodeURIComponent(cam.guard_id)}/sensitivity`, { motion_sensitivity: sensitivity.value });
      controlNote = { guard: cam.guard_id, text: `Sensitivity set to ${SENSITIVITY_LABELS[sensitivity.value]}. The phone applies it within about 30 seconds.` };
      await loadLayout(true);
    } catch (error) {
      state.textContent = error.message;
    }
  });

  const setup = el("a", "", "Name and room are in Settings");
  setup.href = "#/settings/cameras";
  panel.append(el("h2", "", "Controls"), pause, field("Recording size", size), field("Motion sensitivity", sensitivity), state, setup);
  return panel;
}

async function sendControl(guard, body, state, doneText) {
  try {
    await api("PUT", `/admin/guards/${encodeURIComponent(guard)}/control`, body);
  } catch (error) {
    state.textContent = error.message;
    return;
  }
  // The page is rebuilt with the new state, so the note is kept outside it
  controlNote = { guard, text: doneText };
  await loadLayout(true);
}


// Settings: every admin tool in one place

function renderSettings(section) {
  view.append(el("h1", "page-title", "Settings"));
  if (!isAdmin()) {
    view.append(el("p", "muted", "Only admin users can open this page."));
    return;
  }
  const tabs = el("div", "toolbar");
  for (const [id, label] of Object.entries(SETTINGS_SECTIONS)) {
    const tab = el("a", id === section ? "btn" : "btn secondary", label);
    tab.href = `#/settings/${id}`;
    tabs.append(tab);
  }
  const note = el("div", "status", "");
  note.setAttribute("role", "status");
  const box = el("div", "settings", "Loading…");
  view.append(tabs, note, box);

  const token = renderToken;
  const say = (text, ok = false) => { note.textContent = text; note.className = ok ? "status" : "status alert"; };
  const report = (error) => say(error.message);
  const draw = { storage: settingsStorage, cameras: settingsCameras, accounts: settingsAccounts, server: settingsServer }[section];
  draw(box, say, token).catch((error) => { if (token === renderToken) report(error); });
}

function field(label, input) {
  const box = el("label", "field");
  box.append(el("span", "", label), input);
  return box;
}

function textInput(type, value, placeholder) {
  const input = el("input");
  input.type = type;
  input.value = value;
  if (placeholder) input.placeholder = placeholder;
  return input;
}

function checkbox(text, checked) {
  const label = el("label", "check");
  const input = el("input");
  input.type = "checkbox";
  input.checked = checked;
  label.append(input, " " + text);
  return { label, input };
}

async function settingsStorage(box, say, token) {
  const settings = await api("GET", "/admin/settings");
  if (token !== renderToken) return;
  box.textContent = "";
  const quota = textInput("number", settings.quota_bytes === null ? "" : String(settings.quota_bytes / 1e9));
  quota.min = "0";
  quota.step = "0.1";
  const ntfy = textInput("url", settings.ntfy_url, "https://ntfy.example.net/onlyguarder");
  const score = textInput("number", String(settings.alert_min_score));
  score.min = "0";
  score.max = "1";
  score.step = "0.05";
  const incidentGap = textInput("number", String(settings.incident_gap_seconds));
  incidentGap.min = "0";
  incidentGap.max = "3600";
  incidentGap.step = "1";
  const chat = textInput("text", settings.telegram_chat_id, "123456789");
  chat.inputMode = "numeric";
  const tokenInput = textInput("password", "");
  tokenInput.autocomplete = "off";
  const clear = checkbox("Remove the saved bot token", false);
  const save = button("Save", "", async () => {
    const quotaText = quota.value.trim();
    const body = {
      quota_bytes: quotaText === "" ? null : Math.round(Number(quotaText) * 1e9),
      ntfy_url: ntfy.value.trim(),
      alert_min_score: Number(score.value),
      incident_gap_seconds: Math.max(0, Math.round(Number(incidentGap.value))),
      telegram_chat_id: chat.value.trim(),
    };
    // The token is only sent when a new one is typed or removal is ticked, so the saved one is otherwise kept
    if (clear.input.checked) body.telegram_bot_token = "";
    else if (tokenInput.value.trim() !== "") body.telegram_bot_token = tokenInput.value.trim();
    try {
      await api("PUT", "/admin/settings", body);
      await settingsStorage(box, say, token);
      say("Saved.", true);
    } catch (error) {
      say(error.message);
    }
  });
  const actions = el("div", "toolbar");
  actions.append(save);
  const panel = el("section", "panel form");
  panel.append(
    el("h2", "", "Storage and alerts"),
    field("Storage limit in GB (empty means no limit)", quota),
    el("p", "muted", `Used: ${(settings.used_bytes / 1e9).toFixed(2)} GB`),
    field("Push alerts: ntfy topic address (empty turns alerts off)", ntfy),
    field("Alert from motion score (0 to 1)", score),
    field("Incident gap in seconds (closer events are grouped)", incidentGap),
    field("Telegram chat id (used when ntfy is off or fails; empty turns it off)", chat),
    field("Telegram bot token (type a new one to replace the saved one)", tokenInput),
    el("p", "muted", settings.telegram_bot_token_set ? "A bot token is saved." : "No bot token saved."),
    clear.label,
    actions,
  );
  box.append(panel);
}

async function settingsCameras(box, say, token) {
  const [guards, rooms] = await Promise.all([api("GET", "/admin/guards"), api("GET", "/admin/rooms")]);
  if (token !== renderToken) return;
  box.textContent = "";
  // Redraws the section after a change, then refreshes the layout the other pages are built from
  const done = async (text) => {
    await settingsCameras(box, say, token);
    say(text, true);
    await loadLayout();
  };

  box.append(el("h2", "", "Cameras"));
  if (guards.length === 0) box.append(el("p", "muted", "No phones paired yet. Create a pairing code below."));
  const cards = el("div", "grid");
  for (const guard of guards) cards.append(guardPanel(guard, rooms, say, done));
  box.append(cards);

  box.append(el("h2", "", "Rooms"));
  const panel = el("section", "panel form");
  const table = el("table");
  const body = el("tbody");
  for (const room of rooms) {
    const row = el("tr");
    const count = guards.filter((g) => g.room_id === room.id).length;
    row.append(el("td", "", room.name), el("td", "muted", `${count} camera${count === 1 ? "" : "s"}`));
    const actions = el("td");
    actions.append(button("Remove", "danger small", async () => {
      if (!confirm(`Remove the room "${room.name}"? Its cameras stay paired but lose the room.`)) return;
      try { await api("DELETE", `/admin/rooms/${room.id}`); await done(`${room.name} removed.`); } catch (error) { say(error.message); }
    }));
    row.append(actions);
    body.append(row);
  }
  table.append(body);
  if (rooms.length === 0) panel.append(el("p", "muted", "No rooms yet."));
  else panel.append(table);
  const roomName = textInput("text", "", "New room name");
  roomName.maxLength = 40;
  const addRoom = el("div", "toolbar");
  addRoom.append(roomName, button("Add room", "", async () => {
    const name = roomName.value.trim();
    try { await api("POST", "/admin/rooms", { name }); await done(`${name} added.`); } catch (error) { say(error.message); }
  }));
  panel.append(addRoom);
  box.append(panel);

  box.append(el("h2", "", "Pair a phone"));
  const pairing = el("section", "panel form");
  const guardId = textInput("text", `guard-${guards.length + 1}`);
  const result = el("div");
  const actions = el("div", "toolbar");
  actions.append(button("Create pairing code", "", async () => {
    const id = guardId.value.trim();
    try {
      const reply = await api("POST", "/admin/pairing-codes", { guard_id: id });
      result.textContent = "";
      result.append(
        el("div", "", `Enter this code on the phone for ${id}:`),
        el("div", "code", reply.code),
        el("div", "muted", `Valid for ${Math.round(reply.expires_in_seconds / 60)} minutes, and only once.`),
      );
    } catch (error) {
      say(error.message);
    }
  }));
  pairing.append(field("Guard id, as typed on the phone", guardId), actions, result);
  box.append(pairing);
}

function guardPanel(guard, rooms, say, done) {
  const panel = el("section", "panel");
  const id = guard.guard_id;
  const path = `/admin/guards/${encodeURIComponent(id)}`;
  const facts = [
    `Last seen: ${guard.last_seen ? timeText(guard.last_seen) : "never"}`,
    `Battery: ${guard.battery === null ? "-" : `${guard.battery}%`}`,
    `Queued: ${guard.queue_size === null ? "-" : guard.queue_size}`,
    `Mode: ${guard.recording === null ? "-" : (guard.recording ? "Recording" : "Paused")}`,
    `Phone: ${guard.moving === null ? "-" : (guard.moving ? "Moving" : "Still")}`,
    `Last movement: ${guard.last_movement ? timeText(guard.last_movement) : "never"}`,
  ];
  const list = el("div", "facts muted");
  for (const fact of facts) list.append(el("div", "", fact));

  const label = textInput("text", guard.label || "", "Gate camera");
  label.maxLength = 40;
  const room = el("select");
  room.append(option("", "Not in a room"));
  for (const r of rooms) room.append(option(String(r.id), r.name));
  room.value = guard.room_id === null ? "" : String(guard.room_id);
  const general = checkbox("General view of its room", Boolean(guard.general_view));
  const syncGeneral = () => {
    general.input.disabled = room.value === "";
    if (general.input.disabled) general.input.checked = false;
  };
  room.addEventListener("change", syncGeneral);
  syncGeneral();
  const sensitivity = el("select");
  for (const [value, text] of Object.entries(SENSITIVITY_LABELS)) sensitivity.append(option(value, text));
  sensitivity.value = guard.motion_sensitivity;

  const actions = el("div", "toolbar");
  actions.append(
    button("Save", "", async () => {
      try {
        await api("PUT", `${path}/setup`, {
          label: label.value.trim(),
          room_id: room.value === "" ? null : Number(room.value),
          general_view: general.input.checked,
        });
        if (sensitivity.value !== guard.motion_sensitivity) {
          await api("PUT", `${path}/sensitivity`, { motion_sensitivity: sensitivity.value });
        }
        await done(`${id} saved.`);
      } catch (error) {
        say(error.message);
      }
    }),
    button("Remove", "danger", async () => {
      // The phone is refused after removal, and its footage stays until the storage quota removes it
      if (!confirm(`Remove ${id}? The phone will be disconnected. Its recorded footage stays until the storage limit removes it.`)) return;
      try { await api("DELETE", path); await done(`${id} removed.`); } catch (error) { say(error.message); }
    }),
  );
  panel.append(
    el("h3", "", guard.label ? `${guard.label} (${id})` : id), list,
    field("Name", label), field("Room", room), general.label, field("Motion sensitivity", sensitivity), actions,
  );
  return panel;
}

async function settingsAccounts(box, say, token) {
  const [rooms, users, groups] = await Promise.all([
    api("GET", "/admin/rooms"),
    api("GET", "/admin/users"),
    api("GET", "/admin/groups"),
  ]);
  if (token !== renderToken) return;
  box.textContent = "";
  const usersBox = el("div", "scroll");
  const groupsBox = el("div");
  const reload = () => settingsAccounts(box, say, token);
  const report = (error) => say(error.message);
  drawUsers(usersBox, users, reload, report);
  drawGroups(groupsBox, groups, rooms, users, reload, report);
  box.append(
    el("h2", "", "Viewer accounts"), usersBox,
    el("h2", "", "Groups"),
    el("p", "muted", "A group decides which rooms its members see. Viewers see only the rooms of their groups."),
    groupsBox,
  );
}

function stopUpdateWatch() {
  clearInterval(updateTimer);
  updateTimer = null;
}

async function settingsServer(box, say, token) {
  box.textContent = "";
  const update = el("section", "panel");
  const installed = el("p", "muted", "");
  const loading = el("div", "loading");
  loading.hidden = true;
  loading.append(el("div", "loading-bar"), el("span", "", "Updating. This can take a few minutes."));
  const message = el("div", "status", "");
  const logs = checkbox("Show logs", false);
  const log = el("pre", "log");
  log.hidden = true;

  const load = async () => {
    const includeLog = logs.input.checked;
    const status = await api("GET", `/admin/update?logs=${includeLog}`);
    if (token !== renderToken) return false;
    installed.textContent = status.installed_commit
      ? `Installed version: ${status.installed_commit.slice(0, 7)}`
      : "Installed version: not recorded yet";
    const running = status.state === "running";
    loading.hidden = !running;
    updateButton.disabled = running;
    message.textContent = status.message || "";
    message.className = status.state === "success" ? "status" : "status alert";
    log.hidden = !includeLog;
    if (includeLog) log.textContent = status.log || "No log yet.";
    if (!running) stopUpdateWatch();
    return running;
  };
  // The server restarts during an update, so a failed poll is shown and the next one tries again
  const failed = (error) => { message.textContent = error.message; message.className = "status alert"; };
  const watch = () => {
    if (updateTimer === null && token === renderToken) updateTimer = setInterval(() => load().catch(failed), 3000);
  };
  const updateButton = button("Update server", "", async () => {
    try {
      await api("POST", "/admin/update");
      message.textContent = "";
      await load();
      watch();
    } catch (error) {
      // The server records why the updater did not start, so its message is shown first
      await load().catch(() => failed(error));
    }
  });
  logs.input.addEventListener("change", () => load().catch(failed));
  update.append(
    el("h2", "", "Update the server"),
    el("p", "muted", "Fetches the newest version from the repository, runs its tests, and restarts the server with it. If the new version does not start, the previous version is restored."),
    installed, updateButton, loading, message, logs.label, log,
  );

  const session = el("section", "panel");
  session.append(
    el("h2", "", "Session"),
    el("p", "muted", `Logged in as ${me.username}. The session ends at ${timeText(sessionEndsAt / 1000)}.`),
    button("Log out", "secondary", logOut),
  );
  box.append(update, session);
  if (await load()) watch();
}

function drawUsers(box, users, reload, report) {
  box.textContent = "";
  const table = el("table");
  const head = el("tr");
  head.append(el("th", "", "Name"), el("th", "", "Role"), el("th", "", "Groups"), el("th", "", ""));
  const thead = el("thead");
  thead.append(head);
  table.append(thead);
  const body = el("tbody");
  for (const user of users) {
    const row = el("tr");
    row.append(el("td", "", user.username));
    row.append(el("td", "", user.is_admin ? "Admin" : "Viewer"));
    row.append(el("td", "", user.groups.map((g) => g.name).join(", ") || "None"));
    const actions = el("td", "row");
    actions.append(button(user.is_admin ? "Make viewer" : "Make admin", "secondary small", async () => {
      try { await api("PUT", `/admin/users/${user.id}`, { is_admin: !user.is_admin }); await reload(); } catch (error) { report(error); }
    }));
    actions.append(button("New password", "secondary small", async () => {
      const password = prompt(`New password for ${user.username} (at least 8 characters)`);
      if (!password) return;
      try { await api("PUT", `/admin/users/${user.id}`, { password }); report({ message: "Password changed. The user is signed out." }); } catch (error) { report(error); }
    }));
    actions.append(button("Delete", "danger small", async () => {
      if (!confirm(`Delete the account "${user.username}"?`)) return;
      try { await api("DELETE", `/admin/users/${user.id}`); await reload(); } catch (error) { report(error); }
    }));
    row.append(actions);
    body.append(row);
  }
  table.append(body);
  box.append(table);

  const form = el("div", "toolbar");
  const name = el("input");
  name.type = "text";
  name.placeholder = "Username";
  name.maxLength = 40;
  const password = el("input");
  password.type = "password";
  password.placeholder = "Password (8+ characters)";
  const adminBox = el("input");
  adminBox.type = "checkbox";
  const adminLabel = el("label", "checks");
  adminLabel.append(adminBox, " Admin");
  form.append(name, password, adminLabel, button("Add account", "", async () => {
    try {
      await api("POST", "/admin/users", { username: name.value.trim(), password: password.value, is_admin: adminBox.checked });
      await reload();
    } catch (error) { report(error); }
  }));
  box.append(form);
}

function drawGroups(box, groups, rooms, users, reload, report) {
  box.textContent = "";
  for (const group of groups) {
    const panel = el("section", "panel");
    const name = el("input");
    name.type = "text";
    name.maxLength = 40;
    name.value = group.name;
    const roomChecks = el("div", "checks");
    const roomBoxes = rooms.map((room) => {
      const label = el("label");
      const box_ = el("input");
      box_.type = "checkbox";
      box_.value = String(room.id);
      box_.checked = group.room_ids.includes(room.id);
      label.append(box_, " " + room.name);
      roomChecks.append(label);
      return box_;
    });
    const userChecks = el("div", "checks");
    const userBoxes = users.map((user) => {
      const label = el("label");
      const box_ = el("input");
      box_.type = "checkbox";
      box_.value = String(user.id);
      box_.checked = group.user_ids.includes(user.id);
      label.append(box_, " " + user.username + (user.is_admin ? " (admin)" : ""));
      userChecks.append(label);
      return box_;
    });
    const actions = el("div", "row");
    actions.append(button("Save group", "", async () => {
      try {
        await api("PUT", `/admin/groups/${group.id}`, {
          name: name.value.trim(),
          room_ids: roomBoxes.filter((b) => b.checked).map((b) => Number(b.value)),
          user_ids: userBoxes.filter((b) => b.checked).map((b) => Number(b.value)),
        });
        await reload();
      } catch (error) { report(error); }
    }));
    actions.append(button("Delete group", "danger", async () => {
      if (!confirm(`Delete the group "${group.name}"?`)) return;
      try { await api("DELETE", `/admin/groups/${group.id}`); await reload(); } catch (error) { report(error); }
    }));
    panel.append(el("label", "", "Group name"), name, el("label", "", "Rooms"), roomChecks, el("label", "", "Accounts"), userChecks, actions);
    box.append(panel);
  }
  const form = el("div", "toolbar");
  const newName = el("input");
  newName.type = "text";
  newName.maxLength = 40;
  newName.placeholder = "New group name";
  form.append(newName, button("Add group", "", async () => {
    try {
      await api("POST", "/admin/groups", { name: newName.value.trim() });
      await reload();
    } catch (error) { report(error); }
  }));
  box.append(form);
}

// Pages, navigation and session

function route() {
  const [path, search = ""] = location.hash.replace(/^#\/?/, "").split(/\?(.*)/s);
  const [head, arg] = path.split("/").filter(Boolean).map(decodeURIComponent);
  const query = new URLSearchParams(search);
  // The older addresses still work, so bookmarks do not break
  if (head === "dashboard") return { name: "dashboard", query };
  if ((head === "camera" || head === "control") && arg) return { name: "camera", guard: arg, query };
  if (head === "events" || head === "motion") return { name: "events", query };
  if (head === "settings" || head === "admin") {
    const known = Object.prototype.hasOwnProperty.call(SETTINGS_SECTIONS, arg || "");
    return { name: "settings", section: known ? arg : "storage", query };
  }
  return { name: "dashboard", query };
}

function highlightNav(name) {
  for (const link of document.querySelectorAll("nav a[data-route]")) {
    link.classList.toggle("current", link.dataset.route === name);
  }
}

function stopDashboard() {
  dashboardRefresh = null;
}

function renderPage() {
  if (!layout) return;
  stopUpdateWatch();
  stopCameraPage();
  stopDashboard();
  eventsRefresh = null;
  hideNotifPanel();
  renderToken++;
  view.textContent = "";
  const current = route();
  highlightNav(current.name === "camera" ? "cameras" : current.name);
  if (current.name === "dashboard") renderDashboard();
  else if (current.name === "camera") renderCamera(current.guard, current.query);
  else if (current.name === "events") renderEvents(current.query);
  else if (current.name === "settings") renderSettings(current.section);
  else renderCameras(current.query);
}

async function logOut() {
  try { await api("POST", "/logout"); } catch (error) { /* the cookie is cleared either way */ }
  showLogin("You have logged out.");
}

function layoutKeyOf(data) {
  return JSON.stringify({
    rooms: data.rooms,
    cameras: data.cameras.map((c) => ({
      guard_id: c.guard_id,
      label: c.label,
      room_id: c.room_id,
      general_view: c.general_view,
      online: c.online,
      removed: Boolean(c.removed),
      motion_sensitivity: c.motion_sensitivity,
      recording: c.recording,
      moving: c.moving,
      desired_recording: c.desired_recording,
      desired_resolution: c.desired_resolution,
      hasSnapshot: c.snapshot_at !== null,
      last_event_at: c.last_event_at,
    })),
  });
}

function motionKeyOf(data) {
  return JSON.stringify(data.cameras.map((c) => [c.guard_id, c.last_event_at, c.last_motion_at]));
}

function showLogin(message, needsSetup = false) {
  me = null;
  layout = null;
  stopUpdateWatch();
  stopCameraPage();
  document.body.classList.remove("signed-in");
  if (footagePlayer) footagePlayer.hide();
  $("nav").hidden = true;
  $("bell").hidden = true;
  $("session").hidden = true;
  stopDashboard();
  hideNotifPanel();
  view.textContent = "";
  const box = el("section", "login panel");
  box.append(el("h2", "", "Log in"));
  if (message) box.append(el("p", "warn", message));
  if (needsSetup) {
    const setup = el("p", "muted", "No admin account exists yet. ");
    const link = el("a", "", "Create it on the setup page");
    link.href = "/admin";
    setup.append(link);
    box.append(setup);
  }
  const form = el("form");
  const user = el("input");
  user.type = "text";
  user.name = "username";
  user.autocomplete = "username";
  user.value = "admin";
  user.maxLength = 40;
  const pass = el("input");
  pass.type = "password";
  pass.name = "password";
  pass.autocomplete = "current-password";
  pass.placeholder = "Password";
  const submit = button("Log in", "", () => {});
  submit.type = "submit";
  const error = el("div", "status alert", "");
  form.append(el("label", "", "Username"), user, el("label", "", "Password"), pass, submit, error);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    submit.disabled = true;
    try {
      const reply = await api("POST", "/login", { username: user.value.trim(), password: pass.value });
      me = { username: reply.username, is_admin: reply.is_admin };
      sessionEndsAt = reply.expires_at * 1000;
      showSession();
      await loadLayout(true);
      if (!location.hash) location.hash = "#/dashboard";
      else renderPage();
    } catch (failure) {
      error.textContent = failure.message;
      submit.disabled = false;
    }
  });
  box.append(form);
  view.append(box);
  setTimeout(() => pass.focus(), 0);
}

function showSession() {
  document.body.classList.add("signed-in");
  $("nav").hidden = false;
  $("bell").hidden = false;
  $("nav-settings").hidden = !isAdmin();
  updateSessionText();
  refreshNotifications();
}

function updateSessionText() {
  if (!me) return;
  const left = sessionEndsAt - Date.now();
  if (left <= 0) {
    showLogin("Your session ended. Log in again.");
    return;
  }
  const minutes = Math.floor(left / 60000);
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  const text = hours ? `${hours} h ${rest} min left` : `${rest} min left`;
  $("session-text").textContent = `${me.username} · ${text}`;
  // The extend prompt pops up only when the session is close to its end
  $("session").hidden = left > SESSION_PROMPT_MS;
}

async function loadLayout(force = false) {
  try {
    const next = await api("GET", "/layout");
    me = next.user;
    $("nav-settings").hidden = !isAdmin();
    const first = layout === null;
    const key = layoutKeyOf(next);
    const motionKey = motionKeyOf(next);
    const changed = key !== layoutKey;
    const motionChanged = motionKey !== lastMotionKey;
    layout = next;
    setStatus(`Updated ${new Date().toLocaleTimeString()}`);
    const name = route().name;
    const active = document.activeElement;
    const typing = view.contains(active) && ["INPUT", "SELECT", "TEXTAREA"].includes(active.tagName);
    // Settings reloads itself after its own actions, and a page is never rebuilt under a field in use.
    // The keys stay old in that case, so the change is picked up by a later poll.
    if (!force && !first && (name === "settings" || typing)) return;
    layoutKey = key;
    lastMotionKey = motionKey;
    // A new detection reloads the open event list; other changes rebuild the page
    if (force || first || changed || (motionChanged && name !== "cameras" && name !== "dashboard")) renderPage();
    else if (motionChanged && eventsRefresh) eventsRefresh();
  } catch (error) {
    if (error.status === 401) {
      showLogin(me ? "Your session ended. Log in again." : "");
    } else {
      setStatus(error.message, true);
    }
  }
}

$("logout").addEventListener("click", logOut);

$("extend").addEventListener("click", async () => {
  try {
    const reply = await api("POST", "/session/extend");
    sessionEndsAt = reply.expires_at * 1000;
    updateSessionText();
    setStatus("Session extended.");
  } catch (error) {
    setStatus(error.message, true);
    showLogin("Your session ended. Log in again.");
  }
});

window.addEventListener("hashchange", () => {
  if (footagePlayer) footagePlayer.hide();
  renderPage();
});

async function start() {
  try {
    const status = await api("GET", "/admin/status");
    if (status.logged_in) {
      me = { username: status.username, is_admin: status.is_admin };
      sessionEndsAt = status.expires_at * 1000;
      showSession();
      if (!location.hash) location.hash = "#/dashboard";
      await loadLayout(true);
    } else {
      showLogin("", !status.configured);
    }
  } catch (error) {
    setStatus(error.message, true);
  }
}

start();
setInterval(() => { if (me) loadLayout(); }, LAYOUT_POLL_MS);
setInterval(() => { if (me) refreshSnapshots(); }, SNAPSHOT_POLL_MS);
setInterval(updateSessionText, SESSION_TICK_MS);
dashboardTimer = setInterval(() => {
  if (me && dashboardRefresh && route().name === "dashboard") dashboardRefresh().catch(() => {});
}, DASHBOARD_POLL_MS);
