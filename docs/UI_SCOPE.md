# Viewer redesign: scope for the next development worker

Written 2026-12-21 from the owner's decisions in the UI design talk. Read `CLAUDE.md` and the newest entry in `docs/HANDOFF.md` first. Status is tracked in the Notion Roadmap, and this file is the specification.

## 1. Goal

Replace the rooms-and-gestures viewer with a structure where every function is one visible click away: a dashboard as the first page, one page per camera with a live picture and a YouTube-style day timeline, and one Settings place for all admin tools. The owner works mostly from a laptop, so laptop screens come first and phones must still work.

## 2. Constraints

- The viewer stays one vanilla JavaScript page (`viewer/index.html`). No build step, no external libraries, no CDN: the server runs on a home LAN. Charts are inline SVG and CSS.
- English only.
- Every new read endpoint filters by the account's groups with the helpers `/layout` already uses (`visible_room_ids`, `require_camera_access`). Storage figures are admin only and enforced on the server, not only hidden in the page.
- Every new endpoint gets server tests, including group filtering and the admin-only rule.
- The Android app cannot be compiled in the sandbox. Say so in any report about Guard changes.
- Branch first. Commit and push only when the owner asks. Do not change `README.md`.
- Code comments do not refer to the owner and are not numbered.

## 3. Structure

Hash routes, with query strings, so `route()` must learn to parse `?...`:

- `#/dashboard`: the default page after login, once built (until then `#/cameras`).
- `#/cameras`
- `#/camera/<guard_id>?t=<epoch>`
- `#/events?camera=&room=&from=&to=&min_score=`
- `#/settings/<section>`

Navigation is a left sidebar at 900 px and wider (Dashboard, Cameras, Events, Settings, Log out at the bottom) and a bottom bar below that. A notification bell with an unread count sits in the top bar on every page. The extend-session prompt (last 30 minutes) already exists.

Remove: the double-tap action menu and the single-click delay (`CLICK_DELAY_MS`), the "Server panel" link, the separate room page level and the Admin tab. Keep `/admin` only for first-time setup (creating the admin password), with a link to the viewer.

## 4. Pages

### 4.1 Dashboard

Fixed layout now. Choosable tiles are later scope.

Top row, four statistic cards:

- **Cameras online**: a ring gauge, "3 of 4".
- **Storage** (admin only): a segmented loading strip with used against the limit, and the forecast. Below the quota the forecast reads "full in about N days". At the quota it reads "keeps about N days of footage". The rate is the average footage added per day over the last 7 days. Without a quota, show only the used size.
- **Incidents today against yesterday**: two bars and an hourly sparkline. A small donut for incidents by camera is allowed inside this card, and should be skipped if it crowds the card.
- **Last motion per camera**: one row per camera with a "time since" strip.

Below: a 24-hour motion strip per camera, then the most recent incidents as square tiles (same tile as the Events page), and a notifications column on the right. Admins also see the Home and Away switch (section 5.5).

Every number is a doorway, and hover shows the exact value:

- Cameras online opens `#/cameras` with offline cameras first.
- Incidents opens `#/events?day=today`.
- Storage opens `#/settings/storage`.
- A last-motion row opens `#/camera/<id>?t=<that moment>`.
- An hour in a 24-hour strip opens the camera page at that hour.
- An incident tile opens the pop-up player.
- A notification row opens the pop-up player for motion, and the camera page for offline, online and movement.

Game-style visuals (rings, segmented strips, bars that animate on load) must respect `prefers-reduced-motion`.

### 4.2 Cameras

One page. Rooms are section headings, and each camera is a tile with its snapshot, name and online state. One click opens the camera page. A camera tile whose room general view is offline follows the existing rule (show another online camera of the room, or a message).

### 4.3 Camera page

Left: one player area that shows the live snapshot (existing 2-second refresh) by default and recorded footage after a click on the timeline, with a "Live" button to return. Under it, the day timeline. Right: a side panel with the controls that now live on the control page (recording pause, size, sensitivity for admins), camera information and the incidents of the day.

Timeline bar:

