# OnlyGuarder: instructions for agents

Read this file first, then the newest entry in `docs/HANDOFF.md`. Together they describe the project and where work stopped. Do not rely on earlier chats for facts that are not here.

## What the project is

OnlyGuarder is a personal, non-commercial home security system. Old Android phones record the house and send footage to a home server. A viewer and an admin panel show the footage. It is not for sale. Since version 1.0, strangers may run it too, so an update must never break a home that nobody here can reach.

## Folder map

- `guard/`: the Android app that records and uploads (Kotlin, minSdk 24, targetSdk 34). The UI is built in code with Jetpack Compose, with no XML layouts. `GuardUi.kt` holds the pages, `Parts.kt` their parts and `Look.kt` the colours and signs, which a test compares with `viewer/index.html`. Debug builds have the id `dev.onlyguarder.guard.test` and stand beside the installed app.
- `viewer-app/`: the Android app that shows the viewer on phones (Kotlin, minSdk 26, ZXing for QR codes as the only library). It answers all requests of the viewer page itself, pairs the phone with the home (`Pairing.kt`, `PairedHome.kt`), and gets alerts (`Alerts.kt`) and the offline alarm (`Silence.kt`). `HomeLine.kt` holds its only connection to the introducer. `OwnPages.kt` holds the pages that the app draws itself, `Parts.kt` their parts and `Look.kt` the theme, which the viewer page tells the app. `viewer-app/device-test/` tries it on a phone.
- `server/`: FastAPI and SQLite on the home server. `server/app/main.py` holds the API, `server/install.sh` and `server/update.sh` the installer and updater (it runs as root and works only in `/var/lib/onlyguarder-update`, never in the data folder), `server/tests/` the tests.
- Updates of the server: `server/release.py` builds the package of a release and finds and loads the newest one, `server-release.yml` publishes it for tags `server-vX.Y.Z`, and `server/update.sh` installs it. An admin can choose the newest commit of main instead, which is also used while nothing was released. What a home does not need is in `LEFT_OUT` of `release.py`. The tests of the server run at home from the package, so they must not need a file outside of it. `server/tests/install/prove.py` proves a first installation, an update and a rollback in CI. Like `prove.py` of the separation, it never runs on a computer that is kept.
- `viewer/index.html`: the viewer, one vanilla JavaScript page. `viewer/tests/` opens it in a real browser: `home.py` starts a throwaway server with drawn cameras, and every test also fails when the page throws an error, breaks the rules of `page_rules` in `main.py`, or the server answers with one that the test did not name. `test_look.py` measures every page in the new look and the player on ten sizes, and the contrast of every text in both themes. The colours and rules of the look are in `docs/DESIGN.md`. `pictures.py` makes the pictures of the documents from drawn rooms, so run it again when the look changes.
- `introducer/`: the Cloudflare Worker that the home server connects to. `introducer/setup.js` puts it into the owner's Cloudflare account, and `introducer/test/` holds the tests. `introducer/service.py` and `service.js` do the same inside the separate service, for the button in the viewer. `introducer/steps.js` holds what both ways have in common, and `service.js` describes the messages at `/outside/progress`. `introducer/page/` is the web page that pairs computers, and `viewer/tests/test_pairing_page.py` tries it in a real browser. A change in `introducer/src` or `introducer/page` needs a new run of the setup.
- The separate service for the setup of the introducer from the viewer: `server/introducer-service.sh` registers it, but only once `introducer/service.py` exists. `server/tests/separation/prove.py` proves in CI that it and the line service cannot reach the footage. It changes the whole system, so never run it on the home server or on a computer that is kept.
- The login with a fingerprint: `server/app/fingerprint.py` describes the messages, and `Fingerprint.kt` in the Viewer app holds the key and signs. Both are tested with `server/tests/fingerprint_example.json`. It replaces the password and the code only for the login, never before a sensitive change. `GuardFingerprint.kt` opens the lock of the Guard with a key of its own. `viewer-app/device-test/finger.py` tries both on an emulator.
- `FocusPause.kt` in the Guard keeps a search for the focus from beginning a motion event.
- The rules of pairing exist three times: `server/app/pairing.py`, `introducer/page/pairing.js` and `Pairing.kt`. All three are tested with `server/tests/pairing_example.json`.
- The checksum of the introducer's code exists twice: `introducer/steps.js` and `server/app/introducer_build.py`. Both are tested with `server/tests/build_example.json`.
- The setup of the introducer from the viewer: `server/app/introducer_setup.py` holds its state, takes the steps at `/outside/progress`, compares the checksum after an *Update* and tells the admins. A test compares its steps and reasons with those in `service.js`. The two addresses at Cloudflare exist twice, in `viewer/index.html` and `Cloudflare.kt`, and `CloudflareTest` compares them.
- Video from outside, the part at home: `server/app/remote.py` describes the messages, holds the switch and the list `ALLOWED` of what works from outside, and `server/app/entrance.py` takes the HTTPS. `server/line/service.py`, the line service, holds the connections with the phones as a user of its own and cannot read them. `server/line-service.sh` registers it, started by `introducer-service.sh`, and `server/line/prepare.sh` loads its packages. A new request of the server belongs in `ALLOWED` or in `ONLY_AT_HOME` of `test_remote.py`. The design is in `docs/HOW_IT_WORKS.md`.
- Video from outside, the part in the Viewer app: `HomeServer.kt` asks at home first and then through `Outside.kt`, which signs the request, opens the line and signs the login. `LinePage.kt` holds the connections in an invisible web view with `assets/line.js`, `Tunnel.kt` orders the pieces, and `SecureStream.kt` and `HomeHttps.kt` speak HTTPS inside. Both ways have logins of their own. The signed messages are tested on both sides with `server/tests/remote_example.json`. In `viewer/index.html`, a button in the settings shows outside only with the class `works-outside`. `viewer-app/device-test/outside.py` tries the complete way.
- Smooth live video, outside only: `server/app/live.py` describes the requests and runs one ffmpeg for each phone, and `createLiveView` in `viewer/index.html` shows it. At home, and without a decoder, the page shows single pictures. `server/tests/live_viewer.py` plays a camera and a viewer, and `server/tests/measure_live.py` measures the load and slow lines on a Linux computer.
- The offline alarm: `server/app/offline_alarm.py` seals it in advance, and `introducer/src/alarms.js`, which describes the messages, sends it when home is silent.
- The messages of the alerts exist twice: `server/app/alerts.py`, which describes them, and `AlertMessages.kt`. Both are tested with `server/tests/alert_example.json`.
- Telegram, the second way for alerts: `server/app/telegram.py` checks the token of the bot and finds the chat by a code that works once. `Telegram.kt` makes the two kinds of addresses that the app may open. ntfy ended on 2026-12-30.
- The setup guide in the viewer: `server/app/guide.py` reads the state of every step and sends a newly paired phone its two tests. The words are in `viewer/index.html`.
- `docs/SETUP.md`: the beginner setup guide. `docs/HANDOFF.md`: handoff log. For visitors: `docs/HOW_IT_WORKS.md` (the design and its risks), `docs/RESULTS.md` (the trials) and `docs/PLANS.md` (what may come). A change of the design or of a protection changes the first one too. `docs/RELEASE_1_PLAN.md` holds the way to version 1.0.
- `CHANGELOG.md`: what is new for people. The release workflows take the text of a release from it with `.github/release_notes.py`, and stop when the version has no part there or is still marked *not released yet*.
- `.github/workflows/`: `ci.yml` runs the tests of the server and the introducer, runs those of the server once more from its package, proves the separation and the installation, and builds both apps; `guard-release.yml` publishes the Guard for tags `vX.Y.Z`, `viewer-release.yml` the Viewer app for tags `app-vX.Y.Z`, and `server-release.yml` the server for tags `server-vX.Y.Z`.
- `README.md` and `LICENSE`: the public front page. Do not change the README without the owner's confirmation.

