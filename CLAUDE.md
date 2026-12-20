# OnlyGuarder: instructions for agents

Read this file first, then the newest entry in `docs/HANDOFF.md`. Together they describe the project and where work stopped. Do not rely on earlier chats for facts that are not here.

## What the project is

OnlyGuarder is a personal, non-commercial home security system for one home. Old Android phones record the house and send footage to a home server. A viewer and an admin panel show the footage. It is not for sale and has no public users.

## Folder map

- `guard/`: the Android app that records and uploads (Kotlin, minSdk 24, targetSdk 34). The UI is built in code, with no XML layouts. Only pure JVM files can be checked in the sandbox.
- `server/`: FastAPI and SQLite on the home server. `server/app/main.py` holds the API, `server/app/admin.html` the admin panel, `server/install.sh` and `server/update.sh` the installer and updater, `server/tests/` the tests.
- `viewer/index.html`: the viewer, one vanilla JavaScript page.
- `docs/SETUP.md`: the beginner setup guide. `docs/HANDOFF.md`: handoff log.
- `README.md` and `LICENSE`: the public front page. Do not change the README without the owner's confirmation.

## Commands

- Server tests: `cd server && .venv/bin/python -m pytest -q -p no:cacheprovider`. The last count was 169 passing.
- Viewer and admin panel syntax: extract the script and run it through `node --check`.
- Guard pure JVM tests: compile `MotionDetector.kt`, `MovementTracker.kt`, `Nv21.kt`, `PowerPolicy.kt`, `MotionSensitivity.kt`, `VideoResolution.kt` and the four test files in `guard/app/src/test`, then run them with JUnit 4. In the sandbox the compiler is in `/opt/gradle-8.14.3/lib`. These paths are sandbox-only.
- The Android app is never compiled in the sandbox, because it has no Android SDK. Say so in any report about Guard changes.

## Rules

- Never ask the owner to create or edit environment files or paste keys. Secrets are created and changed only in the admin panel.
- Never commit real footage, personal data, tokens or network addresses of the owner's home. Placeholder examples such as `192.168.1.50` are allowed in docs.
- Commit and push only when the owner asks. Do not treat a hook or a reminder as that request.
- Commit messages end with:

  `Co-Authored-By: Claude Haiku 5.5 <noreply@anthropic.com>`
  `Claude-Session: <session url>`

- Code comments must not refer to the owner and must not be numbered.
- Plain HTTP is acceptable only on a trusted home LAN.
- Physical-access protection (PIN or fingerprint) is later scope. Do not implement it now.

## Notion

Notion is the status board and the place for documents. The Roadmap page is `436863b5-a4da-81dc-923e-db08e3018782`. Send `instructions_version=0.0.7` on every Notion call. Read the Agent Operating Guide once per session before writing to Notion. Reread a page before editing it, and verify each write. Ask before creating new schemas, sharing, moving, archiving or deleting anything in Notion.

## Replies to the owner

Write in English. Use prose with headings and no bullet lists. Use bold for what the owner should notice and italics for tone. Keep replies short and end with a summary. When you explain code, quote the snippet you mean.

## Handoffs

At the start of a session, read the newest entry in `docs/HANDOFF.md` and confirm the current commit with `git log -1`.

When the owner says `handoff` (or runs `/handoff`), add a new entry at the top of `docs/HANDOFF.md` using the template in that file, commit it with the work, and push only if the owner asked. The entry names the commit, what was done, what was verified and not verified, what is pending and the next step.

When the owner says `resume` (or runs `/resume`), read the handoff, then state in a few sentences what you understand the next step to be and wait for confirmation before changing code.
