# Handoff log

Newest entry first. The template is below. Copy it, fill it in, and put it above the previous entry. Entries before 2026-12-31, and the plans that they mention, are in the history: `git show 474a28b:docs/HANDOFF.md`.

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

## 2027-01-02, the update of the Viewer app does not hang (this commit, after 78e18dd)

Before: CI passed for 78e18dd in all nine jobs, and version 1.1.0 of all three parts is published from it. **The owner tried it at home.** All works, except that the update of the Viewer app needed a restart of the app and a second try.
Found, on an emulator with the real 1.0.0 and 1.1.0: Google Play Protect refuses a file that it has never seen, and accepts the same file seconds later. When its page covered the app, or the person left the app, the answer of Android was lost. The app then stayed at *Preparing the update* without a button.
Repaired: `Updates.step` keeps the answer until the app is seen again. The app names Play Protect and offers *Try again*. An update that was tapped once is offered again at the next start.
Verified: 137 tests of the app, two of them new. On the emulator, the case that hung works with one tap on *Try again*.
Not verified before the push: CI, a real phone, and the new check in `run.mjs`, which was only read by Node.js.
Decided: the owner wants no release yet. The notes of 1.1.1 in `CHANGELOG.md` are marked *not released yet*.
Know: the step to 1.1.1 is still installed by the old version, so it can hang one last time.
Next step: when the owner asks for it, set the date in the notes, and then the tag `app-v1.1.1`. The server and the Guard have not changed.

---

## 2027-01-02, one question for the finger (78e18dd)

Before: CI passed for bb39393 in eight of nine jobs. In `viewer`, `test_it_is_turned_on_used_and_turned_off` failed, because its page was still loading when the test ended the login. So nothing was tagged.
Found while reading it: two real faults in the page. When a login ended on an open page, every refused request asked for the finger again. And a request that was refused during a logout asked for it too, although somebody had just logged out.
Repaired: `sessionEnded` in `viewer/index.html` opens the login once, and never during a logout. Each has a test that fails without the repair.
Verified: 16 runs of the fingerprint tests under heavy load, and the whole page suite with 291 passing. The apps and the server have not changed since bb39393.
Not verified before the push: CI and the releases.
Pending, owner: as in the entry below.
Next step: the tags `server-v1.1.0`, `v1.1.0` and `app-v1.1.0`, once CI has passed.

---

## 2027-01-02, fingerprint login and repairs, for 1.1.0 (bb39393)

Before: CI passed for ff0cefb, and version 1.0.0 of all three parts is published. The owner named six faults and wishes, and then asked for a login with a fingerprint in both apps and to ship everything.
Done, fingerprint: the Viewer app logs in with a key in Android's key store that works only with the finger. `server/app/fingerprint.py` describes it. It replaces the password and the code for the login only, at home and from outside. The Guard opens its lock with a key of its own. In both, the password stays, and a finger that is added to the phone ends it.
Done, motion: a search for the focus cannot begin a motion event any more (`FocusPause.kt`). The cause was read from the code: the recorder uses the continuous autofocus, and each recording of one minute starts the camera again. A fixed focus was not chosen, because one that is set in the dark could leave the footage blurred for good.
Done, repairs: the choice of the source of updates gave an error 500 where the old updater had left a folder named `source`. The captions of the player no longer stack up. The log of an update goes on in its window. Events without footage are hidden, and a button on *Events* shows them. The Viewer app shows its pages under `viewer.onlyguarder.home.arpa`, because Bitwarden never finds an entry under `.invalid`.
Found while trying it: the Guard did not ask for the finger after an absence of less than a second, because Android had only paused it. Repaired.
Verified: `viewer-app/device-test/finger.py` passes in both apps on an emulator with Android 17, with the real question of Android. After that run, only the label of the switch in the Guard became shorter, because it did not fit on a small phone.
Verified: the page 289 passing, the Viewer app 135, the Guard 106 of 107 and the server 810, with the known failures on Windows only (1 in the Guard, 18 in `test_update.py`) and 27 skipped.
Not verified before the push: a real sensor, the focus on a real phone, Bitwarden on a real phone, the fingerprint login through the real line from outside, CI and the releases.
Pending, owner: update the server first and then both apps, and try the four things above. The question whether a full disk should delete the oldest footage is still open.
Next step: the tags `server-v1.1.0`, `v1.1.0` and `app-v1.1.0`, once CI has passed.

---

## 2027-01-01, version 1.0.0 (this commit, after 24bc961)

