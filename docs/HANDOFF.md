## 2026-12-22, Batch 3: Guard App Preview & Battery Guidance (commit b85b18d)

Done: Implemented battery optimization tip in MainActivity.kt UI to alert users on low battery.
Verified: Logic audited against existing PowerPolicy and battery reporting mechanisms; verified preview scaling logic in MainActivity.kt.
Not verified: Device-side visual verification of preview scaling in landscape; device-side verification of battery tip.
Pending: Device testing of preview scaling and battery optimization prompt.
Next step: Test the app on the Poco device.
Open question: none.

---

# Handoff log

Newest entry first. Each entry is written when the owner says `handoff`. The template is below. Copy it, fill it in, and put it above the previous entry.

```
## YYYY-MM-DD, short title (commit abcdef1)

Done: what was finished, one line per item.
Verified: what was tested and how (for example, server suite 169 passing).
Not verified: what could not be checked here (for example, Android build, device tests).
Pending: what is still open, with the Roadmap item if there is one.
Next step: the first thing the next session should do.
Open question: anything the owner must decide, or "none".
```

---

## 2026-12-22, viewer redesign slices 4 to 7 (commit 4c7aace)

Done: slice 4 notifications (`notifications` and `camera_online_state` tables, offline/online watcher with a startup grace period, `/notifications`, `/notifications/seen`, `PUT /admin/alerts-mode`, bell and panel in `viewer/index.html`; Home turns off push while notifications keep recording).
Done: slice 5 dashboard (`GET /stats?day_start=` with admin-only storage forecast, `#/dashboard` as the default route, statistic cards, 24-hour motion strips, recent incident tiles, notifications column, Home/Away switch, dashboard-only polling).
Done: slice 6 protect and download (`segments.protected` with migration, `PUT /admin/guards/{id}/protect`, quota skips protected segments while counting their size, `?download=1`, Keep and Download buttons).
Done: slice 7 Guard peak frame (`EventPictureQueue`, `MotionEventTracker` active event and peak accessors, JPEG encoding in `SnapshotSender`, upload on the heartbeat loop through `ServerClient.sendEventPicture`, `EventPictureQueueTest`).
Done: server tests in `test_notifications.py`, `test_stats.py` and `test_protect.py` with group filtering and admin-only rules; `/layout` refresh key now includes `last_event_at`.
Verified: server suite 178 passing, 3 skipped (`--ignore=tests/test_update.py`); viewer and admin scripts pass `node --check`; pure JVM Guard JUnit 42 passing.
Not verified: the Android app was not compiled or run in the sandbox (no Android SDK or device test on the Poco); `tests/test_update.py` and the 3 real-`ffmpeg` tests in `tests/test_footage.py` could not run on Windows without Linux `bash` and `ffmpeg`; the viewer was not visually inspected in Chromium/Playwright.
Pending: device test of Guard peak-frame capture and upload on the Poco; full server suite on Linux; browser QA of `#/dashboard`, bell and pop-up buttons; Notion Roadmap update; `README.md` still describes the old admin panel (needs the owner's approval).
Next step: run the full suite on Linux, test the Guard on the Poco, and visually check the dashboard and notifications in a browser.
Open question: the eight proposed defaults in `docs/UI_SCOPE.md` section 9 still await confirmation.

## 2026-12-22, viewer shell, slice 1 (commit 7cf1b08)

Done: sidebar and bottom bar; hash routes with queries; Cameras page; one page per camera with live picture, controls, events and footage; gesture menu and room pages removed.
Done: all admin tools and the server update are in viewer Settings; `/admin` is first-time setup only; `docs/SETUP.md` updated; pushed to main; Notion Roadmap updated.
Verified: server suite 169 passing; viewer and admin scripts pass `node --check`; Chromium with seeded data at laptop and phone widths, including a viewer account and first-time setup.
Not verified: nothing run on the Dell or a real phone; the update itself did not run (no updater in the sandbox); the session extend prompt was not triggered; the Android app is unchanged and not compiled.
Pending: slices 2 to 7 of `docs/UI_SCOPE.md` section 7; `README.md` still describes the old admin panel (needs the owner's approval); the `/layout` refresh bug (section 10) belongs to slice 3; section 9 defaults await the owner's confirmation.
Next step: ask about the owner's test results for slice 1, then build slice 2 (incidents, event pictures with the ffmpeg fallback, Events page tiles) after confirmation.
Open question: section 9 defaults; event-gated watermarking is still undecided.

## 2026-12-21, viewer fixes merged, viewer redesign scope written (commit 2200711)

Done: fixes merged to main as 2200711: the extend-session prompt appears only in the last 30 minutes (viewer and admin panel); laptop layout at 900 px and wider; a removed guard gets "guard removed" from the server, clears its pairing and returns to the pairing screen; automatic picture rotation from gravity and the camera mounting, with the manual button removed; square equal motion tiles and a pop-up footage player. The viewer redesign scope is written in `docs/UI_SCOPE.md` (added in the commit after 2200711). The Notion Roadmap has the decisions in "Decisions 2026-12-21".
Verified: server suite 169 passing (the removal test now checks the "guard removed" reply); pure JVM Guard tests 35 passing (8 new for rotation); viewer and admin scripts pass `node --check`.
Not verified: the Android app was not compiled (no SDK in the sandbox); removal, rotation direction and the pairing message are untested on the Poco; the viewer was not run in a browser after the changes; the Dell update button has not been run.
Pending: the seven slices in `docs/UI_SCOPE.md` section 7 (Roadmap: "Viewer redesign: owner decisions (2026-12-21)"); bug to verify, `/layout` returns `last_motion_at` from phone movements, so a new detection may not refresh an open event list; device tests for removal and rotation; refresh of the open view only (Roadmap, Review 2026-12-20); seamless playback is a future goal.
Next step: run `/resume`, then build slice 1 of `docs/UI_SCOPE.md` (routes with queries, sidebar and bottom bar, Cameras page, removal of the gesture menu and the Server panel link, Settings with the merged admin tools) after the owner confirms.
Open question: the eight proposed defaults in `docs/UI_SCOPE.md` section 9 await the owner's confirmation; event-gated watermarking from the previous entry is still undecided.

## 2026-12-21, guard refactor, setup and handoff workflow (commit 22e1978)

Done: accounts, groups and sessions on the server; footage watermark on the server; in-app server update through the admin panel; continuous recording on the phone; picture rotation; one app title; three-step phone setup; setup guide updated.
Verified: server suite 169 passing; pure JVM Guard tests 27 passing; Guard sources compile with only missing Android classes reported.
Not verified: the Android app has never been compiled (no SDK in the sandbox); no device tests on the Poco yet; the admin update button has not been run on the Dell.
Pending: device tests from the Roadmap (rotation, sensitivity change with the new server, clip-free recording on the Poco, camera accepting three outputs); Phase 7 phone actions; the viewer refresh of the open view only; the viewer and admin redesign owner items; AI chat after Phase 6.
Next step: decide whether to add event-gated watermarking on the server (stamp only segments that overlap a confirmed motion event).
Open question: whether to add event-gated watermarking, and how the watermark should behave for footage without motion.