- Axis is the viewer's local day, 00:00 to 24:00, with arrows and a date input to change the day.
- Filled blocks are recorded segments. Empty stretches are gaps, where the phone was offline or paused.
- Incidents are amber marks above the bar. Hovering a mark shows its strongest-movement picture.
- Click or drag to seek. A marker shows the playhead.

Playback v1 plays the one-minute files one after another: two `<video>` elements that alternate, the next one preloaded and swapped at the end of the current one. A short hitch at each minute boundary is expected. In a gap, jump to the next segment. Keep the engine behind a small interface (load a day, seek to a time, play, pause, current time) so the seamless engine in section 8 can replace it without touching the bar.

Keyboard, following YouTube and ignored while typing in a field: Space or K pause, J and L jump 10 s back and forward, Left and Right arrows step 5 s, F full screen, M mute.

### 4.4 Events

Filters: camera, room, day range, minimum score. Two views, as now: details and grid (remembered in `localStorage`). The grid uses square equal tiles: the incident picture as an absolutely positioned `<img loading="lazy">` with `object-fit: cover`, a dark gradient for legibility, and the time, score and duration written over it. A tile click opens the pop-up player, which already exists (`createPlayer`). Add to the pop-up: "Open in timeline", "Keep" (admin), "Download" and "Delete" (admin).

### 4.5 Settings

One place for every admin tool: the union of the viewer's current Admin tab and the `/admin` page, so nothing is lost. Sections: storage and alerts (quota, ntfy, Telegram, alert score, incident gap), cameras and rooms (setup, pairing codes, remove), accounts and groups, and the server (update button with logs, session). Admin only. The server already enforces this with `require_admin`.

## 5. Server changes

### 5.1 Incidents

Group the events of one camera into an incident when the gap between one event's end and the next event's start is at most `incident_gap_seconds` (a setting in Settings, default in section 9).

`GET /incidents?guard_id=&room_id=&from=&to=&min_score=&limit=&before=` returns `{id, guard_id, started_at, ended_at, event_count, max_score, picture_event_id}` for each, newest first. The `id` is the id of the first event. The Events page, the dashboard and the statistics all count incidents, so the numbers match.

### 5.2 Incident pictures

`GET /guards/{id}/events/{event_id}/picture` returns a JPEG. Order of preference: the strongest-movement frame sent by the phone (section 6), otherwise a frame the server extracts with ffmpeg from the covering segment at the middle of the event, cached under `data_dir/event_pictures/`. The fallback frame is an approximation of the strongest frame, and it works for events that already exist. Return 404 when no footage covers the event, and the tile falls back to its gradient.

`POST /guards/{id}/events/{started_at}/picture` takes the phone's JPEG with the device token. It is idempotent, because events are unique per camera and start time.

### 5.3 Statistics

`GET /stats?day_start=<epoch>` (the client sends its local midnight) returns incidents today and yesterday, the hourly counts for both, cameras online and total, last motion per camera, and the activity strip per camera (24 buckets). `storage` (used, quota, protected, forecast) is present only for admins. "Last motion" comes from the `events` table.

### 5.4 Notifications

A table `notifications (id, created_at, kind, guard_id, ref_id, title, message, muted)`. Kinds: `motion` (event score at or above the alert score), `movement` (the first report only, as the push rule works now), `offline` and `online`. Record each one in the same code path that calls `send_alert`.

Offline detection is a background check every 30 s of `heartbeats.last_seen` against `ONLINE_WINDOW_S` (120 s), with a small state table so each transition is recorded once. Apply a start-up grace period of one online window, so a server restart does not report every camera offline.

Unread tracking is one stored value per account (the last seen notification id). `GET /notifications?limit=` returns the items the account may see, plus the unread count. `POST /notifications/seen` takes `{up_to_id}`. Viewer accounts see their own cameras' notifications in the app and get no push, as decided.

### 5.5 Home and Away

A setting `alerts_mode`, `away` by default. `PUT /admin/alerts-mode` is admin only. In `home`, `send_alert` does not push, and the notification is still recorded with `muted = 1`. Recording is unaffected.

### 5.6 Protect and download