Before: CI passed for 24bc961 in all nine jobs. Server, Guard and Viewer app 0.9.0 are published from it, and the *latest* release is the Guard. **The owner tried 0.9.0 at home** and named two faults, both in the viewer. After their repair, the release of 1.0.0 is approved.
Done: all notifications have the same parts at the same places, with a sign and a colour for their kind. A single camera stands beside its day on a wide screen, at most half as wide as the page, and its line in *Today* keeps its height. With two or more cameras nothing changes.
Done: the notes for 1.0.0, the guide, the README, `CLAUDE.md` and the plan. The code of both apps is that of 0.9.0.
Verified: new tests for one camera and for every kind of notification on ten sizes and in both themes. The two that measure the faults fail with the page before.
Not verified before the push: CI and the release workflows. The guide was not followed by hand on a fresh Debian, and there was no run of 24 hours and no real power cut.
Pending, owner: the update to 1.0.0 at home, the page of the project at GitHub (step 9 in section 7 of `docs/RELEASE_1_PLAN.md`), and the question whether a full disk should delete the oldest footage when no limit is set.
Next step: the tags `server-v1.0.0`, `v1.0.0` and `app-v1.0.0`, once CI has passed. Then the first homes of people that the owner knows.

---

## 2026-12-31, the package is tested before a release (24bc961)

Before: CI passed for bf1e658 in all eight jobs, also in `separation (ubuntu)`. The tag `server-v0.9.0` was set on it.
Found: **the release workflow of the server stopped before it published anything.** `test_introducer_setup.py` needs `introducer/test/fake-cloudflare.js`, which the package leaves out. The test was skipped where Node.js is missing, so the installation proof did not see it. A home with Node.js could not have updated.
Repaired: the test is skipped without that file. The new job `package` in CI builds the package and runs its tests like the release does, so there are nine jobs now.
Decided: the tag moves to this commit, because no release came of it.
Verified: the failure was repeated on Windows with the unpacked package, and is gone after the repair.
Not verified before the push: CI, and the release workflows of the apps.
Next step: the three tags of 0.9.0, once CI has passed.

---

## 2026-12-31, the trial version 0.9.0 (b20941c and bf1e658)

Before: the four old releases and their tags are deleted. v0.1.12 and app-v0.7.0 remain.
Done: the owner asked to publish 0.9.0. `CHANGELOG.md` holds its notes, and `docs/SETUP.md` installs the server from its package, without the detour through `git clone`. The tags `server-v0.9.0`, `v0.9.0` and `app-v0.9.0` follow on this commit, once CI has passed.
Found: CI for b20941c passed in seven of eight jobs. In `separation (ubuntu)` the installer did not end within 400 seconds, before the proof began. The 13 runs before took at most 197 seconds for everything, so a stuck download is likely, but the output was thrown away. `prove.py` now shows where a program stood when its time runs out.
Not verified before the push: CI and the three release workflows. `server-release.yml` has never run.
Pending, owner: install 0.9.0 on the server, the Guards and the Viewer app, and try them. The question about a full disk without a limit is still open.
Next step: repair what the trial finds, then 1.0.0 as in section 7 of `docs/RELEASE_1_PLAN.md`.

---

## 2026-12-31, the tidy-up list is deleted (f2bd992)

Before: CI passed for 474a28b in all eight jobs. **The owner approved the whole list** in section 4 of `docs/RELEASE_1_PLAN.md`.
Done: three old scripts, `experiments/` with its local test data, two photos of a real room, seven drawings, 14 finished plans and notes, and the older entries of this log are deleted. `CLAUDE.md` points to `docs/HOW_IT_WORKS.md` in place of the old plan. The releases and tags v0.1.10, v0.1.11, app-v0.5.0 and app-v0.6.0 go after the push.
Verified: the local videos were looked at first and showed only generated noise. Nothing that stays mentions a deleted file, except the list itself.
Not verified before the push: CI.
Pending, owner: the tests at home, and the question whether a full disk should delete the oldest footage when no limit is set.
Next step: once the owner is content with the server, the trial version 0.9.0, as in section 7 of `docs/RELEASE_1_PLAN.md`.

---

## 2026-12-31, the screen tests keep their copy of Android (474a28b)

Before: CI passed for 72d6b54 in all eight jobs. For 51f18e5 the job `guard` failed with the same Guard code: 16 screen tests load a copy of Android from Maven while they run, and that server refused.
Done: CI and the release of the Viewer app keep this copy between runs, in a cache that is renewed when the build file of the app changes.
Not verified before the push: CI. The first run after a renewal still loads it.
Next step: the way to 1.0 in section 7 of `docs/RELEASE_1_PLAN.md`. The owner tests first.

