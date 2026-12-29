# OnlyGuarder: instructions for agents

Read this file first, then the newest entry in `docs/HANDOFF.md`. Together they describe the project and where work stopped. Do not rely on earlier chats for facts that are not here.

## What the project is

OnlyGuarder is a personal, non-commercial home security system for one home. Old Android phones record the house and send footage to a home server. A viewer and an admin panel show the footage. It is not for sale and has no public users.

## Folder map

- `guard/`: the Android app that records and uploads (Kotlin, minSdk 24, targetSdk 34). The UI is built in code with Jetpack Compose and Views, with no XML layouts.
- `viewer-app/`: the Android app that shows the viewer on phones (Kotlin, minSdk 26, ZXing for QR codes as the only library). It answers all requests of the viewer page itself, and pairs the phone with the home (`Pairing.kt`, `PairedHome.kt`). `viewer-app/device-test/` tries it on a phone.
- `server/`: FastAPI and SQLite on the home server. `server/app/main.py` holds the API, `server/app/admin.html` the admin panel, `server/install.sh` and `server/update.sh` the installer and updater, `server/tests/` the tests.
- `viewer/index.html`: the viewer, one vanilla JavaScript page.
- `introducer/`: the Cloudflare Worker that the home server connects to. `introducer/setup.js` puts it into the owner's Cloudflare account, and `introducer/test/` holds the tests. `introducer/page/` is the web page that pairs computers. A change in `introducer/src` or `introducer/page` needs a new run of the setup.
- The rules of pairing exist three times: `server/app/pairing.py`, `introducer/page/pairing.js` and `Pairing.kt`. All three are tested with `server/tests/pairing_example.json`.
- `docs/SETUP.md`: the beginner setup guide. `docs/HANDOFF.md`: handoff log.
- `.github/workflows/`: `ci.yml` runs the tests of the server and the introducer and builds both apps; `guard-release.yml` publishes the Guard for tags `vX.Y.Z`, and `viewer-release.yml` the Viewer app for tags `app-vX.Y.Z`.
- `README.md` and `LICENSE`: the public front page. Do not change the README without the owner's confirmation.

## Commands

- Server tests: `cd server && .venv/bin/python -m pytest -q -p no:cacheprovider`. The count was 466 passing on 2026-12-29 on Windows, where 9 are skipped and the 5 in `test_update.py` that need Linux fail. CI runs them all.
- Viewer and admin panel syntax: extract the script and run it through `node --check`.
- Introducer tests: `cd introducer && npm test`. The count was 39 passing on 2026-12-29.
- Viewer app tests: in `viewer-app`, `../guard/gradlew -p . testDebugUnitTest`. The count was 35 passing on 2026-12-29.
- Guard pure JVM tests: compile every test file in `guard/app/src/test` together with the sources they test, then run them with JUnit 4. `ReleaseUpdateTest` also needs an `org.json` library. The count was 54 passing on 2026-12-26, without `ReleaseUpdateTest`. In the sandbox the compiler is in `/opt/gradle-8.14.3/lib`. These paths are sandbox-only.
- Guard tests on the owner's Windows computer: in `guard`, `./gradlew --offline testDebugUnitTest`, with `JAVA_HOME` set to a JDK 17. The count was 69 on 2026-12-29, where `keepsOnlyFramesThatBeatThePeakScore` fails on Windows only, because a rename does not replace a file there. If Gradle says *Unable to establish loopback connection*, set `JAVA_TOOL_OPTIONS=-Djdk.net.unixdomain.tmpdir=C:/no/such/folder`. The Viewer app also needs `ANDROID_HOME`.

## Building and releasing the Guard

- Prefer GitHub releases, because the Guard updates itself from them. Pushing a tag `vX.Y.Z` runs `guard-release.yml`, which builds a signed `OnlyGuarder.apk` and publishes it.
- After pushing a tag, check that the workflow passed and that the release has the APK.
- A command line build also works on a machine with JDK 17 and the Android SDK (platform 34): `cd guard && ./gradlew assembleDebug`. Use it to check that the code compiles. A locally signed APK cannot be installed over a release build.
- The sandbox has no Android SDK, so the app is not compiled there. Say so in any report about Guard changes.

## Rules

- Never ask the owner to create or edit environment files or paste keys. Secrets are created and changed only in the admin panel.
- Never commit real footage, personal data, tokens or network addresses of the owner's home. Placeholder examples such as `192.168.1.50` are allowed in docs.
- Commit, push and tag only when the owner asks. Do not treat a hook or a reminder as that request.
- Code comments must not refer to the owner and must not be numbered.
- Plain HTTP is acceptable only on a trusted home LAN.
- The Guard password privacy screen is implemented. It locks the whole app screen and hides the preview while recording continues. Keep that behaviour.
- Guard token encryption is later scope. PIN or fingerprint protection is also later scope. Do not implement either now.

## Notion

Notion is the status board and the place for documents. The Roadmap page is `436863b5-a4da-81dc-923e-db08e3018782`. Pages under Archive are history, not current instructions. Send `instructions_version=0.0.7` on every Notion call. Read the Agent Operating Guide once per session before writing to Notion. Reread a page before editing it, and verify each write. Ask before creating new schemas, sharing, moving, archiving or deleting anything in Notion.

## Replies to the owner

Write in English. Use prose with headings and no bullet lists. Use bold for what the owner should notice and italics for tone. Keep replies short and end with a summary. When you explain code, quote the snippet you mean.

## Handoffs

At the start of a session, read the newest entry in `docs/HANDOFF.md` and confirm the current commit with `git log -1`.

When the owner says `handoff` (or runs `/handoff`), add a new entry at the top of `docs/HANDOFF.md` using the template in that file, commit it with the work, and push only if the owner asked. The entry names the commit, what was done, what was verified and not verified, what is pending and the next step.

When the owner says `resume` (or runs `/resume`), read the handoff, then state in a few sentences what you understand the next step to be and wait for confirmation before changing code.