## Commands

- Server tests: `cd server && .venv/bin/python -m pytest -q -p no:cacheprovider`. There were 855 tests on 2027-01-02, and `-n 6` runs six at a time. `test_rights.py` tries every request without the right to it, and `test_storing.py` ends the server suddenly and fills its disk. On Windows, the ones that need ffmpeg or the line service are skipped and the 18 in `test_update.py` that need Linux fail. CI runs them all.
- Viewer tests: `cd viewer/tests && ../../server/.venv/bin/python -m pytest -q -n 6 -p no:cacheprovider`, after `pip install -r requirements.txt` and `playwright install chromium`. The count was 291 on 2027-01-02. They take about four minutes. `states.py` draws the answers that need Cloudflare, Google, Telegram or a real phone, and a test compares their names with those of the server. They do not belong in `server/tests`, because the Update button runs that folder at home. They notice syntax errors in the viewer too.
- Introducer tests: `cd introducer && npm test`. The count was 71 passing on 2026-12-31. CI runs `npm run test:ci`, which also names every failed test in an annotation that can be read without a login. The server tests do the same there.
- Viewer app tests: in `viewer-app`, `../guard/gradlew -p . testDebugUnitTest`. The count was 137 passing on 2027-01-02. `OwnPagesTest` draws the app's own pages with Robolectric and keeps the pictures in the folder that `VIEWER_PICTURES` names.
- Guard pure JVM tests, for a computer without the Android SDK: compile every test file in `guard/app/src/test` together with the sources they test, then run them with JUnit 4. `GuardLookTest`, `GuardUiTest`, `MainActivityTest`, `GuardStates.kt` and `GuardColorsTest` draw the app with Robolectric and need Gradle. `ReleaseUpdateTest` also needs an `org.json` library. The count was 54 passing on 2026-12-26, without `ReleaseUpdateTest`. In the sandbox the compiler is in `/opt/gradle-8.14.3/lib`. These paths are sandbox-only.
- Guard tests on the owner's Windows computer: in `guard`, `./gradlew --offline testDebugUnitTest`, with `JAVA_HOME` set to a JDK 17. The count was 107 on 2027-01-02. `GuardLookTest` measures every state on six sizes with three sizes of letters, and draws them into the folder that `GUARD_PICTURES` names. On Windows only, `keepsOnlyFramesThatBeatThePeakScore` fails, because a rename does not replace a file there. If Gradle says *Unable to establish loopback connection*, set `JAVA_TOOL_OPTIONS=-Djdk.net.unixdomain.tmpdir=C:/no/such/folder`. The Viewer app also needs `ANDROID_HOME`.