---

## 2026-12-31, documents for visitors and the way to 1.0 (51f18e5 and 72d6b54, after 6f382f0)

Before: CI passed for 6f382f0 in all eight jobs. The owner asked for README, documents and everything else for the release, but **no tag and no release before their own tests**.
Done: a new README, `docs/HOW_IT_WORKS.md`, `docs/RESULTS.md`, `docs/PLANS.md`, `CONTRIBUTING.md`, `CHANGELOG.md` and forms for bugs, ideas and tested devices. `docs/SETUP.md` installs from the released package, explains the storage limit and helps when a disk or a phone is full. Until server 1.0.0 is out, a note there says to take the newest state instead. All pictures show drawn rooms, made by `viewer/tests/pictures.py`.
Changed: the release workflows take their text from `CHANGELOG.md` and stop without one.
Decided: `docs/AI_PLAN.md` and `docs/LONG_RUN_TEST.md` stay, against the first proposal. The documents name no rule of a single country about recording, because no reliable source was read.
Verified: every link and heading between the documents exists, the numbers of the results were compared with the old reports, and the notes of a version are found, or refused when it is not ready.
Not verified: the release workflows, which have never run in this form. The guide was not followed by a person on a fresh Debian.
Pending, owner: the list in section 4 of `docs/RELEASE_1_PLAN.md` (**nothing is deleted yet**), the tests at home, and the question whether a full disk should delete the oldest footage when no limit is set.
Next step: the way to 1.0 in section 7 of the same plan.

---

## 2026-12-31, security review and a phone without room (6f382f0)

Before: CI passed for e2e86e4 in all eight jobs, also the new `install`: a fresh Debian installs the package, updates by the button and takes a broken version back.
Reviewed: login, rights of every request, pairing, the introducer, the updater, the installer, the permissions of both apps, and the packages. No serious finding is open.
Repaired, server: every answer carries rules for the browser. The viewer page runs only its own two scripts, no other page can show it inside of itself, and it cannot send anything elsewhere (`page_rules` in `main.py`). Pictures of the phones go only to the reader for JPEG. An id of a camera can no longer end with a line break.
Repaired, Guard: **Android could copy the key of the phone and waiting footage into a backup at Google.** That is off now. On a phone without room, recordings failed without a word while the app said *Recording*. With less than 300 MB left it now stops, says *Not recording* and why, tells the viewer, keeps the live picture and the motion, and goes on by itself. Phones get this with the next release.
Verified: 833 tests of the server exist, and those around the changes pass. All viewer tests pass under the new rules, which the tests watch too. 100 tests of the Guard, one fails only on Windows, as before. On an emulator with Android 17, the phone was filled and emptied. Homes made by v0.1.10, v0.1.12, app-v0.7.0 and b9f55e7 keep accounts, keys and footage with the new server.
Known and left: Pillow 13.0.0 has CVE-2026-137940, which needs functions that OnlyGuarder does not use, and there is no repaired version yet. `ws` inside of wrangler has four, which only matter for its test server on a developer's computer. An update is as trustworthy as the account at GitHub that publishes it.
Not verified: CI, Android 7, 10 and 14, a slow disk, and a real power cut.
Next step: README and documents.

---

## 2026-12-31, bugs of the server under load and abuse (e2e86e4)

Before: CI for f8a6798 passed in seven of eight jobs. The new job `install` failed: the updater runs the tests of the server with settings of its own, and the tests of the updater took them over. A home that updated from a package would have stopped there. `conftest.py` removes them now. The commit before this one took away unused code and moved the throwaway home of the Viewer app to `viewer-app/device-test/viewer_home.py`.
Repaired, footage: a recording is written to the disk completely before the phone hears that it is stored, because the phone deletes its copy then. A recording or picture that arrives twice at the same time no longer fails. Half-stored files are removed at the start. With less than 500 MB of free space the server refuses new recordings, tells the admins once, and the phones keep theirs.
Repaired, requests: a storage limit below 1 GB is refused, and a saved 0 counts as no limit. It deleted all footage before. Impossible times and numbers get a clear refusal instead of an error of the server, and a refusal no longer sends back what was typed.
Repaired, speed: with 60 days of four cameras, one day of the timeline took about ten seconds and takes 0.1 now, and an upload with a limit 0.1 instead of 1.4. New indexes are made at the first start.
Verified: `test_rights.py` tries every request without a login, with a wrong one and as a viewer of another room. None gives more than it should. `test_storing.py` ends the real program suddenly four times during uploads, and every confirmed recording is complete. 12 of these tests fail with the code before. Twelve cameras and ten viewers at once lost nothing. The suite passes on Windows, and the updater, the new tests and those of the packages also at the home server in a temporary folder.
Not verified before the push: CI, a real power cut, and a slow disk.
Open for the owner: **should a full disk delete the oldest footage when no storage limit is set?** Now it does not, so recordings wait on the phones.
Next step: the security review and the installation with the guide, then the documents.

