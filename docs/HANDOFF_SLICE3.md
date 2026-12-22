# Handoff: Slice 1 QA fixes, Slice 2, and Slice 3 (2026-12-22)

Done:
- Applied Guard fixes from `CLAUDE_WORK.txt`: `android:configChanges` in `guard/app/src/main/AndroidManifest.xml`, setup draft state preservation, `onStart` Surface reattachment, landscape aspect sizing and `Matrix` rotation transform in `guard/app/src/main/java/dev/onlyguarder/guard/MainActivity.kt`, and resilient preview/camera recovery in `guard/app/src/main/java/dev/onlyguarder/guard/SegmentRecorder.kt`.
- Completed Slice 2 (Incidents and pictures): `incident_gap_seconds` setting, `GET /incidents` grouping and filtering, `POST /guards/{id}/events/{started_at}/picture`, `GET /guards/{id}/events/{event_id}/picture` (phone upload preferred, cached `ffmpeg` midpoint fallback), `GET /guards/{id}/events/{event_id}/video` exact-duration clip extraction, `removed` cameras and `last_event_at` in `/layout`, sidebar brand placement, and Events page filters, details thumbnails, and square picture tiles in `viewer/index.html`.
- Completed Slice 3 (Camera page): `GET /guards/{id}/timeline?from=&to=` in `server/app/main.py` with group access checks, plus the `#/camera/<id>?t=<epoch>` day timeline bar, dual-`<video>` Playback v1 engine, incident hover preview tooltips, `"Open in timeline"` in the Events pop-up player, and YouTube-style keyboard shortcuts (`Space`/`K`, `J`, `L`, `ArrowLeft`, `ArrowRight`, `F`, `M`) in `viewer/index.html`.
- Added server tests in `server/tests/test_footage.py` and `server/tests/test_incidents.py`.

Verified:
- `viewer/index.html` and `server/app/admin.html` JavaScript syntax passes `node --check`.
- Server test suite (`server/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --ignore=tests/test_update.py`) run after all code edits (see final count below).

Not verified:
- Android app was not compiled or run in the sandbox (no Gradle write access / device test on the Poco).
- `tests/test_update.py` (6 Linux `bash` tests) and the 3 real-`ffmpeg` tests in `tests/test_footage.py` could not run on Windows without `ffmpeg` and Linux `bash`.
- Viewer UI was not visually inspected in Chromium/Playwright (Playwright is not installed in the Windows environment).

Pending:
- Slice 4: Notifications (`notifications` table, offline/online transition watcher, `GET /notifications`, `POST /notifications/seen`, bell in top bar) and Home/Away (`alerts_mode`, `PUT /admin/alerts-mode`).
- Slice 5: Dashboard (`GET /stats`, `#/dashboard` default route).
- Slice 6: Protect and download (`segments.protected`, `PUT /admin/guards/{id}/protect`, `?download=1`, `"Keep"` and `"Download"` pop-up buttons).
- Slice 7: Guard peak-frame upload (`MotionEventTracker` JPEG capture and upload).

Next step:
- Compile and test the Guard app on a device, run the full server suite including `ffmpeg` and `test_update.py` on Linux, visually check `#/events` and `#/camera/<id>` in a browser, and then start Slice 4 (Notifications + Home/Away).

Open question:
- Section 9 defaults in `docs/UI_SCOPE.md` still await final owner confirmation.