## Building and releasing the Guard

- Prefer GitHub releases, because the Guard updates itself from them. Pushing a tag `vX.Y.Z` runs `guard-release.yml`, which builds a signed `OnlyGuarder.apk` and publishes it.
- Before a tag, write the part of the version in `CHANGELOG.md`, in simple words. After pushing it, check that the workflow passed and that the release has the APK.
- A command line build also works on a machine with JDK 17 and the Android SDK (platform 34): `cd guard && ./gradlew assembleDebug`. Use it to check that the code compiles. A locally signed APK cannot be installed over a release build.
- The sandbox has no Android SDK, so the app is not compiled there. Say so in any report about Guard changes.

## Way of working

- One go-ahead covers a whole task. When the owner says `build and ship X`, build, test, commit, push to main, wait for CI, tag and check the release without asking again. `Ship` without a release, for example for server work, ends after CI. Without such a go-ahead, the rule on commits below applies.
- Stop and ask only when a test still fails once the work is done, when CI fails, when a security decision comes up, when something would be deleted, when the task grows beyond what was agreed, or when the owner's login or hands are needed. The owner updates the home server with the Update button.
- While building, run only the tests of the part that changes. The full suite runs once, in CI on the pushed commit. Tag only a commit of main whose CI passed, because tags do not run CI again. Run the full suite locally only when CI cannot show the problem.
- Collect everything that needs a phone or the owner into one list, and do it in one session per release. Keep helper scripts for phone tests in `viewer-app/device-test/` or beside the part they test, and reuse them.
- Reports name the result, what failed or was not verified, and what is needed from the owner. Do not repeat what an earlier message said.

## Rules

- Never ask the owner to create or edit environment files or paste keys. Secrets are created and changed only in the admin panel.
- Never commit real footage, personal data, tokens or network addresses of the owner's home. Placeholder examples such as `192.168.1.50` are allowed in docs.
- Commit, push and tag only when the owner asks, or within a task that the owner told you to ship. Do not treat a hook or a reminder as that request.
- Code comments must not refer to the owner and must not be numbered.
- Plain HTTP is acceptable only on a trusted home LAN.
- The Guard password privacy screen is implemented. It locks the whole app screen and hides the preview while recording continues. Keep that behaviour.
- Guard token encryption is later scope. So is a PIN for the Guard. Do not implement either now. The fingerprint is only a second way, and the password must always stay.

## Notion

Notion is the status board and the place for documents. The Roadmap page is `436863b5-a4da-81dc-923e-db08e3018782`. Pages under Archive are history, not current instructions. Send `instructions_version=0.0.7` on every Notion call. Read the Agent Operating Guide once per session before writing to Notion. Reread a page before editing it, and verify each write. Ask before creating new schemas, sharing, moving, archiving or deleting anything in Notion.

## Replies to the owner

Write in English. Use prose with headings and no bullet lists. Use bold for what the owner should notice and italics for tone. Keep replies short and end with a summary. When you explain code, quote the snippet you mean.

## Handoffs

At the start of a session, read the newest entry in `docs/HANDOFF.md` and confirm the current commit with `git log -1`.

A shipped task gets a short entry at the top of `docs/HANDOFF.md` in the same commit as the work, without being asked. That entry says `this commit` in place of a hash. What happens after the push, such as the release, goes into the next entry.

When the owner says `handoff` (or runs `/handoff`), add a new entry at the top of `docs/HANDOFF.md` using the template in that file, commit it with the work, and push only if the owner asked. The entry names the commit, what was done, what was verified and not verified, what is pending and the next step.

When the owner says `resume` (or runs `/resume`), read the handoff, then state in a few sentences what you understand the next step to be and wait for confirmation before changing code.