---

## 2026-12-31, the server updates from released packages (f8a6798)

Before: CI passed for b9f55e7 in all eight jobs. The owner asked that updates come from packages at GitHub and not from main.
Done: a tag `server-vX.Y.Z` builds a package with its checksum, tests what is inside and publishes it (`server/release.py`, `server-release.yml`). *Update server* installs the newest released version. `install.sh` works from an unpacked package too, and the viewer shows the version. Under *Install*, an admin can choose the newest changes instead.
Decided: **as long as no version of the server was released, the button installs the newest commit of main as before**, so the owner can try everything first. A home that had a released version never falls back to main, and a server never goes back to something older than what it runs.
Repaired: a test of the live video gave up too early on a slow computer. At home that would have stopped an update.
Verified on Linux, in a temporary folder at the home server: the updater against a stand-in for GitHub, with damaged packages, wrong facts and no answer, and all 785 tests that run there from inside the package.
Not verified before the push: CI, with a new job that installs the package on a fresh Debian, presses the button and lets a broken version be taken back. The workflow of the release itself has never run.
Pending, owner: nothing new. The rest is as in the entry below.
Next step: tidy up, with a list of what should be deleted for the owner.

---

## 2026-12-31, colour, movement, gestures and password managers (b9f55e7)

Before: CI passed for e7866b1 in all seven jobs. c72c6f5 lets `GET /layout` send the battery and the upload queue, and was pushed together with this commit. The owner asked to go on until the release is ready, but **no tag and no release before the owner has tested it**. Every finished part may go to main.
Done: everything the owner missed in the new design, except the drawing of people and cameras, which comes later. Blue is the colour of OnlyGuarder in the viewer, both apps, the pairing page and the icons. Pages, windows and bars move softly, and not at all for people who switched that off. Two fingers zoom the timeline, and one moves it. The back gesture goes back inside the app. Only the newest window can be seen, and a phone can pull it down. The settings no longer tear when scrolled, and a press no longer flashes blue. Password managers can fill and save the login, the windows with a password, and the secret fields of the Guard. The rules are in `docs/DESIGN.md`.
Changed on purpose: deleting footage asks in a window of the page and not in one of the browser. The Viewer app asks the page about the back gesture and needs the new viewer for it. With an older one it works as before.
Repaired: the back gesture closed the app, because the web view of Android skips pages on which nobody tapped. The sign on the rail was cut on a phone on its side.
Verified on the Windows computer: 271 viewer tests, 133 of the Viewer app and 71 of the introducer pass. Of the 99 of the Guard, one fails only on Windows, as before. Of the server, the 90 around the change were run.
Verified on an emulator (Android 17) with a throwaway home: the way back through four pages, and a small service of our own that fills and saves passwords in both apps.
Not verified before the push: CI, Bitwarden itself on Windows and Android, and a real phone. The movement of the Guard and the Viewer app was not watched.
Pending, owner: *Update server*, then approve the introducer at Cloudflare, because its page has new colours. Then try the pages, the gestures and the password manager on a phone. **Do not save a storage limit of 0 before that**, because the older settings accept it. The rest is as in the entries below.
Next step: the server gets versions and updates from released packages instead of main.

---

## 2026-12-31, the Viewer app in the new look (this commit, after b27fd81)