Add `segments.protected INTEGER NOT NULL DEFAULT 0`, with a migration the way earlier columns were added (see the database set-up in `main.py`). `PUT /admin/guards/{id}/protect` takes `{from, to, protected}` and sets the flag on the segments overlapping the range, so one call protects an incident. `enforce_quota` skips protected segments, but their size still counts toward the total. `GET /guards/{id}/segments/{seg}/video?download=1` adds a `Content-Disposition: attachment` header. An incident that spans two segments downloads as one file per segment, and joining them belongs to the seamless goal.

### 5.7 Smaller items

- `GET /guards/{id}/timeline?from=&to=` returns the segments and incidents of a window, so a day view does not load every segment and event.
- `/layout` gets `last_event_at` from the `events` table (section 10, first item).

## 6. Guard change: strongest-movement frame

`MotionEventTracker` already tracks `peakScore`, but the frame is not kept, and the event record only carries the score. While an event runs, keep the JPEG of the highest-scoring analysis frame (`SnapshotSender` already converts NV21 frames to JPEG). When the event ends, upload it to the picture endpoint in section 5.2, and queue it like events so an outage does not lose it. Keep pure logic (choosing the peak frame) in a JVM-testable file, with tests. This cannot be compiled or run in the sandbox, so it needs a device test on the Poco. The server fallback in section 5.2 means the viewer does not wait for it.

## 7. Build order

Each slice touches the server and the viewer and is tested before the next one starts.

1. **Shell**: routes with queries, sidebar and bottom bar, Cameras page, removal of the gesture menu and the Server panel link, Settings with the merged admin tools. Done when every function is reachable by visible clicks only.
2. **Incidents and pictures**: sections 5.1 and 5.2 with the ffmpeg fallback, and the Events page with square picture tiles and the pop-up additions that do not need later slices.
3. **Camera page**: sections 4.3 and 5.7 (the timeline endpoint), the playback v1 engine and the keyboard shortcuts.
4. **Notifications**: section 5.4 and 5.5, the bell, and the Home and Away switch.
5. **Dashboard**: sections 4.1 and 5.3. Switch the default route to `#/dashboard`.
6. **Protect and download**: section 5.6 and the pop-up buttons.
7. **Guard peak frame**: section 6.

## 8. Out of scope

- **Seamless playback** is a future goal. The idea is to remux the one-minute files with `ffmpeg -c copy` into one stream (HLS or fragmented MP4) so the bar plays without a hitch. Keep the playback interface in section 4.3 clean for it.
- Choosable dashboard tiles, AI chat, phone actions (flashlight, loud sound, speaking), live video (Phase 5), a redesign of `/admin`, a native app and physical-access protection.

## 9. Owner to confirm

These defaults are proposals. Build with them, and change them if the owner says so.

- Incident gap: 2 seconds, adjustable in Settings (60 seconds until 2026-12-27).
- The statistics count incidents, not raw events.
- Storage strip turns amber at 80 % of the quota and red at 95 %.
- Protected clips beyond the quota: keep them, warn the admin on the dashboard, and still accept new uploads.
- Protect is admin only. Download is open to any account that can see the camera.
- Home and Away: the switch is admin only, and the default is Away.
- Offline and online notifications also push to the admin while Away.
- A "day" is the viewer's local day.

## 10. Known issues found in the code

- `/layout` returns `last_motion_at` from the `movements` table (phone movement), and `motionKeyOf` in the viewer uses it to decide when to reload the open event list. A new detection therefore may not refresh the list. Verify with a test, then add `last_event_at` from `events` and use that.
- `enforce_quota` deletes the oldest segments with no exceptions. Protection must change it.
- The viewer polls `/layout` every 10 s and snapshots every 2 s whatever view is open. The Roadmap item "refresh only the open view" belongs with the dashboard slice: poll `/stats` and `/notifications` only while the dashboard is open.

## 11. Verification

- Server: `cd server && .venv/bin/python -m pytest -q -p no:cacheprovider`. The count after the 2026-12-21 fixes is 169 passing.
- Viewer: extract the script and run `node --check`, then load the page in Chromium (Playwright is installed in the sandbox) with seeded data, at a laptop width and a phone width, and look at screenshots.
- Guard: the pure JVM tests (35 passing after the 2026-12-21 fixes). The Android app is not compiled.
- When a slice finishes: update the Notion Roadmap, and write the handoff entry when the owner says `handoff`.