Before: CI failed for b27fd81 in one test of the viewer. On Linux, whose letters are wider, the title *This computer was not added* of the pairing page took two lines at 320 pixels. It is now *Not added*. The other six jobs passed.
Done: the Viewer app has the colours, both themes and the sign of the others, and an icon that belongs to that of the Guard. The page tells the app its theme, and the bars of Android follow. The app's own pages are new: *Connecting*, *No connection*, *Connect to your home*, *App settings* and the scanner. `MainActivity.kt` gave them to `OwnPages.kt`, `Parts.kt`, `MessageLine.kt` and `Look.kt`.
Changed on purpose: the first start offers the code and the address one after the other. The second address is only under *App settings*. The back gesture leaves *App settings* and the page for the address without closing the app. An unused way to `/admin` is gone.
Repaired: news from home, or a new network, could close *App settings* while somebody was typing there. The app stayed dark when the viewer was light.
Verified on the Windows computer: 132 tests of the app and 250 of the viewer pass. New are 33 in the app. They measure 16 states on five sizes with three sizes of letters, check the contrast in both themes, press every button, and open the real window, also as Android 10. Eight faults put into a copy are noticed, one of them only after a test was made stricter.
Verified on an emulator (Android 17) with a throwaway home: first start, address, login, all three themes while the phone changes its own, *App settings*, the question before forgetting, the look for a new version, a home that is gone and comes back, letters at 200%, the phone on its side, a dark start on a light phone, and the scanner.
Not verified: CI, a real phone, a real pairing and alerts with the new pages, and a video in full screen. The scripts in `viewer-app/device-test/` have the new words but were not run.
The owner tried the design and named what is missing. The list stands at the end of step 1 in `docs/RELEASE_1_PLAN.md`, and can wait for step 3.
Pending, owner: *Update server* and then the introducer. Phones get the new Viewer app only with a release. The rest is as in the entries below.
Next step: `GET /layout` sends the battery and the upload queue. Then the accent colour as a draft, and step 2 of the plan.

---

## 2026-12-31, the pairing page in the new look (this commit, after e487947)

Before: CI passed for e487947 in all seven jobs. The owner asked for the pairing page at Cloudflare next.
Done: `introducer/page` has the form of the login, with the colours and the sign of the viewer, and follows the theme of the computer. The rules of pairing in `pairing.js` did not change.
Changed on purpose: while it waits, the page shows the name of this computer, so it can be compared with the one in the viewer. Without a connection, *Try now* spares the wait of up to five minutes. A second window offers *Use it here*. The name OnlyGuarder appears only with a code or on a paired computer.
Repaired: the page still sent people to *My security*, which is now *Settings*, *Security*. In `introducer/src/index.js`, the end of the home server's connection caused an error that nobody saw. It came after everything important was done, so no alarm was affected. A new test with `test/telltale.js` notices it.
Verified on the Windows computer: 22 new tests open the page in a real browser, with its real security headers and the home's own code for the pairing: 14 states on ten sizes, with doubled letters and in both themes. Six faults put into copies are noticed. 71 tests of the introducer and 64 of the server around it pass.
Verified with Cloudflare's own engine on this computer: a code from the real viewer, the pairing, a second window, and *Silent* after three minutes.
Not verified before the push: CI, and the page at the real Cloudflare.
Pending, owner: *Update server*, and right after it the introducer, which needs the approval of one code at Cloudflare. Until then, the old page and the old introducer keep working. Computers and phones stay paired. The rest is as in the entries below.
Next step: the colours, bars and icon of the Viewer app, which end the design. After it, `GET /layout` sends the battery and the upload queue.

---

## 2026-12-31, the Guard in the new look (this commit, after 5275691)

Before: CI passed for 5275691 in all seven jobs. The owner asked for the Guard next.
Done: every screen of the Guard has the look of the viewer, with the same colours, signs, menu and three themes: *Camera*, *Setup* in three steps, *Device*, the lock and all windows. The app has an icon of its own. `Look.kt` and `Parts.kt` are new, and the hidden old views of `MainActivity.kt` and `MotionMeterView.kt` are gone. What the Guard records and sends did not change. The rules are in `docs/DESIGN.md`.
Changed on purpose: the steps of the setup have a way back. An address without `http://` is accepted. A warning appears before another camera's id would delete footage that was not sent. Notes of a new version are shown without the marks of GitHub. A debug build has an id of its own.
Repaired: a wrong password said nothing. The question *Stop the Guard service?* and the window of an update could stay above the lock. The lock said that recording continues also while it was stopped. The room was always *Room not set*. A recording size that the server refused was not explained.
Verified on the Windows computer: 98 of 99 tests pass, and the last one fails only on Windows, as before. New are 26 tests that measure 35 states on six sizes with three sizes of letters, check the contrast in both themes, press every button, and use the whole app against a small server. Six faults put into a copy are all noticed.
Verified on an emulator (Android 17) with a throwaway home: password, pairing, name, room, the questions of Android, live picture, stop and start, both themes, the keyboard, the phone on its side, letters at 200%, and the lock after sleep.
Not verified before the push: CI, a real phone, Android 7 to 16, and an update from 0.1.12.
Lost by mistake: a script of this session cleared the data of the older Guard in the emulator, which played `test-1`. That camera stays offline. Its footage at home is untouched.
Pending, owner: remove `test-1`, which was planned anyway. Phones get this Guard only with a release. The rest is as in the entries below.
Next step: the pairing page at Cloudflare in one go, and then the colours, bars and icon of the Viewer app.

---

## 2026-12-31, the first account is created in the viewer (this commit, after d90bfd2)

Before: CI passed for d90bfd2 in all seven jobs. The owner asked for the page that creates the admin account next.
Done: `viewer/index.html` creates the first account itself, in the form of the login. `server/app/admin.html` is gone, and its address `/admin` leads to the viewer, so older guides still work. The installer, the log of the server and `docs/SETUP.md` name the address of the viewer.
Changed on purpose: after the account is created, the viewer offers the second factor at once. A window shows the command that prints the setup code again. The first account can now be created in the Viewer app too, where the old page only said to use a computer. The browser of a phone can still do it and then leads to the app.
Repaired: when the server refuses a code, the field of the code is chosen again and not the last password. A name with a space is now explained, where the old page said *Request failed (422)*.
Verified on the Windows computer: 227 viewer tests pass, and the server tests around the setup, the login, the recovery and the list for outside. The layout check covers the new page and its window, with large text, Verdana and Arial, and the contrast check both themes. Six faults put into copies of the page are all noticed.
Not verified before the push: CI, a real first installation with `install.sh`, and the setup in the real Viewer app.
Left for later: `MainActivity.kt` still has the message for the old page, which nothing calls any more. `README.md` still names `/admin`, which works, and waits for the owner.
Pending, owner: *Update*. The home has its account already, so this page does not appear there. The rest is as in the entries below.
Next step: the Guard in the new look, and then the pairing page and the Viewer app.

---

## 2026-12-31, the login in the new look (this commit, after d50820a)

Before: CI passed for d50820a in all seven jobs. The owner asked for the login page next.
Done: everything that `viewer/index.html` shows before the login has one new form: the login, the code, the recovery code, *I can't log in*, the first visit, and the page for the browser of a phone. The rules are in `docs/DESIGN.md`. The server did not change.
Changed on purpose: *I can't log in* asks whether the account is an admin or a viewer and shows only what helps there. It now also says that this way removes the paired devices, which the server always did. The first visit shows only the button to the setup page, and no login that cannot work yet. In the Viewer app, *App settings* can be opened before the login too.
Repaired: when the server does not answer at the start, the page says so and offers *Try again*, where it stayed empty before. A late answer of the server no longer clears a login that somebody types in already.
Verified on the Windows computer: 226 viewer tests pass. The layout check covers twelve states before the login on ten sizes, with large text, Verdana and Arial, and the contrast check both themes. Eleven faults put into copies of the page are all noticed.
Not verified before the push: CI, a real phone with its keyboard open, a password manager, and `viewer-app/device-test/outside.py`, which still finds the fields it uses.
Pending, owner: *Update*, then log in once on the phone, at home and from outside. The rest is as in the entries below.
Next step: the setup page `server/app/admin.html`, which still has the old look and is the first thing a new home sees, then the Guard and the pairing page.

---

## 2026-12-31, the settings in the new look (this commit, after 58de650)

Before: CI passed for 58de650 in all seven jobs. The owner asked to go on with the settings pages.
Done: `viewer/index.html` has new settings with nine sections: *Theme*, *Setup*, *Storage*, *Alerts*, *Cameras*, *People*, *Security*, *Remote access* and *Server*. Rows with an arrow open windows, which replace the cards and the menus with three dots. One bar saves the changes of a page. The rules are in `docs/DESIGN.md`. The messages of the server, the Viewer app and `introducer/setup.js`, and `docs/SETUP.md`, use the new names. Nothing else in the server changed.
Changed on purpose: *Cloud limits* is now *Free allowance* in *Remote access*, and its old address still works. The offline alarm and Telegram moved to *Alerts*. The groups of an account can also be chosen in the window of the account.
Repaired: a message in *Cameras* stays when the page changes under it. *No update has run yet.* is no longer shown in red. A storage limit of 0 is refused, because the server would then delete all footage that is not kept. An open window closes when the page changes, for example with *Back* on a phone.
Verified on the Windows computer: 216 viewer tests pass, and none is marked as a known fault any more. `test_settings_states.py` is new and plays the states that need Cloudflare, Telegram or a phone. The layout check covers every section and its windows on ten sizes, with long names, large text, Verdana and Arial. Faults put into copies of the page are noticed, two of them only after a new test. The 99 tests of the Viewer app, the 70 of the introducer and the server tests of the changed messages pass.
Not verified before the push: CI, a real phone, the real setups at Cloudflare and Telegram, and `viewer-app/device-test/outside.py`.
Left for later: `introducer/page/page.js` still says *My security*, because a change there needs a new run of the setup. `README.md` still says *Cameras and rooms* and waits for the owner. The Viewer app shows its new texts only after its next release. The server itself still accepts a limit of 0.
Pending, owner: *Update*, then a look at the settings on the phone, also from outside. The rest is as in the entries below.
Next step: the login page and the windows that are still undrawn, then the Guard and the two small pages.

---

## 2026-12-31, a server test waits for the clips made in the background (this commit, after 49268e1)

Before: CI failed for 49268e1 in the job `server`, in `test_incident_clip_leaves_out_the_time_between_movements`. The other six jobs passed. That commit did not change the server.
Done: the test waits for the queue of clips before it looks at the last one. Before, the clip of the first event alone could be made late in the background and come last. The server did not change. The same chance could also have stopped an *Update* at home, because it runs these tests.
Verified on the Windows computer: with the background work delayed on purpose, the old test fails exactly as in CI and the new one passes. `test_footage.py` passes, except for the tests that are skipped here.
Not verified before the push: CI.
Pending, owner: as in the entry below. Until the new settings pages are there, a storage limit of 0 must not be saved, because the page shows it as *no limit* while the server deletes all footage that is not kept.
Next step: the settings pages in the new look.

---

## 2026-12-31, Events and Cameras in the new look (this commit, after 84b4727)

Before: CI passed for 84b4727 in all seven jobs. The owner asked for these two pages next, and for the settings later.
Done: `viewer/index.html` has new pages for all cameras and for the events, and a new player, because it opens from both. The rules are in `docs/DESIGN.md`. The server did not change.
Changed on purpose: Cameras shows one wall of tiles in place of a heading for each room, and a list above it chooses the room. Cameras without a room and removed ones are choices in this list. The sensitivity is no longer on the tile, because it stands on the page of the camera. In Events, the days are chosen by name, and *Other dates* opens the two date fields. The score has four steps, but an address may still hold any score. In place of the newest 200, the list shows 60 and loads earlier ones with a button. Two or more motions that make one event are called *motions*. Both pages change only what is different.
Repaired: when the clip and the whole recording both fail, the player now says so.
Verified on the Windows computer: 150 viewer tests pass, and the known fault in *Cameras and rooms* fails as marked. `test_cameras.py` is new. The layout check covers both pages and the player on ten sizes, with long names, large text, Verdana and Arial. Fifteen faults put into copies of the page are all noticed. One test had to be made stricter for this.
Not verified before the push: CI, a real phone and real cameras.
Pending, owner: *Update*, then a look at both pages and at one event on the phone. The rest is as in the entries below.
Next step: the settings pages, with the two faults in *Cameras and rooms* and *Server* that the plan names.

---

## 2026-12-31, the selected time fits on the smallest phones (this commit, after 460a063)

Before: CI failed for 460a063 in the job `viewer`, in `test_the_page_of_a_camera_fits_every_size[large]`. The other six jobs passed. With large text and the wider letters of Linux, the times of a selected range left their box at 320 and 360 pixels.
Done: the length of the range goes below its times when there is no room beside them, and the hint before it is shorter. The layout test now also measures the hint and a range of a few minutes, which has the longest text.
Verified on the Windows computer: 131 viewer tests pass, and the known fault fails as marked. The layout tests also pass with Verdana and Arial. With Verdana and the old line, the test fails at the same two sizes as in CI.
Not verified before the push: CI.
Pending, owner, and next step: as in the entry below.

---

## 2026-12-31, the page of a camera in the new look (this commit, after 2095c2c)

Before: CI passed for 2095c2c in all seven jobs. The owner asked for the page of a camera next.
Done: `viewer/index.html` has a new page for a camera. The picture has its controls below it, a column beside it shows *Motion*, *Footage* and *Camera*, and the timeline of the day goes over the whole width. The server did not change. The rules are in `docs/DESIGN.md`.
Changed on purpose: *Play* from the live picture starts the newest recording and not the one after midnight. A click near a mark in the timeline plays that motion from its beginning. The day is asked for once a minute, so new footage appears by itself, and a page left open over midnight goes on to the new day. *Motion* and *Footage* show the chosen day, and *All days* leads to Events. The zoom has four steps, with Ctrl and the wheel for everything between, the speed has 1, 2, 4 and 8, and the preview has six rates. Pausing stands in the bar on top. Battery and upload queue have a place, which stays hidden until `GET /layout` sends `battery` and `queue_size`. The owner wants this after the design is finished.
Verified on the Windows computer: 131 viewer tests pass, and the known fault in *Cameras and rooms* fails as marked. The layout check covers this page on ten sizes, with a long name and large text, and the contrast check its three lists, a selected range and a message. Eleven faults put into copies of the page are all noticed. Two tests had to be made stricter for this.
Not verified before the push: CI, a real phone, real cameras, a finger on the timeline and the smooth video from outside. `viewer-app/device-test/outside.py` presses the new buttons, but was not run.
Pending, owner: *Update*, then look at a camera on the phone and drag and zoom its timeline. The rest is as in the entries below.
Next step: Events, Cameras and the settings pages, with the two faults in *Cameras and rooms* and *Server* that the plan names.

---

## 2026-12-31, the first part of the new look: frame, themes, phone menu and Dashboard (this commit, after e80277a)

Before: CI passed for e80277a. The owner decided that step 1 of `docs/RELEASE_1_PLAN.md` is a redesign, accepted the third draft, and asked for these four parts in the real viewer first.
Done: `viewer/index.html` has a rail on wide screens and a floating menu on phones, the themes *System*, *Light* and *Dark* under *Settings*, *Theme*, and a new Dashboard. Its title is the state of the home, and *All quiet* appears only when every camera is online and records. Below are four figures, the cameras, one timeline of today for all cameras, and the latest incidents. It changes only what is different and is not built anew. The colours and rules are in the new `docs/DESIGN.md`. The server did not change.
Moved: the notifications are only behind the bell, *Log out* on a phone is at the end of the settings list, and the storage forecast is also in *Storage and alerts*.
Verified on the Windows computer: 107 viewer tests pass, and the known fault in *Cameras and rooms* fails as marked. `test_dashboard.py` and `test_look.py` are new. The second measures ten sizes with long names and large text, and the contrast of every text in both themes. Seven faults put into copies of the page were all noticed. The layout tests also passed with Arial and Verdana, because other computers have wider letters.
Not verified before the push: CI, a real phone and real cameras. In the Viewer app, *System* is probably always dark, and the bars of the app stay dark with *Light*, until the app itself changes.
Pending, owner: *Update*, then a look at the Dashboard on the phone. The rest is as in the entry of 2026-12-31 below.
Next step: the page of a camera in the new look, then Events, Cameras and the settings, which so far have only the new colours. The two entries of 2026-12-29 directly below stand there by mistake and belong to the tidy-up.

---

## 2026-12-31, prepared for version 1.0 (this commit, after 4bf7ad2)

Before: CI passed for 3d5ed94 and 4bf7ad2. The owner decided to tidy up, make the look uniform and publish version 1.0 before the AI. The plan, in the owner's order, is the new `docs/RELEASE_1_PLAN.md`.
Done: the viewer page has its first tests. `viewer/tests/` opens it in Chromium with a throwaway server, drawn cameras and a drawn minute of video, without ffmpeg. The tests log in, open every page and section of the settings, play and download footage, save the forms and ask the server whether it has the change. They cover an admin, a viewer and the width of a phone. CI runs them in the new job `viewer`. The two pictures of a real room are out of the README and deleted, and `SECURITY.md` says how to report a problem. The owner switched on private reports on GitHub.
Found, not repaired: in *Cameras and rooms*, a message such as *Cellar added.* vanishes at once, because the page is rebuilt over it. The owner wants such faults repaired in step 1. The test for it is marked `xfail` and fails as soon as the repair works, so the mark must go then. In *Server*, the harmless line *No update has run yet.* is red like an error.
Verified on the Windows computer: 80 tests pass, and the marked one fails as expected, in about a minute with six workers. Ten faults were put into copies of the page, such as a *Play* button without effect, a timeline that ignores the mouse, a page too wide for a phone and a syntax error, and the tests noticed each one.
Not verified before the push: the new job in CI. The tests play a drawn WebM and not the H.264 of the phones, and they do not cover the video from outside, the pairing with a real phone or the setup at Cloudflare. The deleted pictures are still in the history.
Pending, owner: *Update*, Guard 0.1.12 and **FPS** 15 on the camera phones, remove `test-1` and its footage, *Set up Telegram*, the phone tests of part F of step 4, and the decisions in section 10 of the plan.
Next step: step 1 of the plan. Make one page of the viewer in the uniform look and show pictures of it before the look goes further.
