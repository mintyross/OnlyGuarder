## 2026-12-31, the screen tests keep their copy of Android (this commit, after 72d6b54)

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

## 2026-12-29, CI names its failed tests, and the timed tests of the introducer have more room (this commit, after 884104d)

Before: CI failed for 884104d in the job `introducer`, in `npm test`. The jobs server, guard and viewer-app passed. Which test failed is not known, because the log needs a login. The code of the introducer was the same as in 1930706, where CI had passed, so a test that depends on the speed of the computer is the likely cause, but this is not proven.
Done, CI: a failed test of the introducer or of the server becomes an annotation of GitHub with its name and reason, which can be read without a login (`introducer/test/annotate.js`, `npm run test:ci`, and `pytest_terminal_summary` in `conftest.py`).
Done, tests: in `introducer/test/fast.js` silence takes 1.8 seconds instead of 0.6, and the times of the alarm are 100 times shorter instead of 300. The tests in `alarms.test.js`, `connection.test.js`, `devices.test.js` and `test_outside_engine.py` follow this, and a wait for something that must happen may take 20 seconds. The program did not change, so the introducer needs no new setup.
Verified: the introducer tests passed six times at the same time on Windows (55 each). Five faults made on purpose in copies were all found: an alarm that comes too early, a connection that is closed too early, a confirmation that is ignored, an alarm that is not repeated, and a goodbye that is ignored. `test_outside_engine.py` 9 passed, `test_packages.py` 6 passed on Windows and on Linux. A failure made on purpose was named in both test suites, but only locally.
Note: `test_packages.py` fails on Windows while the introducer tests run beside it, because they make and delete folders in the same temporary folder. CI runs them in separate jobs.
Pending, owner: *Update* on the home server, which runs only the server tests, and then a look at *Setup guide*. The rest is as in the entries below.
Next step: after *Update*, part D of the plan.

---

## 2026-12-29, CI names its failed tests, and the timed tests of the introducer have more room (this commit, after 884104d)

Before: CI failed for 884104d in the job `introducer`, in `npm test`. The jobs server, guard and viewer-app passed. Which test failed is not known, because the log needs a login. The code of the introducer was the same as in 1930706, where CI had passed, so a test that depends on the speed of the computer is the likely cause, but this is not proven.
Done, CI: a failed test of the introducer or of the server becomes an annotation of GitHub with its name and reason, which can be read without a login (`introducer/test/annotate.js`, `npm run test:ci`, and `pytest_terminal_summary` in `conftest.py`).
Done, tests: in `introducer/test/fast.js` silence takes 1.8 seconds instead of 0.6, and the times of the alarm are 100 times shorter instead of 300. The tests in `alarms.test.js`, `connection.test.js`, `devices.test.js` and `test_outside_engine.py` follow this, and a wait for something that must happen may take 20 seconds. The program did not change, so the introducer needs no new setup.
Verified: the introducer tests passed six times at the same time on Windows (55 each). Five faults made on purpose in copies were all found: an alarm that comes too early, a connection that is closed too early, a confirmation that is ignored, an alarm that is not repeated, and a goodbye that is ignored. `test_outside_engine.py` 9 passed, `test_packages.py` 6 passed on Windows and on Linux. A failure made on purpose was named in both test suites, but only locally.
Note: `test_packages.py` fails on Windows while the introducer tests run beside it, because they make and delete folders in the same temporary folder. CI runs them in separate jobs.
Pending, owner: *Update* on the home server, which runs only the server tests, and then a look at *Setup guide*. The rest is as in the entries below.
Next step: after *Update*, part D of the plan.

---

## 2026-12-31, prepared for version 1.0 (this commit, after 4bf7ad2)

Before: CI passed for 3d5ed94 and 4bf7ad2. The owner decided to tidy up, make the look uniform and publish version 1.0 before the AI. The plan, in the owner's order, is the new `docs/RELEASE_1_PLAN.md`.
Done: the viewer page has its first tests. `viewer/tests/` opens it in Chromium with a throwaway server, drawn cameras and a drawn minute of video, without ffmpeg. The tests log in, open every page and section of the settings, play and download footage, save the forms and ask the server whether it has the change. They cover an admin, a viewer and the width of a phone. CI runs them in the new job `viewer`. The two pictures of a real room are out of the README and deleted, and `SECURITY.md` says how to report a problem. The owner switched on private reports on GitHub.
Found, not repaired: in *Cameras and rooms*, a message such as *Cellar added.* vanishes at once, because the page is rebuilt over it. The owner wants such faults repaired in step 1. The test for it is marked `xfail` and fails as soon as the repair works, so the mark must go then. In *Server*, the harmless line *No update has run yet.* is red like an error.
Verified on the Windows computer: 80 tests pass, and the marked one fails as expected, in about a minute with six workers. Ten faults were put into copies of the page, such as a *Play* button without effect, a timeline that ignores the mouse, a page too wide for a phone and a syntax error, and the tests noticed each one.
Not verified before the push: the new job in CI. The tests play a drawn WebM and not the H.264 of the phones, and they do not cover the video from outside, the pairing with a real phone or the setup at Cloudflare. The deleted pictures are still in the history.
Pending, owner: *Update*, Guard 0.1.12 and **FPS** 15 on the camera phones, remove `test-1` and its footage, *Set up Telegram*, the phone tests of part F of step 4, and the decisions in section 10 of the plan.
Next step: step 1 of the plan. Make one page of the viewer in the uniform look and show pictures of it before the look goes further.

---

## 2026-12-30, handoff after the measurements of the live video (3d5ed94)

Done: the cause of the low picture rate from outside was found, and the live view shows only the still picture or the video, never both. The entry below has the numbers. 3d5ed94 is pushed to main.
Verified: the repair in a browser with an imitated server, and the syntax of the page's script.
Not verified: CI for 3d5ed94. At 23:33 all six jobs still waited for a machine, because GitHub reported delayed starts of Actions. No job had begun, so nothing failed. The repair was not tried on a phone, and the rate of a real camera phone was not measured.
Pending, owner: *Update*, but only once CI has passed for 3d5ed94. The rest is as in the entry below. The items were not compared with the Roadmap in Notion.
Next step: check CI for 3d5ed94. If GitHub dropped the run, start it again. After *Update*, look at the live view of an upright camera on the phone with Wi-Fi off, and measure a camera phone with Guard 0.1.12 and FPS 15 for a minute.
Open question: whether computers get video from outside too, step 5 of `docs/REMOTE_VIDEO_PLAN.md`.

---

## 2026-12-30, live video from outside, measured on a real phone (this commit, after 8f82b58)

Before: CI passed for 8f82b58, and Guard 0.1.12 (`v0.1.12`) was released from it with its APK. The owner updated the server, and camera `test-1`, a Guard in an emulator, was watched on the Poco (Android 13) over mobile data.
Found, stalls: at first only about 2 pictures a minute came. The home router lost much of the incoming UDP while its 5 GHz Wi-Fi was on. TCP was not affected. After an update of the router's firmware, nine minutes with 5 GHz on were almost without loss at the home server.
Found, 0.5 pictures a second: the Guard in the emulator was older than 0.1.10 and did not know the rate that the server asks for. After its update the live view worked.
Found, about 5 pictures a second instead of 15: the emulator's own virtual network loses packets, and Android sends each one again only after about 0.2 s. The Guard sends one picture at a time, so each loss costs about three pictures. In 25 s there were 38 such pauses and 39 repeated packets. As many pictures were shown as arrived at home: 8.0 of 7.9, 9.7 of 9.9 and 9.0 of 9.1 a second.
Verified on the Poco over mobile data, with the test build, a throwaway home on the home server's computer and a steady camera, two runs of 20 s: 15 pictures a second arrived, were compressed, sent and drawn. The server never counted the phone as behind. Half of the pictures were at most 70 ms old, 95% at most 250 ms. The test build and the test folder are removed.
Not verified: a real camera phone on the home Wi-Fi, where weak reception could cause the same pauses. The first low rates themselves could not be measured again.
Fixed: when the still picture and the video had different shapes, the still picture stayed visible behind the video. `createLiveView` in `viewer/index.html` now shows only one of them.
Verified in a browser on this computer, with the styles and the live view of the page and an imitated server: an upright video shows alone, and the still picture comes back when only single pictures are left. Not verified: the same on a phone.
Pending, owner: *Update* for the repair of the live view. Guard 0.1.12 and **FPS** 15 on the camera phones, and remove `test-1` and its footage. *Set up Telegram*, the phone tests of part F of step 4, the old releases on GitHub and the decision about step 5 of `docs/REMOTE_VIDEO_PLAN.md` are still open.
Next step: once a camera phone has Guard 0.1.12 and FPS 15, measure its rate for a minute.

---

## 2026-12-30, the Guard's pairing form keeps what is typed (this commit, after e41b569)

Before: CI passed for e41b569, and the owner updated the server.
Found: while a phone was not paired, the Guard opened its pairing form again every second, which emptied the boxes and removed the messages. A new or removed phone could hardly be paired. The fault came with the new screens in 12e9e98 and is in Guard 0.1.10 and 0.1.11. Paired phones were not affected.
Done: only the live screen now gives way to the pairing form when the phone is no longer paired, as before 12e9e98.
Verified on an emulator (Android 17) with this change: address, name and code stay, and the message about a server that cannot be reached stays too.
Not verified before the push: a complete pairing with a real code, and a phone that is removed while its live screen is open. No test of the repository covers this form.
In progress: the first try of the live video with a real phone over mobile data. The Guard in an emulator plays the camera `test-1` with the webcam of the owner's computer.
Pending, owner: Guard 0.1.12 on the phones, in place of 0.1.11, and remove `test-1` after the try. The rest is as in the entry below.
Next step: tag `v0.1.12` once CI has passed, and check the release.

---

## 2026-12-30, smooth live video from outside (this commit, after 1d4ffa3)

Before: CI passed for 1d4ffa3, and Viewer 0.7.0 (`app-v0.7.0`) was released from it. The owner tried it from outside with the real introducer, the installed server and a real recording, and it worked.
Done: step 4 of `docs/REMOTE_VIDEO_PLAN.md`. From outside, the server turns the live pictures into H.264 (`server/app/live.py`), and the page unpacks and draws them. The page keeps three short requests open that also say what has arrived, so the server leaves pictures out before compressing them when the phone is behind. Without a decoder, the page shows single pictures as before. Outside only, the live view stops after ten minutes with *Are you still watching?*, and it ends with the page, the app or a recording. At home nothing changes. **The app did not change:** Viewer 0.7.0 shows the video once the server is updated.
Corrected: ffmpeg does not hold a picture back, as `experiments/webrtc-home/RESULT.md` said. An option dropped the first picture.
Verified on the home server in a temporary folder, which is removed: the tests of the live video with the real ffmpeg, all 14 tests of the line with two real ends, and the load. With four recording cameras and three phones outside, the server needs 99% of one of four processor threads, the encoders 39% and the line service 14%. 78% are the pictures of the cameras alone, which cost the same at home. Recordings arrived as quickly as without viewers. On an imitated line with 0.4 Mbit/s, 7 pictures a second arrive, 95% of them within 1.3 s.
Verified on an emulator (Android 17) with the real app, a throwaway home and the introducer's code on this computer, `outside.py` with `live`: 15 pictures a second, 95% within about 0.3 s, the question, and every way in which the video ends.
Verified on this computer: the server tests of the changed parts, and the live view at home in a browser.
Not verified before the push: the full server suite, which CI runs. Not verified at all: a real phone over mobile data, real cameras and their pictures, and the other checks of `outside.py` after this change.
Pending, owner: *Update*. Then set **FPS** to 15 at home on the page of each camera, because a new camera sends only one picture every two seconds, and watch the live view with Wi-Fi off. *Set up Telegram*, Guard 0.1.11 on the phones, the phone tests of part F of step 4, and the old releases on GitHub are still open.
Next step: the owner decides whether computers get video from outside too, step 5 of the plan.

---

## 2026-12-30, a test that failed by chance (this commit, after 899024e)

Before: CI passed for 899024e in five of six jobs. The server job failed in `test_a_repeated_or_changed_request_is_refused`, which came with step 2.
Done: the test sent several requests with the time of the moment, and two of them fell into the same millisecond. The server refuses the second one, as it should. Now each request of the test is newer than the one before. The server did not change.
Verified on this computer: with a stopped clock, the old test fails in the same way as in CI and the new one passes. All 126 tests of `test_remote.py` pass.
Pending, owner, and next step: as in the entry below.

---

## 2026-12-30, recordings from anywhere in the Viewer app (this commit, after b4117ac)

Before: CI passed for b4117ac in all six jobs.
Done, app: step 3 of `docs/REMOTE_VIDEO_PLAN.md`. When home does not answer in the network, the app asks home through the introducer, opens the direct connection in an invisible web view and speaks HTTPS through it. It accepts only the server key from the pairing. The login from outside is signed by the phone and kept apart from the one at home. The app says why it does not work, in the words of section 7. The line ends a minute after the app was left.
Done, viewer and server: from outside, the settings are only for looking, apart from the password, lost devices and the log. The setup guide has the step *Video from outside*, recommended and not required. `docs/SETUP.md` has part 5.6.
Fixed on the way: *Try again* and *Close* did not load the page when it was already open, because only the part behind the `#` was the same. The app then stayed on *Connecting*. The released app has this fault too, for example after a wrong Wi-Fi.
Verified on the Poco (Android 13) over mobile data, with the test build, a throwaway home server on the home server's computer and the introducer's code on this one: every check of `viewer-app/device-test/outside.py`. The app opens in 3.3 s, and twelve starts of the closed app took 3.9 to 4.4 s each. 20 seconds of 720p played without a pause, the first picture came after 1.0 s, and jumps took less than a second. A line that broke during a video, a change of the network, coming home, a false server that learned nothing, the switch turned off, and a removed phone also passed. The test build and the test folder are removed.
Verified on an emulator (Android 17): the same, except that 20 seconds of video had two pauses while this computer was busy. The check for coming home failed there because of a mistake in the script, which is corrected and passed on the phone.
Verified on this computer: 99 tests of the Viewer app, the server tests of the changed parts, and the viewer in a browser with a server that treats every request as outside.
Not verified before the push: the full server suite, which CI runs. Not verified at all: the real introducer, the installed home server, real recordings, and other mobile networks. The app opened in 21 s once, when the phone had neither Wi-Fi nor mobile data at first.
Pending, owner: the go-ahead for the tag `app-v0.7.0`. Then one session with the phone: *Update*, install Viewer 0.7.0, turn on *Video from outside*, turn off the Wi-Fi, log in, and play a real recording. *Set up Telegram*, Guard 0.1.11 on the phones, the phone tests of part F of step 4, and the old releases on GitHub are still open.
Next step: after the go-ahead, release Viewer 0.7.0. Then step 4 of the plan, smooth live video.

---

## 2026-12-30, the separation proof removes its own file (this commit, after 526776a)

Before: CI for 526776a passed in five of six jobs. On Debian all 256 checks of the separation held, on Ubuntu 255 of 256. The cause named in the entry below is confirmed: new files under `/opt` get wider rights on GitHub's Ubuntu.
Done: `prove.py` left its own `proof.json` beside the line service, and `line-service.sh` was right to refuse it. The proof now removes the file. Nothing that is installed at home changed.
Not verified before the push: the proof itself, which runs only in CI.
Pending, owner, and next step: as in the entries below.

---

## 2026-12-30, two faults that CI found in the home server's part (526776a, after f131bfd)

Before: CI failed for f131bfd in two of its six jobs. On Debian, all 254 checks of the separation held, also those of the line service. The two real ends passed in CI, with delay and loss too.
Done: `test_the_database_survives_an_older_version` built a table without its primary key, which no real database lacks, so the test is corrected. On GitHub's Ubuntu, `line-service.sh` refused the folder of its own packages once `status.json` was there. `prepare.sh` now sets the rights itself, and a refusal names the file.
Verified: the corrected test on Windows, and the loader on the home server in a temporary folder that is removed.
Not verified before the push: the cause on Ubuntu, which is concluded from the order of the checks. Probably `/opt` hands on wider rights there.
Pending, owner: as in the entry below.
Next step: step 3 of `docs/REMOTE_VIDEO_PLAN.md`, once CI has passed.

---

## 2026-12-30, the home server is ready for video from outside (f131bfd, after 7811651)

Before: CI passed for 7811651, and Guard 0.1.11 is published with its APK. The entry about the four bugs (a6c8e1d) stood at the top by mistake and is now in its place.
Decided by the owner (2026-12-30): step 2 on all five recommendations in section 9 of `docs/REMOTE_VIDEO_PLAN.md`, on main and without a release.
Done: the line service with its registration and its packages, the entrance with HTTPS, logins that belong to one paired phone, the list of what works from outside, the signed request through the introducer, and the switch *Video from outside* under *Outside connection* with password, code and alerts. It is off, and no app can use it yet.
Verified on the home server in a temporary folder, which is removed again: two real ends over WebRTC with a login, a recording, a jump, four videos at once, and a line with 30 ms delay in each direction and 1% loss. A password, a login and a recording are not found in what the line service passes on. A removed phone is cut off within a second, and a false server learns nothing. The packages (135 MB) loaded in 11 seconds.
Verified on this computer: the server tests of the changed parts, and the switch in a browser with a throwaway server.
Not verified before the push: the protections of the line service on a real system, which `prove.py` tries in CI. Not verified at all: a request through the real introducer, a real phone, and the installed home server.
Not done on purpose: the step in the setup guide comes with the app.
Pending, owner: *Update*, which also loads the packages, the new Viewer app, then *Set up Telegram*. Guard 0.1.11 on the phones. The phone tests of part F of step 4. The old releases on GitHub.
Next step: step 3 of the plan, recordings in the Viewer app.

---

## 2026-12-30, the trial on the phone met every goal (this commit, after a0c225a)

Before: CI passed for a0c225a.
Verified on the Poco (Android 13) over mobile data, directly and without a relay: connected in 0.7 s, 21.6 Mbit/s through HTTPS, a minute of 720p without a pause, jumps within 1.0 s, live video with 15 pictures a second and 95% within about 0.3 s. One run with generated videos, the numbers are in `experiments/phone-trial/README.md`.
Decided by this: the app uses Android's web view for the connection and needs no WebRTC library.
Removed: the test app on the phone and the test folder on the home server.
Not verified: other mobile networks, a weak signal, a change of the network during a video, the offer through the introducer, real recordings.
Pending, owner: the go-ahead for step 2. *Update*, the new Viewer app, then *Set up Telegram*. The phone tests of part F of step 4. The old releases on GitHub.
Next step: step 2 of `docs/REMOTE_VIDEO_PLAN.md`, the home server.

---

## 2026-12-30, the trial for the phone is ready (this commit, after f8492f5)

Before: CI passed for f8492f5.
Done: `experiments/phone-trial`, a test app without an icon, the home side and `run.py`. An invisible web view holds the connections, and HTTPS runs through them to a test server at home.
Verified on an emulator in the home network: 720p for a minute without a pause, live video with 15 pictures a second, and a false server key is refused. The numbers are in `README.md` there.
Not verified: the phone and a mobile network, which is what the trial is for.
Left on purpose: `/tmp/og-phone-trial` on the home server, with generated videos only. `run.py clean` removes it after the trial.
Pending, owner: about 15 minutes with the phone on the USB cable, Wi-Fi off and mobile data on. *Update*, the new Viewer app, then *Set up Telegram*. The phone tests of part F of step 4. The old releases on GitHub.
Next step: run the trial, then decide on step 2 of the plan.

---

## 2026-12-30, four bugs of the last day are fixed (this commit, after 56ed2db)

Before: CI passed for 56ed2db in all six jobs. The commits since 2026-12-29 12:00 were read and tested for bugs.
Done, server: after a wrong clock was refused, `outside.py` counts the time from the introducer's answer. Before, a clock that was set right later left the sealed offline alarms valid for more than 24 hours, and Google refuses those. A daily test that never left, of the alerts or of the offline alarm, is sent again a minute later, so no phone is blamed for it. *Disconnect* no longer waits for a confirmation that cannot come.
Done, Guard: a phone that is paired as another camera or with another server, without being removed first, deletes its unsent recordings before it uses the new connection. Before, they went to the new one. The pairing screen says so. A size chosen on the phone survives an error of the server. The refusal of an old token no longer ends a pairing that was just made.
Done, CI: `checkout` v5, `setup-java` v5, `setup-python` v6 and `setup-node` v5, because the older ones are made for Node.js 20. The note in `docs/SETUP.md` that pause and size do not work on the phone was out of date and is gone.
Verified on this computer: the server tests of the changed parts, and 72 of 73 Guard tests, where the known one fails on Windows only. The new tests fail with the old code. With throwaway keys, Google refused requests for 25 and 36 hours and not those for 12 and 23.
Verified on an emulator (Android 17) with a test build: the Guard became another camera while it recorded. Nothing older reached the new server, the old footage was gone, and recording went on.
Not verified: a real phone, the home server, and the fix for the refusal of an old token, which has no test of its own. The release workflows with the new versions run with the next tag.
Decided by the owner (2026-12-30): commit, push, and release Guard 0.1.11 once CI has passed.
Pending, owner: *Update*, the new Viewer app, then *Set up Telegram*. Guard 0.1.11 on the phones. The approval of `docs/REMOTE_VIDEO_PLAN.md`. The phone tests of part F of step 4. The old releases on GitHub.
Next step: check the release of Guard 0.1.11, then step 1 of the plan for video from anywhere after its approval.

---

## 2026-12-30, the plan for video from anywhere protects live video too (this commit, after 56ed2db)

Before: CI passed for 56ed2db in all six jobs.
Decided by the owner (2026-12-30): turning *Video from outside* on or off needs a confirmation and alerts all admins. HTTPS runs through the line service to the server, for live video too. No second app with an icon.
Taken as the basis, because the owner asked to go on: the five recommendations in section 9 of `docs/REMOTE_VIDEO_PLAN.md`.
Done: the plan is changed, and the video track is dropped. Live video travels as compressed pictures through the same HTTPS as everything else.
Verified on the home server, in a temporary folder and on imitated lines (`experiments/webrtc-home/live.py`): with 0.5 to 2% loss, at least 97% of the pictures are shown on most lines, usually after 0.12 to 0.18 s. The two poorest lines lose more and stop often. The table is in `RESULT.md` there. No code of the server or the apps changed.
Not verified: a real phone and a real mobile network, and the pictures of a real camera.
Pending, owner: about 15 minutes with the phone on the USB cable and on mobile data. *Update*, the new Viewer app, then *Set up Telegram*. The phone tests of part F of step 4. The old releases on GitHub.
Next step: step 1 of the plan, the trial with the phone.

---

## 2026-12-30, the plan for video from anywhere (this commit, after b1f0970)

Before: CI passed for b1f0970.
Done: `docs/REMOTE_VIDEO_PLAN.md` plans recordings, live video and access from outside, in five steps. No code changed.
Recommended, not decided: the five decisions in its section 9. Nothing that deletes or switches off works from outside, the code is asked for every 30 days, live video has no sound at first, computers are decided after step 4, and the whole function is off until an admin turns it on.
Found: `pairing.is_at_home` counts requests from the server's own computer as home. Today nothing passes on requests from outside there. The new service would, so it needs an entrance of its own (section 5).
Not verified: whether an invisible web view on the phone is fast enough. Step 1 tries this before anything is built.
Pending, owner: the approval of the plan. *Update*, the new Viewer app, then *Set up Telegram*. The phone tests of part F of step 4. The old releases on GitHub.
Next step: after the approval, step 1 of the plan, about 15 minutes with the phone on mobile data.

---

## 2026-12-30, the experiment for video from anywhere (this commit, after 3b8291b)

Before: CI passed for 3b8291b in all six jobs. Only `app-v0.6.0`, `app-v0.5.0`, `v0.1.10` and `v0.1.9` are left on GitHub.
Done: `experiments/webrtc-home` compares three WebRTC libraries on the home server, in a temporary folder that is removed again. The installed server was not touched. The numbers are in `RESULT.md` there.
Found: the way matters more than the library. One data channel falls to 1 to 3 Mbit/s with packet loss, with every library. Four side by side carry almost four times as much. A video track shows 720p over one connection almost without a freeze.
Recommended, not decided: aiortc, with four connections for recordings and a video track for live video.
Not verified: a real mobile network with the home server as the sender, a real phone, H.264 and sound in a video track, several viewers at once.
Pending, owner: *Update*, the new Viewer app, then *Set up Telegram*. The phone tests of part F of step 4. The old releases on GitHub.
Next step: a plan for video from anywhere, for the owner to approve before code changes.

---

## 2026-12-30, Viewer 0.6.0 is published, and two leftovers are gone (this commit, after 2c799d0)

Done, release: CI passed for 2c799d0 in all six jobs. `app-v0.6.0` is published from it, and its APK has the same signature as 0.5.0. `v0.1.10` is still the latest release.
Done, clean-up: `temp_script.js`, an old copy of the viewer's script that nothing used, is deleted. So is the tag `app-v0.4.0`, because only the newest two versions of each app stay. Its commit 55f41e9 is part of main.
Pending, owner: *Update*, the new Viewer app, then *Set up Telegram*, which is the first run with the real Telegram. The phone tests of part F of step 4. The old releases on GitHub.
Next step: the small experiment with a WebRTC library on the home server, for video from anywhere.

---

## 2026-12-30, ntfy is gone, and Telegram has a guided setup (this commit, after 0a9e1d5)

Before: CI passed for 0a9e1d5 in all six jobs. This is step 7, the last one of `docs/PAIRING_AND_OFFLINE_ALARM_PLAN.md`.
Decided by the owner (2026-12-30): ntfy is removed, admins without Telegram are warned, the README changes, and the setup of Telegram becomes clear and easy.
Done, Telegram: `server/app/telegram.py`. The page *Storage and alerts* leads through it: make a bot with BotFather, paste its whole message, press *Start*. The server finds the token in the text and the chat by a code that works once for 15 minutes, so nobody needs a chat number. It saves only after a first message has arrived, and an older bot works until then. New are a test message and *Remove*. A bot that another program uses is refused.
Done, ntfy: the setting, the sender and its tests are gone. Five minutes after its start, the server deletes a saved address, so that the updater can still go back before. If Telegram is not set up then, all admins get one alert.
Done, Viewer app: it opens BotFather and the person's own bot in Telegram, and no other address (`Telegram.kt`). An older app shows the address to copy.
Done, README: alerts, the Viewer app that phones need, and a new picture of the settings. This answers the open question of the entries below.
Verified on this computer: the server tests of the changed parts, with a Telegram that is played over real HTTP. The Viewer app's unit tests. Every state of the page in a browser, wide and 360 wide.
Verified on an emulator (Android 17) with `viewer-app/device-test/alerts.py`, with the real Google in between: all 22 checks, two of them new for the links to Telegram.
Not verified: the real Telegram, with a real bot. A real phone. The server tests on Linux, which CI runs.
Found, left alone: `temp_script.js` in the main folder is an old copy of the viewer's script and seems to be a leftover.
Pending, owner: *Update*, then *Set up Telegram*. The phone tests of part F of step 4. The 13 old releases on GitHub.
Next step: the small experiment with a WebRTC library on the home server, for video from anywhere.

---

## 2026-12-30, release 2 of step 6 is installed, and part G at home (this commit, after cfa2e99)

Done: part F went to main as cfa2e99. CI passed for it in all six jobs, on the branch and on main. `app-v0.5.0` is published from it, and its APK has the same signature as 0.4.0.
Decided by the owner (2026-12-30): main is the only branch, and only the newest two versions of each app stay. The other branches were all contained in main and are deleted, and so are 14 old tags. `v0.1.9`, `v0.1.10`, `app-v0.4.0` and `app-v0.5.0` are left. Older entries name tags that no longer exist.
Reported by the owner: everything works, the updates and the setup of the introducer from the viewer. The address of the introducer stayed the same, and a test alert and a test of the offline alarm arrived. **Step 6 is complete with this.**
Verified on the home server over SSH, reading only: cfa2e99 is installed, and its tests passed there (604 passed, 10 skipped). The service was started at 00:48:59, and its temporary folders were gone at 00:49:57. No process, no user, no folder in `/run`, `/tmp` or `/var/tmp` and no login of Wrangler that a normal user can see is left. Nobody but root can change the installed program. The file with the one-time code keeps the used code, which is worthless.
Not verified: the log of the service, which only root can read, so its logout at Cloudflare is not seen there.
Pending, owner: the 13 old releases can be deleted on GitHub, where they should now be drafts. The phone tests of part F of step 4.
Next step: step 7 of `docs/PAIRING_AND_OFFLINE_ALARM_PLAN.md`, the removal of the ntfy setting, once the owner confirms it. After that, the small experiment with a WebRTC library on the home server.
Open question: may the README say that phones need the app?

---

## 2026-12-30, part F: the button, the way from Update to the introducer, and the alerts after the pairing (this commit, on the branch `part-e-service-program`)

Before: CI passed for 2f78a3a in all six jobs.
Done, server: `introducer_setup.py` holds the one setup that can run, from the button or from a computer. It takes the steps of the service at `/outside/progress`, only known steps and values, and ends a setup after two minutes of silence. Only this computer can use the code of the button. A second `/outside/finish` with the same address is accepted. An update and a setup refuse each other.
Done, after an *Update*: the server compares the checksum of its copy with the one the introducer reports. If they differ for five minutes, all admins get an alert that an approval waits, and another one when the introducer has changed. The first setup sends that one too.
Done, viewer: *Outside connection* has the button, the login code, the questions and *Stop*. The way from a computer is folded below it. The *Server* page goes on with the introducer by itself after an *Update*. The setup guide leads to the same button.
Done, Viewer app: a button opens the page of Cloudflare in the browser of the phone, and only the two addresses that the app knows. After the pairing, the alerts of an admin's phone turn on by themselves. An older app shows the address to copy, and an older server leaves the button *Turn on alerts*.
Verified on this computer: the server tests of the changed parts, among them the real `service.js` against the real server with Cloudflare played, and the pairing against the real introducer code. The Viewer app's 56 unit tests. The pages in a browser with every step played, wide and 360 wide.
Verified on an emulator (Android 17) with `viewer-app/device-test/alerts.py`, with the real Google in between: all 20 checks, among them the alerts that turn on by themselves and the page of Cloudflare in the browser. It needed three runs. In the first, Google refused two new addresses in a row (answer 410), so two checks failed. The app tries two and then tells the person. In the second, the test itself did not wait for the browser, which is repaired.
Not verified: the whole test suite on Linux, which CI runs after a push. The service on the home server, and a real approval, upload and logout at Cloudflare. A real phone. The pages inside the app.
**The first *Update* to this version is still shown by the old page,** which cannot go on by itself. Open the *Server* page anew after it, or wait about five minutes for the alert.
Decided by the owner (2026-12-30): the branch goes to main once all CI jobs have passed for this commit.
Pending, owner: *Update* and part G at home, and a release of the Viewer app.
Next step: part G of the plan, the trial at home.
Open question: may the README say that phones need the app?

---

## 2026-12-29, part E: the program that sets up the introducer inside the service (this commit, on the branch `part-e-service-program`)

Before: part D went to main as ddb6921, and all CI jobs passed there.
**The branch must not go to main before part F.** `introducer/service.py` exists on it, so an *Update* would register the service although the viewer has no button.
Done, program: `introducer/service.py` begins the setup with the one-time code, fetches Node.js 24.24.0 and the packages with their checksums, and hands over to `service.js`. That one logs in with a code, finds the account of the present introducer, uploads and tells the server the address. The logout is always the last command of the service. `steps.js` holds what `setup.js` and `service.js` have in common. `service.js` describes the steps, the answers and the reasons.
Done, checksum: the upload gives the introducer a checksum of its code, and the introducer reports it with every connection. `outside.py` keeps it in `build`, and `introducer_build.py` makes the same checksum of the server's copy. Nothing compares the two yet.
Found while building: `wrangler whoami` also asks for the email, which the two permissions may not allow, so `deployments status` is used. Wrangler starts a second process, so a stop must end both. Its logout reports a success without looking at Cloudflare's answer. The login code has eight letters and digits, and the page is `https://dash.cloudflare.com/oauth2/device/verify`.
Verified: 15 tests in `service.test.js` and 30 in `test_introducer_service.py`. In CI for 9523eaa, 148 checks of the separation held on each system. There the real program ran in the real service with a home that is played. It got a real login code from Cloudflare, was stopped, and left nothing. This asks Cloudflare for one code in each run, which nobody approves.
Failed in CI for 9523eaa: one test in `service.test.js`, which let the last request through although the server was meant to be away. The program was right, and the test is repaired in this commit.
Not verified: an approval, an upload and a logout with a real login, and Cloudflare's real answers for several accounts and for a missing `workers.dev` name. They are played with the texts of Wrangler 4.177.0, and a test looks whether the installed version still has these texts. Once, `service.test.js` did not end by itself on Windows. It did not come back in five more full runs, and the cause is not proven.
For part F: `/outside/progress` gets the ticket of `/outside/begin`, and must still take it after `/outside/finish`, because the logout and the end are told after that. A second `/outside/finish` with the same ticket and address should be accepted, because the answer to the first one can be lost. The setup can end without a word when it has no valid code, so the server must notice the silence.
Next step: part F of the plan: the page, `/outside/progress`, the way from *Update* to the introducer, the alerts and the change in the Viewer app.

---

## 2026-12-29, part D: the separate service, and the proof that it cannot reach the footage (this commit, on the branch `part-d-separate-service`)

Before: 195a94a passed CI in all four jobs, and the owner installed it with *Update*. The home server has the updater folder that only root can change.
Done, service: `server/introducer-service.sh` registers `onlyguarder-introducer.service` and one sudo rule, checks both, and removes both when anything is wrong. The installer and the updater call it. **It registers nothing until `introducer/service.sh` exists,** which is part E, so an *Update* changes nothing yet. The installer now gives all installed files to root.
Done, code file: systemd reads the one-time code as root, so the server must not be able to put a link in its place. The file is in `/var/lib/onlyguarder-introducer`, which only root can change, and the server can only write into it.
Done, proof: `server/tests/separation/prove.py` installs a whole home with the real installer, and `probe.py` tries to break out of the service. The same tries run as root outside, where they must work. CI runs it as the job `separation` on Debian 13 with systemd 257, like the home server, and on Ubuntu with systemd 259. It must never run on a machine that is kept.
Done, tests: in `test_outside_engine.py`, the test phone could use a pairing code before the introducer knew it, and CI failed by chance. Shown with a delay made on purpose, and repaired. The failure of 884104d was in `npm test`, so this is not its cause, which is still unknown.
Verified in CI for 1ae49f8, all jobs passed: 141 checks held on each system. No access to the footage, the database, the code file, the server's programs, disks, root, or a private address. Nothing is left after a normal end, an error, a kill and the time limit. Cloudflare's real tool was installed without install scripts and built the introducer inside the service, with 304 MB of disk and, on Ubuntu, 557 MB of memory of the allowed 1536.
Not verified: the service on the home server itself, where only the text of the unit was checked, without installing it. A login and an upload to Cloudflare inside the service. Other devices at home with a public IPv6 address are not blocked. Debian runs in a container in CI, where `mount --make-rshared /` is needed, because otherwise the service gets no code. The home server is not in a container, and its mounts are shared.
For part E: the last command, `service.sh logout`, does not get the one-time code. It finds the login in `/run` and the tools in `/var/tmp`. After a change of the name server at home, the service needs a new *Update*, because the allowed name servers are written into it.
Pending, owner: whether the branch goes to main.
Next step: part E of the plan, the program that runs in the service.

---

## 2026-12-29, CI names its failed tests, and the timed tests of the introducer have more room (this commit, after 884104d)

Before: CI failed for 884104d in the job `introducer`, in `npm test`. The jobs server, guard and viewer-app passed. Which test failed is not known, because the log needs a login. The code of the introducer was the same as in 1930706, where CI had passed, so a test that depends on the speed of the computer is the likely cause, but this is not proven.
Done, CI: a failed test of the introducer or of the server becomes an annotation of GitHub with its name and reason, which can be read without a login (`introducer/test/annotate.js`, `npm run test:ci`, and `pytest_terminal_summary` in `conftest.py`).
Done, tests: in `introducer/test/fast.js` silence takes 1.8 seconds instead of 0.6, and the times of the alarm are 100 times shorter instead of 300. The tests in `alarms.test.js`, `connection.test.js`, `devices.test.js` and `test_outside_engine.py` follow this, and a wait for something that must happen may take 20 seconds. The program did not change, so the introducer needs no new setup.
Verified: the introducer tests passed six times at the same time on Windows (55 each). Five faults made on purpose in copies were all found: an alarm that comes too early, a connection that is closed too early, a confirmation that is ignored, an alarm that is not repeated, and a goodbye that is ignored. `test_outside_engine.py` 9 passed, `test_packages.py` 6 passed on Windows and on Linux. A failure made on purpose was named in both test suites, but only locally.
Note: `test_packages.py` fails on Windows while the introducer tests run beside it, because they make and delete folders in the same temporary folder. CI runs them in separate jobs.
Pending, owner: *Update* on the home server, which runs only the server tests, and then a look at *Setup guide*. The rest is as in the entries below.
Next step: after *Update*, part D of the plan.

---

## 2026-12-29, tests that stop their connections, so that Update goes through (this commit, after 1930706)

Reported by the owner: *Update* to 1930706 stopped at the tests, in `test_a_false_certificate_is_refused_and_explained`. Nothing was changed, and the home server still runs 55f41e9. CI had passed for 1930706 in all four jobs.
Found: some tests start a second server on a database with a saved address and never stopped its connection. It kept trying in the background, and could land in the test with the false certificate, which leads all connections to itself. Two older tests did this, and a new one in `test_guide.py` made it more likely. The program is right and did not change.
Done: `conftest.py` stops every connection at the end of its test.
Verified on the Linux of the home server, in temporary folders that are removed again: a leftover connection gives the same failure without the repair and none with it. The whole suite passed twice at the same time (547 passed, 9 skipped, and `test_packages.py` alone, because the copy lacked `.github` at first).
Pending, owner: *Update* after CI has passed for this commit. The rest is as in the entry below.
Next step: after *Update*, part D of the plan.

---

## 2026-12-29, release 1 of step 6: the updater's own folder, the 30-day chart and the setup guide (this commit, after 643ba04)

Decided by the owner (2026-12-29): yes to all five decisions in section 9 of `docs/SETUP_STEP_6_PLAN.md`. The one approval at Cloudflare for each new introducer was an *I think yes*, so ask again before release 2 if it matters there.
Done, updater (part A): it works in `/var/lib/onlyguarder-update`, which only root can change, copies `introducer/` too and restores it after a failure, and runs `server/introducer-service.sh` from the new version if there is one. The server shows the newer one of its own note and the updater's status.
Found and repaired: a failure right after a good restart, for example a full disk, made the updater delete the new server although the old one was gone already.
Done, chart (part B): two charts of 30 days in *Cloud limits*, with a table.
Done, guide (part C): *Settings*, *Setup guide* (`guide.py`), and a line on the dashboard while a needed step is open. It speaks of the phone that the admin paired last. A newly paired phone gets a visible test alert and then a test of the offline alarm, once. Phones that are paired already are not tested again.
Done, introducer test: CI failed for 643ba04 although only documents had changed. The test of the repeated alarm measured between two arrivals, but the introducer counts from sending. It now counts from the beginning of the silence. The introducer did not change, **so its setup needs no new run**.
Verified: the 187 tests of the changed parts on the Linux of the home server, in temporary folders that are removed again. There also the way from the old updater to this version, then to a next one, and back after a failure. The pages were looked at in a browser with invented data, wide and 360 wide.
Not verified: *Update* on the home server, a real new phone that gets its two tests, and the pages inside the Viewer app.
Left alone: the old download of the updater in `/var/lib/onlyguarder/update/source`. It is no longer used and can be deleted.
Pending, owner: *Update* on the server, soon, because of the updater. The introducer and the app need nothing.
Pending, other: the phone tests of part F of step 4, and the longer trials noted in Notion.
Next step: after *Update*, part D of the plan: the separate service and its proof in CI.
Open question: may the README say that phones need the app?

---

## 2026-12-29, the offline alarm works at home, Viewer 0.4.0 published, plan for step 6 (this commit, after 55f41e9)

Done, release: CI passed for 55f41e9 in all four jobs. `app-v0.4.0` (55f41e9) is published with its APK, and `v0.1.10` is still the latest release.
Reported by the owner: the server, the introducer and the app are updated, the offline alarm arrives on mobile data, and the test of ten minutes was a success. Step 5 of Stage 3 is complete with this.
Done, plan: `docs/SETUP_STEP_6_PLAN.md` for the button, the setup guide and the 30-day chart, in two releases. Asked for by the owner, **not approved yet, nothing is built**. No program code was changed.
Found, for the button: the clone in the home folder of the server is from 2026-12-20, so the installer there would put an old server back. `/tmp` on the server is in memory. Without a terminal, Wrangler 4.177.0 stops at a new account without a `workers.dev` name and at several accounts (read in its code, not tried). The Viewer app opens no web page outside the home. Setting up the introducer leaves no notice for the admins.
Not reported: the phone model, how long the alarm took, and what *Your home is back* named as the cause.
Not verified: a phone that slept for hours before the silence, and Xiaomi's battery saving over a longer time.
Pending, postponed by the owner: the phone tests of part F of step 4, and the longer trials noted in Notion.
Next step: the owner's answer to the four decisions in section 9 of the plan, then parts A to C as release 1.
Open question: may the README say that phones need the app?

---

## 2026-12-29, a test of the offline alarm repaired for CI (this commit, after 1a320cc)

Found: CI failed for 1a320cc in one new test, which removed columns to imitate an older database. The older SQLite on Linux cannot do that next to a comment. The program never removes columns. *Update* on 1a320cc would stop at the tests and change nothing.
Done: the test builds the older table anew.
Verified: the whole server suite on the home server's Linux, in a temporary folder that is removed again: 528 passed, 9 skipped because Node.js is missing there.
Verified on the emulator: in deep sleep and without Google, the app found the silent home by itself after 26 minutes (`alerts.py` with `asleep`).
Found: the 10 failures of the suite on the home server, noted on 2026-12-29, come from a copy with Windows line endings. `git -c core.autocrlf=false archive` makes a copy that passes.
Next step: as in the entry below. The Viewer app is released after CI has passed for this commit.

---

## 2026-12-29, the alarm when home goes silent, step 5 of Stage 3 (this commit, after a1b3d19)

Done, plan: `docs/OFFLINE_ALARM_STEP_5_PLAN.md`, approved by the owner with all four recommendations.
Done, introducer version 4 (`alarms.js`): it keeps a sealed alarm for each phone and sends it through Google after three minutes without a sign of life. It repeats after 10 minutes and after 1 hour while no phone confirms. **It needs a new run of the setup.**
Done, server (`offline_alarm.py`): seals the alarms every six hours and after every change, tells the admins *Your home is back* with the likely cause, and tests the way every day at 9:00. In the first five minutes of a break it tries again after 20 seconds at most, because longer pauses could cause false alarms.
Done, Viewer app (`Silence.kt`): shows the alarm with the time of the silence, confirms it to the introducer, asks by itself about every 15 minutes, and asks for the exemption from battery saving.
Done, viewer: *Offline alarm* in Settings, Outside connection: state, waiting time, test, pause and the last silences. A pause and *Disconnect* send an alert to all admins. Part 5.4 of `docs/SETUP.md` explains it.
Decided by the owner (2026-12-29): no trials of a week now. They are noted in Notion. A test of ten minutes with the owner's phone replaces the power cut of an hour as the condition.
Verified on an emulator (Android 17) with `viewer-app/device-test/alerts.py`, with the real Google in between and a quicker clock: a visible test, the alarm with the app closed and in deep sleep, the app's own question without Google, the corrected notification, the *back* message, and the pause. The older test of the alerts passed too.
Verified on this computer: the tests of the introducer (55) and the Viewer app (55), and the parts of the server tests that changed, one of them with the real introducer code. The settings page was looked at in a browser, wide and narrow.
Not verified: a real phone, the real home server and introducer, a real power or internet failure, the real waiting time of three minutes, and Xiaomi's battery saving.
Found: in deep sleep Android runs no jobs, also with the exemption. The app uses an alarm there, and its question then comes less often than every 15 minutes.
Pending, owner, in this order: *Update* on the server, `node introducer/setup.js`, the update of the app, opening it once on each phone and allowing the background, *Test the offline alarm*, then the ten minutes: phone on mobile data, router and server off, wait for the alarm, both on again, wait for *Your home is back*.
Pending, other: the release of the Viewer app for this commit, the phone tests of part F of step 4, and the open points of the entries below.
Next step: the ten minutes with the owner.
Open question: may the README say that phones need the app?

---

## 2026-12-29, alerts reach the owner, phone tests of part F postponed (commit d92e4e3)

Done: no code was changed in this session. A session beside it repaired the test that failed in CI, see the entry below.
Reported by the owner: every alert arrives. It was not said which phone situations were tried, or whether Telegram showed the note about a missing confirmation.
Decided by the owner (2026-12-29): the phone tests of part F wait for another time, because no separate Android device is at hand.
Verified: CI passed for d92e4e3, read from the badge of `main`.
Not verified: the alerts in the log of the home server, which needs administrator rights.
Found: the full server suite of 9e9c2f9 in a temporary folder on the home server gave 495 passed, 10 failed and 8 skipped. The visible failures were in `test_update.py`, which passes in CI. The cause was not looked for.
Pending, owner: the phone tests of part F: locked on mobile data, swiped away, after a restart, notifications off, *Force stop*, flight mode, and home without internet. Keep Telegram set up. *Update* to d92e4e3 is not urgent.
Pending, Stage 3: the trial of about a week after part F, then the decision on part G, and step 5. The other open points of the entries below.
Next step: ask whether a phone is at hand for part F, and whether Telegram showed an alert with the note.
Open question: may the README say that phones need the app?

---

## 2026-12-29, the server stops within ten seconds, Viewer 0.3.0 published (9e9c2f9 and this commit, after 5c14efa)

Done, server (`serve.py`): one stalled upload or download no longer keeps the server from stopping. Before, systemd ended it after 90 seconds, and the server was away for that time in the update to 5c14efa.
Done, tests: a helper in `test_phone_alerts.py` was taken for a test and caused a warning.
Found: CI failed for 9e9c2f9, because a stand-in in `test_second_factor.py` did not accept the new option. This commit repairs the test. *Update* on 9e9c2f9 would stop at the tests and change nothing.
Done, release: `app-v0.3.0` (5c14efa) is published with its APK, and `v0.1.10` is still the latest release.
Verified: CI passed for 5c14efa. The owner pressed *Update*, and the home server runs 5c14efa. The slow stop was repeated on this computer with a stalled upload and a stalled download, and the limit ended both.
Not verified: which request was open on the home server, and the shorter stop there. The next update still stops the old version, so only the one after it is quick.
Pending, owner: the setup of the introducer, the app update, *Turn on alerts*, and the phone tests of the entry below. *Update* for this commit is not urgent.
Next step: part F of `docs/ALERTS_STEP_4_PLAN.md` with the owner.

---

## 2026-12-29, alerts anywhere, step 4 of Stage 3, parts A to E (this commit, after 8077f5a)

Done, plan: `docs/ALERTS_STEP_4_PLAN.md`, approved by the owner. Part A passed: a test app got alerts in deep sleep on the Poco and an emulator.
Done, server (`alerts.py`): every alert goes encrypted and signed through Google to all phones of admins. Without a confirmation in 30 seconds it goes out through ntfy or Telegram. A silent test every day at 9:00, and one warning at 18:00 that names the phone. *Send a test alert* in the viewer. Alerts name the camera as the owner named it.
Done, introducer version 3: paired devices and home can send each other messages. The limit for one visitor is 20 a minute, before it was 10. **It needs a new run of the setup.**
Done, Viewer app: *Turn on alerts*, receiving and confirming, its own daily check, and one shared connection (`HomeLine.kt`). Connections on Android 8 and 9 no longer wait forever for a silent server.
Decided by the owner (2026-12-29): the app registers with Google directly, on condition of the daily test now and the app's own question to the introducer in step 5. No test over a whole night. One confirmation is enough, and the test times are fixed.
Verified on an emulator (Android 17) with `viewer-app/device-test/alerts.py`, with the real Google in between: app open, closed and in deep sleep, a lost address, the daily check, a tapped alert without home, and no permission. The older checks `viewer` and `trust` of `run.mjs` passed too.
Verified on this computer: the tests of the introducer (42) and the Viewer app (51), and the parts of the server tests that changed. The new cards in the viewer were looked at in a browser.
Not verified: the real home server and introducer, any real phone with the new app, mobile data, a whole night, Android 8 and 9, and *Your home is silent* on a phone.
Found: Google gives out dead addresses at times (answer 410), so every registration uses a new name.
Found: Google declared its registration tokens outdated in 2026 without a date. The plan names the way out.
Pending, owner, in this order: *Update* on the server, `npm ci --prefix introducer` if needed and `node introducer/setup.js`, the update of the app, *Turn on alerts*, then the tests on real phones: locked on mobile data, swiped away, after a restart, notifications off, *Force stop*, flight mode, home without internet. Keep Telegram set up.
Pending, other: the release of the Viewer app for this commit, a trial of about a week, then the decision on alerts for computers (part G). `README.md` and the open points of the entries below. `dev.onlyguarder.pushtest` is still on the Poco.
Next step: part F with the owner. Step 5 begins only after the trial.
Open question: may the README say that phones need the app?

---

## 2026-12-29, phone browsers closed, quicker return after an internet break (this commit, after 72e4538)

Done, viewer: a phone browser shows only where to get the Viewer app and which address to type there. It sends no request to the server. iPhones read that there is no app for them. Computers and the app are unchanged. `docs/SETUP.md` says the same. **Step 3 of Stage 3 is built.**
Done, server (`outside.py`): while no try reaches Cloudflare, the server tries again after 30 seconds at most, before it was five minutes. Refusals by Cloudflare or the introducer keep the long pauses, because each of those tries uses the daily allowance.
Decided by the owner (2026-12-29): everybody who watches on a phone has the Viewer app, so phone browsers are closed.
Verified: 46 tests of the connection and the app proof. In the desktop app's browser: a computer gets the login, a phone gets the notice also with an old link. The real app on an emulator (Android 17) passed all 30 checks of `run.mjs viewer` with the new page.
Not verified: real phone browsers, a real iPhone (tried only with its name), and the shorter pauses with a pulled cable.
Found: the page goes by the name that the browser gives. *Desktop site* on a phone, and most iPads, still get the viewer. This is guidance and no protection, which the login gives.
Found: the setup page `/admin` still opens in phone browsers. It shows no footage.
Pending, owner: press Update on the server.
Pending, other: `README.md` still says that the viewer opens on any device with a browser, and a change there needs the owner's confirmation. The update to Viewer 0.2.2 on a phone and the open points of the two entries below.
Next step: plan step 4 of Stage 3, Web Push alerts with confirmation and backup, with the owner before building.
Open question: may the README say that phones need the app?

---

## 2026-12-29, Viewer 0.2.1 and 0.2.2, trial of pairing passed, new way of working (this commit, after 25efe97)

Done, Viewer app: 0.2.1 (5f2a44d) keeps an old connection away from the next one. 0.2.2 (25efe97) asks at once when an update is tapped, shows progress and names every refusal. Both are published with their APK; `v0.1.10` is still the latest release.
Done, server and viewer (1cbfa8d): moving a camera into a room that viewers see needs the recent check and leaves a notification.
Done, way of working: the section *Way of working* in `CLAUDE.md`, and CI no longer runs for tags.
Decided by the owner (2026-12-29): one go-ahead covers building and publishing. This replaces the decision that the agent asks before every Viewer app tag.
Verified, part G on the Poco with the real home: pairing, quick reopening (16 times, always one connection), a pulled internet cable, removal, and *Code already used* on a second device.
Verified: CI passed for 25efe97. The update was tried with a test build on the Poco and on an emulator.
Not verified: the update to 0.2.2 on a phone, the final look of the progress bar on a real phone, and the signature of both APKs by a separate comparison (the Poco accepted 0.2.1 over 0.2.0).
Found: after a longer break the server waits up to five minutes before it connects again (`PAUSES_S` in `server/app/outside.py`), so phones show a silent home for longer than needed.
Found: the update from 0.2.1 to 0.2.2 still goes the old, slow way. The new way works from the update after it.
Pending, step 3 of Stage 3: closing the viewer for phone browsers. This also shuts out iPhones, at home too. Steps 4 to 7 follow.
Pending, other: the open points of the entry below. `dev.onlyguarder.pushtest` is still on the Poco.
Next step: close phone browsers, once the owner says that everybody who watches on a phone has the Viewer app.
Open question: does everybody who watches on a phone have the Viewer app?

---

## 2026-12-29, fixes for pairing and admin requests, repaired Guard, Guard 0.1.10 published (commit b5b2a96)

Done, server and viewer (c567890): the fixes proposed in the entry below, among them that only admins pair devices, at home, for an account they choose. Also device names that ran as code in the viewer, ntfy titles in other scripts, pictures that stayed after footage was deleted, and viewers who missed their own messages.
Done, Guard (1ffde3e): recording returns after a restart, pause and recording size from the viewer work, a lost camera keeps its footage, refused recordings no longer block the uploads, a wrong server no longer erases footage, and names in other scripts work.
Done, Guard (b5b2a96), found on the Poco: *After a restart* on the Device page lists every missing setting with a button (`RestartSettings.kt`). The boot receiver has priority 999. An alarm that the running service keeps moving opens the app when the service went silent. An empty password on the lock screen no longer ends the app.
Done, release: the owner allowed the push and the tag. `v0.1.10` is the latest release with `OnlyGuarder.apk` (6,607,437 bytes).
Decided by the owner (2026-12-29): all fixes confirmed, including the six Guard bugs. The agent asks before the Viewer app tag.
Verified: CI passed for b5b2a96 and for the tag. On Windows, 68 of 69 Guard tests pass; `keepsOnlyFramesThatBeatThePeakScore` fails only there.
Verified on the Poco (Android 13, HyperOS) with a separate test build: after a real restart the app opened itself 13 seconds after the unlock and recorded 3 seconds later. Pause, resume, size, lost camera and screen off work. After two crashes on the locked phone Android brought recording back; after a silent stop the alarm did, in 3 min 16 s.
Verified on an emulator (Android 17): a restart report that arrives after the app was opened by hand causes no false notification.
Not verified: the published APK on a phone, its signature, the update from 0.1.9, a restart of the Poco without the three settings, and other phone brands. Names in other scripts were tried only by unit test.
Not verified in a browser: confirming the recent check with password and code, and the offers in the admin password dialog and when removing an own device.
Found: Xiaomi phones need *Autostart*, *Display over other apps* and *Display pop-up windows while running in the background*. Without Autostart nothing starts and nothing is shown. The Guard 0.1.9 on the Poco has Autostart off.
Found: a phone with a PIN records only after the first unlock. Once, Android stopped the service right after a crash ("app idle"), which is why the alarm exists. Android can delay the alarm: with the screen off, the Poco once planned it 6 minutes ahead instead of 2.
Found by reading, `viewer-app` `PairedHome.kt`: `line` is shared between threads, so leaving and quickly reopening the app can close the new connection or leave an old one running.
Found, small and open: the introducer counts refusals only in memory, `IntroducerLine` timeouts on Android 8 and 9, new accounts start with the whole history unread, two requests for one event picture can collide, alerts name the guard id, no default storage limit, `POST /admin/update` has no recent check, and a pause on the phone is lost when the service restarts.
Proposed, not decided: moving a camera into a room that viewers see should need the check and leave a notification, like a group change.
Pending, owner: end old pauses in the viewer (*Resume recording*), press Update on the server, update one phone first, allow its settings under *After a restart*, restart it and check, then the other phones. The Poco needs the settings again, because they were allowed only for the test build.
Pending, step 3 of Stage 3: Viewer app 0.2.1, whose fix is **not written yet**, then part G (pair, remove, a used code, the cable pulled for four minutes), then closing phone browsers. Steps 4 to 7 follow.
Pending, other: the larger rework of the interface, the measurement over a full UTC day, the 24-hour test, and the power-cut test before step 5. Notion was not changed. The test app, its footage and the test server are removed; `dev.onlyguarder.pushtest` is still on the Poco.
Next step: ask how the update of the server and the first phone went, fix `PairedHome.kt`, ask for the tag `app-v0.2.1`, and then do part G.
Open question: should moving a camera into a visible room need the check and leave a notification?

---

## 2026-12-29, Stage 3 pairing and offline alarm, step 3 parts A to F, Viewer 0.2.0 and an inspection for gaps (commit b577131)

Done, parts A to C: Guard 0.1.9 with the repaired updater, the test of the viewer inside an app, and Viewer 0.1.0 for use at home, all published.
Done, part D (c951fda): introducer version 2 with `/device`, the list of devices and a limit on tries. Part E (15c261b): `server/app/pairing.py`, the table `paired_devices` and the requests under `/me/pairings` and `/me/paired-devices`.
Done, part F (011cf04, 54f2450): *Paired devices* in the viewer, the page for computers in `introducer/page/`, pairing and a scanner in the Viewer app (first library: ZXing 3.5.3), `docs/SETUP.md` part 5. Report: `docs/REPORT_2026-12-29.md`.
Done, release: the owner updated the server and ran the setup, then allowed the tag `app-v0.2.0`. The release has the APK with the same signature as 0.1.0, and v0.1.9 is still the latest release.
Verified: CI passed for b577131. 445 server tests on Windows (5 known `flock` failures), 39 introducer tests, 35 app tests. Pairing, all refusals, a silent home, a wrong clock and removal were tried on an emulator with a local server and introducer.
Verified on the Poco: Viewer 0.2.0 is installed. A test build paired with a throwaway home through *Pair this phone* and was removed again; it is uninstalled.
Not verified: the scanner on a real phone, the app's connection to the owner's real introducer as seen by the agent, a pulled internet cable, and how the update to 0.2.0 went. The owner did not say whether the setup showed a warning about the rate limit.
Found by the owner: a viewer account can pair its own phone and approve it on the same phone. The plan never said this clearly, and the agent should have asked.
Found, pairing (tried on a throwaway server): no admin is told about a new device. A viewer's new code ends an admin's open code, and a viewer can fill the list of 200. Switching the second factor off keeps the pairing. A code can be made through Tailscale, although the plan asks for a home session. Removing a paired device leaves its login working, and *Accounts* does not say so.
Found, admin requests (older code): these work without the recent check and leave no notification: delete footage, also protected, stop recording, remove a camera, change Telegram, ntfy, Home and Away or the storage limit, and make a camera code. A code for an existing camera lets another phone replace it, and the name and room are lost.
Found, small: `/docs` and `/openapi.json` open without a login at home. A phone that is paired again keeps its old entry in the list. No request gave a viewer admin rights or the camera of another room.
Not inspected: the Guard app, `admin.html`, and the paired devices on the real server. The owner was asked to look at these in Accounts.
Proposed, **not confirmed and not built**: only admins make codes, for an account they choose and only from the home network. A notification for every new device. Switching the second factor off removes the paired devices of the account. Removing a device offers to end its logins. Dangerous admin requests need the recent check and leave a notification; Home and Away needs no check but is recorded. Expected: server and viewer only, so *Update server* is enough.
Pending, step 3: the fixes above, then part G (pair, remove, a used code, the cable pulled for four minutes), then closing phone browsers. Steps 4 to 7 follow.
Pending, other: the larger rework of the interface, the measurement over a full UTC day, the 24-hour test, and the power-cut test before step 5. Notion was not changed. `dev.onlyguarder.pushtest` is still on the Poco.
Next step: get the owner's answer about the proposed fixes, then build them with a test for every gap, before part G.
Open question: does the owner confirm all proposed fixes, including that only admins can pair devices?

---

## 2026-12-28, Stage 3 pairing and offline alarm, trial of the one-button setup and plan for step 3 (commit 2c4b6fa)

Done, trial: Node.js 24.24.0 (SHA-256 checked) and Wrangler 4.177.0 ran on the home server from a temporary folder. A second introducer was deployed, answered, and was deleted. The login was ended and the folder removed.
Done, documents: `docs/INTRODUCER_BUTTON_PLAN.md` (the button, with the results of the trial), `docs/PAIRING_STEP_3_PLAN.md` (step 3) and a line for `introducer/` in `CLAUDE.md`. No program code was changed.
Done, Notion: the Roadmap has a table of the seven steps at the top, and *Remote Access and Alerts* says what is built. Both pages were read again after the change.
Decided by the owner (2026-12-28): the button is wanted although the agent advised against it. It runs as a separate user without access to the footage and is built in step 6. The measurement can wait.
Verified: the installed server files are identical to aa6b1c2, the service restarted at 20:52 and was not restarted by the trial, and CI passed for c9c1fd9.
Verified: `account:read`, `workers_scripts:write` and `offline_access` were enough. Cloudflare's list showed that the second introducer and its storage were gone and that the working one had not changed. The old login was refused right after the logout.
Verified: in Cloudflare's local engine, waking the introducer writes no extra rows. A draft of the separate service passed `systemd-analyze verify` on the home server and was not installed. The pairing link fits into the viewer's present QR code.
Not verified: the count against Cloudflare's own numbers, the button's isolation with the real tools, a start from the service, the choice of a `workers.dev` name, and what Cloudflare's approval page listed (the granted permissions were read from Wrangler's login file).
Found: `wrangler delete` ends with an error although the deletion worked, so check Cloudflare's list. The approval covers every Worker in the account. The Update button cannot register a new service, so the button needs one run of the installer with `sudo`.
Found, for step 3: `introducer/src/index.js` was written for one connection. Every connection may send `alive`, a new one closes all others, and the check for silence closes all. This must change before devices connect.
Pending, Stage 3: the measurement, steps 3 to 7, then the viewer app and computer page. The 24-hour and power-cut tests from `docs/LONG_RUN_TEST.md` are open; the power-cut test is needed before step 5. After a push, turn the two plan names on the Notion Roadmap into links. Its older sections are from 2026-12-26 and were not checked.
Pending, measurement: any full UTC day from 2026-12-29. Compare *Yesterday (UTC)* in Cloud limits with the *Metrics* tab of the introducer at Cloudflare, with the time zone there set to UTC. Expected: about 4,300 rows, 2,900 requests and a duration far below 13,000 GB-s. Near 11,000 means that the introducer never sleeps.
Next step: when the owner has the Poco and the cable ready, prepare the test of alerts through Chrome on the locked phone, with `experiments/push-test/send.mjs` and a page served through the cable. Its result can change step 3. Do not build step 3 before the owner approves it.
Open question: is `docs/PAIRING_STEP_3_PLAN.md` approved, including the changes to `introducer/src` and one new run of the setup? Should the device page ask for notifications only in step 4? Should the introducer move to a Cloudflare account of its own?

---

## 2026-12-28, Stage 3 pairing and offline alarm, step 2 part C, the Cloud limits page (commit aa6b1c2)

Done, break test: the owner unplugged the internet cable for about 95 seconds. The server noticed the lost connection after about 20 seconds and was connected again about 2 seconds after the internet returned, without a restart.
Done, message (44868c7): a false or missing certificate is now explained with both causes, no internet at home or a new setup. Before, the text blamed only the introducer's certificate.
Done, page (aa6b1c2): Settings, *Cloud limits* (admins), with today's written rows and requests against 100,000, the last report, yesterday's numbers and one warning a day at 70%. New: `server/app/cloud_limits.py`, the table `cloud_usage` and the settings `cloud_reported_at` and `cloud_warned_day`. The introducer did not change.
Decided by the owner (2026-12-28): after "commit and move on", part C was started. The page is built; the measurement and the trial have not started.
Verified: on the home server, in a temporary folder with the installed Python, every test passed, and 5 were skipped because they need Node.js. On Windows: 409 passed, 9 skipped, 5 known `flock` failures, and one failure in `test_packages.py` that came from parallel runs and passed alone.
Verified: nine removed protections each made a test in `test_cloud_limits.py` fail. A database went through af56968, the new version, af56968 and the new version again. The page was checked in a browser with example numbers, also at phone width.
Not verified: the page with real reports, the Update button with this version, a break longer than three minutes, and a connection that goes silent without being cut (up to about 80 seconds are expected).
Not known: which permissions Cloudflare listed (the owner does not remember), the time until the first connection, and whether the logout was confirmed.
Found: during the break something other than the introducer answered with a certificate that is not valid, probably the router. This is not proven. A test shows that the server refuses such an answer and sends it no signed proof.
Found: parallel pytest runs that share a temporary folder delete each other's files. Give each group its own `--basetemp`. For Linux, pack a full `git archive`; without `.github` or with Windows line endings, 7 tests fail.
Pending, Stage 3: the measurement and the trial of part C, steps 3 to 7, then the viewer app and computer page. Before step 4, a short test of alerts through Chrome on the locked Poco. The 24-hour and power-cut tests from `docs/LONG_RUN_TEST.md` are open. `CLAUDE.md` does not list `introducer/` yet. Notion was not changed.
Next step: the owner presses Update. After one full UTC day (it starts at 02:00 at home), tell the owner which numbers to read from Cloudflare's page and compare them with *Yesterday* on the page. Expected: about 4,300 rows and 2,900 requests. Then announce the trial before starting it, and give a recommendation about the button.
Open question: does the owner still want the trial, which downloads Node.js and Wrangler to the home server and creates a second introducer? May `CLAUDE.md` get a line for `introducer/`? Update Notion to the approved plan?

---

## 2026-12-28, Stage 3 pairing and offline alarm, first deployment of the introducer (commit af56968)

Done: the owner pressed Update, created the free Cloudflare account and ran the setup. The introducer runs at Cloudflare, and Settings, Outside connection shows *Connected* (reported by the owner). No code was changed in this session.
Done: part C was studied and explained to the owner. **The owner has not confirmed it yet**, so no code may be changed for it.
Verified: the installed files are identical to af56968, the service has not restarted since the update, and all three CI jobs passed. The owner searched the service log since the update and found no errors or warnings.
Verified: for ten minutes the server sent a sign of life every 60 seconds over one unchanged connection, and every one was answered in under 0.1 seconds. The same connection was still open at 20:16.
Verified: Cloudflare asked for no payment card (reported by the owner). This settles the question in section 13 of the plan for this account.
Not verified: the return after a break on the real network, the permissions that Cloudflare listed, the time until the first connection, and whether the logout was confirmed. The owner ran the setup outside the agent's view. On the owner's computer no login folder of the tool is left.
Not verified: the real daily use, and the logout when the terminal window is closed during a setup.
Proposed, bars: a page *Cloud limits* in Settings for admins, with written rows and requests against 100,000 a day and the time of the last report, a table `cloud_usage` (day, kind, amount), and one warning a day at 70%. The stop at 90% waits for step 3 and the 30-day chart for step 6. The introducer does not change. A damaged report or a busy database must not end the connection.
Proposed, measurement: after the Update with the bars, one full UTC day, then the owner reads rows, requests and duration from Cloudflare's page. Expected: about 4,300 rows and 2,900 requests. Cloudflare's own figures count every message, although billing counts 20 messages as one request.
Proposed, trial: in a temporary folder on the home server, download Node.js from nodejs.org with a checked SHA-256, run `npm ci` for `introducer/`, `wrangler login --device`, deploy a second introducer under its own name, delete it, log out and remove the folder. This needs the owner's yes, because it downloads programs. If it works, the real button is built in step 6.
Found: Cloudflare lets only its own programs use the login with a code, so the server cannot do this login without Wrangler. The code is valid for five minutes.
Found: Node.js 24 is a download of about 32 MB, and `introducer/node_modules` takes about 190 MB on Windows. Wrangler needs Node.js 22.19 or newer.
Found: the trial cannot test the choice of a `workers.dev` name, because the owner's account already has one. The later button must ask for it, since Wrangler otherwise chooses a name by itself.
Found: a later button would run Wrangler on the computer that holds the footage. Give the owner a recommendation after the trial, before building it.
Pending, Stage 3: the break test, part C, steps 3 to 7, then the viewer app and computer page. Before step 4, a short test of alerts through Chrome on the locked Poco. The 24-hour and power-cut tests from `docs/LONG_RUN_TEST.md` are open. `CLAUDE.md` does not list `introducer/` yet. Notion was not changed.
Next step: ask the owner for the three missing answers (permissions, time until connected, logout) and for a yes to part C. For the break test, the owner unplugs the router's internet cable for three minutes while the agent watches; expect *Not connected* within about 90 seconds and *Connected* within about five minutes after the cable is back.
Open question: is part C confirmed as proposed, including the temporary downloads on the home server and the second test introducer? May `CLAUDE.md` get a line for `introducer/`? Update Notion to the approved plan?

---

## 2026-12-28, Stage 3 pairing and offline alarm, step 2 part B (commit 8bd0c19)

Done, connection: `server/app/outside.py` keeps one outgoing connection to the introducer in its own thread. It is off until an address is saved. Pauses after a failure grow from 5 seconds to 5 minutes.
Done, alert: *The outside connection has been down for ten minutes.*, once for each break, also across a restart. In Home mode it is only stored.
Done, page: Settings, Outside connection (admins), with the state, the reason, *Set up*, *Run the setup again* and *Disconnect*. The code works once and for ten minutes and needs a recent check.
Done, setup tool: `node introducer/setup.js` logs in to Cloudflare, asks for the server's address and the code, deploys under a random name, saves the address and logs out. A repeated setup updates the same introducer. `docs/SETUP.md` has section 1.8.
Done, CI: the job `introducer` also runs `server/tests/test_outside_engine.py`, the server against the real introducer code. A skip fails there.
Decided by the owner (2026-12-28): the *Disconnect* button and the repeatable setup.
Verified: on the home server, in a temporary folder with the installed Python, 394 passed and 5 skipped (they need Node.js). On Windows: 385 passed, 9 skipped, 5 known `flock` failures; 20 introducer tests passed.
Verified: 14 removed protections each made a test fail. A database from deb3d4f opened in the new, the old and the new version again with all its data and the same keys.
Verified: 75 seconds with the real one-minute timing against the local introducer, then a break and a return. The page was checked in a browser.
Not verified: CI on GitHub, the Update button with this version, the real Cloudflare login and upload, the payment card question, the real daily use, and the logout when the terminal window is closed during a setup.
Found: Wrangler chooses the public `workers.dev` name by itself when an AI agent starts it, so the tool gives it a clean environment. A new Cloudflare account has no such name yet; the owner types a neutral one.
Found: Wrangler always asks for `offline_access` (stay logged in) besides `account:read` and `workers_scripts:write`. Its login page waits two minutes.
Found: the server does not send a failed alert again. When the internet at home is down, Telegram cannot be reached and the alert is only in the viewer. The offline alarm in step 5 covers this case.
Found: the Update button never updates the introducer. After a change in `introducer/src`, the setup must run again.
Pending, Stage 3: the first deployment, part C (Cloud limits bars, measurement, one-button trial), steps 3 to 7, then the viewer app and computer page. Before step 4, a short test of alerts through Chrome on the locked Poco. The 24-hour and power-cut tests from `docs/LONG_RUN_TEST.md` are open. `CLAUDE.md` does not list `introducer/` yet. Notion was not changed.
Next step: check CI. The owner presses Update and creates the free Cloudflare account; if it asks for a payment card, stop. Then ask the owner before the first deployment with the setup tool.
Open question: may `CLAUDE.md` get a line for `introducer/`? Update Notion to the approved plan?

---

## 2026-12-28, Stage 3 pairing and offline alarm, step 2 part A (commit 2c9a0e8)

Done: the owner pressed Update; step 1 is installed on the home server with both packages, and the service runs.
Done, introducer: `introducer/`, a Cloudflare Worker with one Durable Object. It is not deployed, and the server does not use it yet.
Done, protocol: the server opens `/server` with a time and a P-256 signature over the text in `introducer/src/proof.js`. Every signature works once, clocks may differ by five minutes, and a refusal tells the right time or the newest time used. Without `SERVER_PUBLIC_KEY` nobody is let in.
Done, connection: `{"type":"alive"}` every minute, answered with today's use. A check runs every minute and closes the connection after three minutes of silence. It sends no alarm; that is step 5.
Done, CI: the job `introducer` runs `npm ci`, `npm test` and `npm run check` (a build without upload).
Step 2 is split in three. Part B: the server's connection, Settings, Outside connection, the ten-minute alert and the setup tool, followed by the first deployment. Part C: the Cloud limits bars, the measurement and the one-button trial. The owner confirmed only part A; the details of B and C were explained but not yet confirmed.
Verified: 12 introducer tests pass in Cloudflare's local engine, and six removed protections each made a test fail. The CI commands passed in a clean copy.
Verified: `cryptography` and `websockets` connected to the local introducer from Python, with a throwaway key and the signature changed from DER to 64 bytes. This check is not in the repository.
Verified: server tests on Windows: 355 passed, 9 skipped, 5 known `flock` failures.
Not verified: the new CI job on GitHub, anything on the real Cloudflare network, the payment card question, the real daily use.
Found: in the local engine, a close does not reach a connection that has never sent anything. The server must send its first `alive` at once and connect again when no answer comes.
Found: expected use is about 4,300 written rows a day, not 1,500 as in section 4 of the plan, because each minute writes three rows. That is about 4% of the free limit. The plan also leaves out the limit of 13,000 GB-s a day; one object stays below it even if it never sleeps.
Found: a plain `wrangler login` asks for every permission, including billing. Request only `account:read workers_scripts:write`, and tell the owner first if more is needed. `wrangler login --device` works without a browser on the same computer, which makes the one-button trial possible. The home server has no Node.js.
Found: Cloudflare's pages do not settle the payment card question. `workers.dev` refuses some standard program names such as Python urllib, so the server should send its own `User-Agent`.
Pending, Stage 3: parts B and C, steps 3 to 7, then the viewer app and computer page. Before step 4, a short test of alerts through Chrome on the locked Poco. The 24-hour and power-cut tests from `docs/LONG_RUN_TEST.md` are open. `CLAUDE.md` does not list `introducer/` yet. Notion was not changed.
Next step: push when the owner asks and check the CI job. Then explain part B and wait for confirmation before changing code.
Open question: may `CLAUDE.md` get a line for `introducer/`? Update Notion to the approved plan?

---

## 2026-12-28, Stage 3 pairing and offline alarm, step 1 (commit deb3d4f)

Done: step 1 of `docs/PAIRING_AND_OFFLINE_ALARM_PLAN.md`, section 10. No visible change.
Done, packages: `cryptography` and `websockets` are in `server/requirements.txt` and load only when used. `serve.py` starts uvicorn with `ws="none"`, because uvicorn otherwise loads `websockets` at every start.
Done, keys: `server/app/keys.py` with `server_key(db)` and `web_push_key(db)`, both P-256, stored in `settings`. A damaged key is reported and never replaced. The caller commits.
Decided by the owner (2026-12-28): the keys are created when first needed, not at start. Nothing calls them yet, so the real database has no keys until step 2.
Done, sessions: `session_user` accepts only sessions whose `channel` is `home`.
Done, CI: tests marked `needs_package(...)` are skipped while the package is missing, and fail when `ONLYGUARDER_REQUIRE_PACKAGES` is `1`, as set in `ci.yml`.
Verified: CI passed on deb3d4f, on Linux with both packages. On the home server without them, the updater's own test command gave 363 passed and 6 skipped in 79 s, including a real server start and a Guard upload.
Verified: a database from 02d16ed opened in the new version, the old one and the new one again with all its data and the same keys. The keys appeared in no readable page and not in the log.
Not verified: the Update button with this version, which installs the two packages for the first time. Ready-made files for the server's processor and Python 3.13 exist.
Tooling: on Windows the 5 `flock` tests still fail. After the update, the installed Python on the server has the packages, so all tests can run there.
Pending, Stage 3: steps 2 to 7, then the viewer app and computer page. Before step 4, a short test of alerts through Chrome on the locked Poco. The 24-hour and power-cut tests from `docs/LONG_RUN_TEST.md` are open; the power-cut test is needed before step 5. Notion was not changed.
Next step: the owner presses Update. Then plan step 2 (sections 4, 8 and 10) and wait for confirmation. The owner creates the Cloudflare account; if it asks for a payment card, stop.
Open question: update Notion to the approved plan?

---

## 2026-12-28, Stage 3 plan for pairing, the introducer and the offline alarm (commit 74564af)

Done: `docs/PAIRING_AND_OFFLINE_ALARM_PLAN.md`, approved by the owner. It has seven steps that can each be released alone (section 10). No code was changed.
Decided by the owner (2026-12-28): WebRTC with paired devices is the official plan for remote access. Web Push replaces ntfy, also in the install script; the existing ntfy setting is removed last, after alerts work on real devices.
Decided by the owner (2026-12-28), section 11: the device page comes from the owner's Cloudflare account; only admins' devices get alerts; the alarm is sent after three minutes of silence, also in Home mode; no Telegram backup for the offline alarm at first; the first setup may use the owner's Windows computer.
Decided by the owner (2026-12-28), setup: one guided screen, no six-digit number to compare, and a trial of the one-button Cloudflare setup in step 2.
Found while planning: browsers offer notifications and key storage only on secure addresses, so the home address over plain HTTP cannot pair a browser. A small public page without a login is needed (section 1).
Packages: `cryptography` and `websockets` are needed and are not on the home server. The updater stays unchanged: the packages load only when used, tests skip without them, and CI must fail on such a skip (section 9).
Verified: the plan was compared with the server code, the updater and Cloudflare's current documentation. Both packages have ready-made files for the home server's processor and Python 3.13. Both diagrams rendered; the pairing diagram had a small wording change afterwards.
Not verified: whether Cloudflare asks for a payment card, alerts through Chrome on the locked Poco, a whole night of sleep, sending from the home server, and the real use of the free allowance (calculated only).
Pending, Stage 3: the seven steps, then the viewer app and computer page. That part first needs an experiment to choose a WebRTC library for the server. Notion was not changed, so its pages still describe the older plan. The 24-hour and power-cut tests from `docs/LONG_RUN_TEST.md` are open; the power-cut test is needed before step 5 is released.
Proposed, not decided: a signature check in the updater, SSH only with keys, fixed package versions with checksums (section 12).
Next step: build step 1 of section 10 after the owner asks for it: the two packages, the server's keys, the check that the home address accepts only `home` sessions, and the CI rule.
Open question: none for step 1. Update Notion to the approved plan?

---

## 2026-12-28, Stage 3 login protection, step 4, and faster updates (commit 3f20fd2)

Done, step 4 (1ecb2b4), the last step of `docs/LOGIN_PROTECTION_PLAN.md`: a session can be extended, but never beyond 24 hours after the login. Sensitive account changes answer with status 428 when the last check is older than ten minutes; the viewer then asks for the password and a code (`POST /me/check`) and tries again.
Done, *My security*: a password change (`PUT /me/password`) and the list of trusted devices with a Remove button (`GET` and `DELETE /me/devices`). Removing a device ends its sessions and its trust. A new password ends the other sessions of the account and removes its other devices.
Done, faster updates (3f20fd2): `server/tests/conftest.py` makes password checks quick in the tests only, and `test_password_strength.py` guards the real strength. The tests in the owner's update took 73 s, before that an estimated 5 to 6 minutes.
Decided while building: a login on a remembered device, where no code was asked for, is not a recent check (`verified_at` is 0), because a stolen password would otherwise be enough to make new recovery codes. Setting up, replacing or switching off the own second factor still asks every time.
Decided while building: sessions from before step 4 run to their end and cannot be extended. Removing a device also ends sessions that do not know their device.
Verified: 356 server tests passed on the home server and CI passed on 3f20fd2. A database made by c90ffc9 opened in the new version, the old one and the new one again with all its data. The new screens were checked in a browser with throwaway data, also at phone width.
Verified on the owner's server (2026-12-28): the Update button installed this version and the service runs. The owner tried the new version with a list of checks and reported that everything looks great, without naming the single checks.
Not verified: whether the QR code was scanned with a real authenticator app (not confirmed by name), printing the recovery codes, the 24-hour limit in real use (tests only), and pairing a real Guard phone with the pairing limits.
Known limits: the server cannot tell whether someone connects from outside, so a viewer using Tailscale is not asked for a second factor. Safari on an iPad may be listed as a Mac.
Tooling: run the test files in parallel, at most 3 processes with `nice` on the home server. The rules for SSH are unchanged: tests and reading only, in a temporary folder.
Pending, Stage 3: pairing, introducer and offline alarm, then the viewer app and computer page (order of work in the Notion page `444863b5-a4da-8146-87b6-f1bee64c8365`). Notion was not changed, so Roadmap, Architecture and Open Decisions still describe the older plan. The 24-hour and power-cut tests from `docs/LONG_RUN_TEST.md` are still open.
Next step: get the owner's answers to the two open questions, then write a plan for pairing, the introducer and the offline alarm for review before any code changes.
Open questions: are WebRTC with paired devices the official plan, and does Web Push replace ntfy, including the wish for ntfy in the install script? Both now block the next part.

---

## 2026-12-28, Stage 3 login protection, step 3 (commit f7dcc92)

Done, login: a code from an authenticator app is asked for on a new device and then every 30 days on each device (`POST /login`, then `POST /login/code`). Ten recovery codes each replace one code. Wrong codes count like wrong passwords, only a complete login clears the count, and five wrong codes after a right password warn the admins even in Home mode.
Done, admin rule: without a second factor an admin can watch, but `require_admin` refuses everything else, including reading Settings and starting an update. Only `GET /admin/update` stays readable, so the update page can report the result.
Done, viewer: *My security* in Settings, open to every account; the QR code is drawn in the viewer. Admins can reset the second factor of others. The recovery command also removes the old second factor and its recovery codes.
Done, small parts of step 4: `sessions.verified_at` and `sessions.channel` (only `home` so far), and a direct check of password and code when a person changes their own second factor. After a login with a recovery code, a new authenticator needs only the password for 15 minutes.
Verified: 327 server tests passed on the home server (Debian 13) in a temporary folder, and CI passed on f7dcc92. A database of 0b79b8b opened with its users, passwords and open sessions, worked again in the old version, and then again in the new one. Setup, wrong code, recovery code login, server recovery and the locked admin view were checked in a browser with throwaway data. The QR code matched the encoder bundled with npm in all 1,680 comparisons.
Not verified: scanning with a real authenticator app, printing the recovery codes on paper, the Update button with this version, and the login on the owner's own devices.
Known limit: the server cannot tell whether someone connects from outside, so a viewer using Tailscale is not asked for a second factor. A lost phone that is logged in stays so until its session ends, the password is changed or a new authenticator is set up.
Tooling: tests that log in as an admin with only a password pass `admins_need_second_factor=False` to `create_app`. `gh` is not installed on the owner's Windows machine; the public GitHub API shows the CI result. The owner allows SSH to the home server for tests; the installed server and its data stay untouched.
Pending, Stage 3: step 4 (24-hour session limit, ten-minute recent check, password change and device list in *My security*), then pairing, introducer and offline alarm, then the viewer app and computer page. Notion was not changed and still describes the older plan. The 24-hour and power-cut tests are still open.
Next step: the owner presses Update and sets up the second factor right after it. Then build step 4 from sections 4, 5, 6 and 8 of the plan.
Open question: are WebRTC with paired devices the official plan, and does Web Push replace ntfy? Neither blocks step 4.

---

## 2026-12-28, Stage 3 login protection, steps 1 and 2 (commit 61c5b89)

Done, plan: `docs/LOGIN_PROTECTION_PLAN.md` with seven pictures in `docs/images/login-plan`, approved by the owner with its three recommendations (section 10).
Done, step 1: each trusted device has its own limit for wrong passwords and unknown devices share one per account; five free tries, then waits from 30 s to 15 min, kept in the database. Wrong pairing codes count per code: 5 per network address, 20 in total. New tables `trusted_devices`, `login_attempts`, `pairing_attempts`.
Done, step 2: `server/recover.sh` and `app/recover.py` print a one-time code for an admin (15 min), used on the new "I can't log in" page of the viewer through `POST /login/recover`. New table `admin_recovery`. `docs/SETUP.md` describes it.
Verified: 280 server tests passed on the home server (Debian 13) in a temporary folder, and CI passed on 61c5b89 for server and Guard. The lockout and a full recovery were checked in a browser on a local test server. For step 1, a database of 4b54ff5 opened with its users, and the old version could open it again. The owner updated the server and reported that the test of the recovery command with real `sudo` succeeded (2026-12-28).
Not verified: pairing a real Guard phone with the new limits; the lockout on the owner's own devices.
Decided by the owner (2026-12-28): second factor required for admins and for anyone connecting from outside, optional for viewers at home; the code is also asked for at home, on a new device and then every 30 days; an admin without a second factor can watch but change nothing.
Tooling: on Windows, 5 tests in `tests/test_update.py` fail because `flock` is missing. To test on Linux, pack with `git -c core.autocrlf=false archive`, otherwise the shell scripts get Windows line endings. New Python packages would break the Update button, because `update.sh` runs the tests before it installs packages.
Pending, Stage 3: step 3 (second factor and recovery codes), step 4 (session limits, recent check, device list), then pairing, introducer and offline alarm, then the viewer app and computer page. Notion was not changed, so its Roadmap, Architecture and Open Decisions still describe the older plan. The 24-hour and power-cut tests are still open.
Next step: build step 3 from sections 2 and 3 of the plan. Recovery must then also remove the old second factor and its recovery codes.
Open question: are WebRTC with paired devices the official plan, and does Web Push replace ntfy? Neither blocks steps 3 and 4.

---

## 2026-12-28, Stage 3 feasibility: alerts and video on mobile data (commit a169b85)

Done: `experiments/push-test`, a separate Android app and a sender (`send.mjs`) for encrypted Web Push without a Firebase project; `experiments/webrtc-test`, a test player that carries a recording over WebRTC (`node run.mjs pc|public|phone 480p|720p|speed`). Nothing in `guard/`, `server/` or `viewer/` changed.
Done: the plan, diagrams, costs, risks and test results are in Notion, "OnlyGuarder: Remote Access and Alerts" (`444863b5-a4da-8146-87b6-f1bee64c8365`).
Verified, alerts: on the Poco (Android 13), locked on LTE, alerts arrived in about 1 s, 2 s after five more minutes and 1.2 s after an hour, with no battery exemption for the app. The 3 encryption tests pass, including the RFC 8291 example.
Verified, video: Chrome on the Poco reached the PC over LTE directly through STUN in 0.4 to 0.5 s, with no relay. 720p with load-ahead played 11.5 of 12 s over one connection and 10.6 over four; without load-ahead it played 4 of 12 s. Each case was run once.
Not verified: a whole night of sleep (the hour reached only light sleep), alerts sent from the home server, other phones and mobile networks, Android WebView, iPhone, real recordings, live video. The cause of the slow WebRTC speed (1.1 to 3.4 Mbit/s against 10 to 19 for a plain download) is not known.
Decided by the owner: Web Push for phones and computers, delivered through Google, with Telegram as backup (2026-12-27); no Funnel or other public login page; the relay (TURN) stays off by default (2026-12-28).
Proposed, not decided: WebRTC with paired devices as the official plan; one connection with load-ahead and a smaller copy of 720p and 1080p on mobile data; a mixed Kotlin and WebView viewer app; a cloud limits tab.
Tooling: the old `com.google.iid.TOKEN_REQUEST` broadcast gets no answer; registration works through the Messenger connection in `GoogleMessaging.kt`. `experiments/push-test/build.sh` builds with a short Java folder outside AppData (`~/.jtmp`), because folders under AppData fail. The test key and test videos are in the ignored `data/` folders and exist only on the owner's Windows machine.
Pending: login protection, then pairing, introducer and offline alarm, then the viewer app and computer page (order of work in the Notion page). Roadmap, Architecture and Open Decisions in Notion still describe the older plan. The 24-hour and power-cut tests from the entry below were not touched. The older `CLAUDE.md` edits are now committed.
Next step: write a login protection plan for the owner to review before changing code. In `server/app/main.py`, five wrong passwords lock the login for everyone for ten minutes (`MAX_FAILED_ATTEMPTS`, `failed_logins`) and the session cookie has no Secure flag. The plan needs a second factor, recovery after a lost phone, and a lockout that strangers cannot trigger for everyone.
Open question: does Web Push replace ntfy, including the earlier wish for ntfy in the install script?

---

## 2026-12-27, Stage 1 defects, v0.1.7 and Stage 2 server load (commit 1ba3cec)

Done, Stage 1 (d41065c, released as v0.1.7): playback speed, zoom and position survive new motion and a page rebuild; the incidents of the day list has a fixed height and scrolls; live and event pictures from the Guard are turned like the footage; the update installer should open when the download ends while the app is on screen; `ci.yml` builds the Guard and runs its unit tests.
Done, Stage 2 (1ba3cec): playing a motion clip copies the footage (`copy_clip`) and shows the label and time as subtitles; downloads are cut and stamped in one encode (`export_clip`), one at a time; prepared clips are pruned after a day or above 2 GB and removed when footage of that camera is deleted; dragging the timeline seeks once, on release; Settings, Server shows processor, memory, disk and uptime to admins (`GET /admin/system`); `app/soak_report.py` lists footage gaps, and `docs/LONG_RUN_TEST.md` holds the long-run test steps.
Verified: CI passed on both commits, and the v0.1.7 release has `OnlyGuarder.apk`. 208 server tests passed on the home server (Debian 13), including the ffmpeg and updater tests; the 3 tests of the gap report passed on Windows and in CI. Viewer changes were checked in a browser with generated footage. Owner reported that Stage 1 works and the Poco test passed (2026-12-27). Opening a 10-second generated 1080p clip on the home server took 20.8 s of processor time before and 0.25 s after.
Not verified: Stage 2 with real phone footage or on the installed server; the installer fix, which only the update after v0.1.7 can show, because the old app does the downloading. A played clip starts on a keyframe, so it can begin slightly early (about a second is expected on the phones, not measured there).
Correction: the entry below says v0.1.6 is not released. It was released on 2026-12-26.
Tooling: the Guard compiles on the owner's Windows machine with JDK 17. Gradle there needs `JAVA_TOOL_OPTIONS=-Djdk.net.unixdomain.tmpdir=<short folder>`. On Windows `EventPictureQueueTest.keepsOnlyFramesThatBeatThePeakScore` fails (renaming over an existing file) and `tests/test_update.py` has 5 failures; both pass on Linux.
Decided by the owner (2026-12-27): no power off control, for security; remote access must not depend on a VPN that someone can forget to turn on; the install script should set up ntfy; PC integration is parked.
Proposed, not decided: overlays drawn on the Guard only if measurements still call for it (the server was almost idle when checked); lockdown that keeps the Guards recording, locks their screens and sounds an alarm, started by hand.
Pending: Update server, then the 24-hour and power-cut tests; Notion Roadmap not updated; `CLAUDE.md` has uncommitted edits that were there before this session; `temp_script.js`, `test_drawtext.py`, `find_ffmpeg.py` and `check_ffmpeg_again.py` are still in the repository root.
Next step: after the server is updated, run the 24-hour test from `docs/LONG_RUN_TEST.md` and read its report. Then Stage 3: HTTPS access without a VPN, a second login factor, a login lockout that strangers cannot trigger for everyone, ntfy in the installer with token support, and a restart control behind the admin password.
Open question: is a small monthly fee for a relay server acceptable, or must remote access be free?

---

## 2026-12-26, Guard live preview orientation and size (commit fb9b368)

Done: the preview transform now undoes only the display turn and works in view pixels; the old one also turned the picture by the sensor mounting angle and scaled as if view pixels were buffer pixels, which matches the Poco screenshots from v0.1.5 (1080p). The math is in `PreviewFit` with corner tests in `PreviewTransformTest`.
Done: the Compose preview box takes the recording shape, is centred and is limited by the height between the status bar and the bottom navigation. One layout serves portrait and landscape, so the TextureView is not removed when the phone turns. A display listener covers the flip between the two landscape sides.
Done: the recording size is set on the surface again after a resize, because TextureView replaces it with the view size and the next camera session would read that. Unused View-based preview sizing was removed. Recording, upload and the orientation hint are unchanged.
Verified: 54 pure JVM Guard tests passing, including 480p, 720p and 1080p for every display turn. `ReleaseUpdateTest` was not run here, because no `org.json` library was available.
Not verified: no device test. The Android app has not been compiled anywhere: there is no Android SDK here, `ci.yml` runs only the server tests (which passed on bddfea7), and the release workflow has not run.
Release: v0.1.6 is not released. Pushing the tag from the agent session was refused with HTTP 403, so the tag is not on GitHub.
Pending: push the tag v0.1.6 from a machine with permission (`git tag -a v0.1.6 origin/main -m "OnlyGuarder 0.1.6"`, then `git push origin v0.1.6`), check that the release has `OnlyGuarder.apk`, then a Poco test of it in portrait and both landscape sides, at each recording size, including a turn while the preview runs and a wait past one minute (the next segment opens a new camera session). `ci.yml` has no Guard build or test job.
Next step: push the tag and watch the Guard release run; if the build fails, fix the compile error before installing anything.
Open question: add a Guard compile and test job to `ci.yml`?

---

## 2026-12-23, landscape preview fit (commit 4c65a91)

Done: the Guard live preview now fits the frame in landscape. The 55% height cap added in ac16a10 is no longer used in landscape. In landscape the frame is the largest centred rectangle with the recording shape, computed by `PreviewFit` (guard/app/src/main/java/dev/onlyguarder/guard/PreviewFit.kt). The controls sit in a scrollable panel beside the preview. Portrait keeps its stacked layout and sizing formula. Rotation only changes layout params (the manifest already handles orientation), so the preview stream is not restarted.
Verified: pure JVM Guard tests 49 passing, including 7 new in PreviewFitTest (16:9 and 4:3 in landscape and portrait areas, containment and ratio, empty input). MainActivity.kt parses without syntax errors.
Not verified: the Android app was not compiled (no Android SDK here), so type errors are possible; no device test on the Poco; the report that controls could not be reached in landscape is not explained by the code, because the old layout already had a ScrollView.
Pending: Poco device test: landscape should fill the screen with the whole frame visible and the controls should scroll; rotate back and confirm portrait is unchanged; confirm the preview stays live through rotation. Notion Roadmap not updated.
Next step: run the Poco test. If the frame or the controls are wrong, send a screenshot and the logcat lines for SegmentRecorder.
Open question: none.

---

## 2026-12-23, overlay time and Guard preview buffer (commit 0d6c9ab)

Done: motion-clip overlay advances per frame from the clip start (drawtext pts localtime expression); committed earlier as cba3dc3 and checked in this session.
Done: Guard live preview fix in guard/app/src/main/java/dev/onlyguarder/guard/MainActivity.kt. The preview surface buffer size is set once when the surface is attached; a resolution change re-attaches the surface; a layout change only moves the picture. Merged to main as 0d6c9ab (fast-forward from cba3dc3).
Verified: server suite 198 passed, 0 skipped on Linux (ffmpeg 6.1.1), including the real-ffmpeg test that compares frames at 0.2 s and 60.2 s of a 61 s clip and checks the first frame against an event-start clip.
Not verified: the Android app was not compiled (no Android SDK here); the Guard preview fix was not run on the Poco; the root cause (a7cdd78 resizing the live preview buffer) is inferred from the diff, not confirmed on a device; no pure JVM test covers the fix.
Pending: Poco device test of the preview (after rotating to landscape, after a resolution change, after leaving and returning to the Live screen; check logcat for SegmentRecorder); Notion Roadmap not updated; branch fix/guard-preview-buffer still exists on origin; README.md still describes the old admin panel (needs the owner's approval); the eight defaults in docs/UI_SCOPE.md section 9 still await confirmation.
Correction: the Batch 3 entry below names commit b85b18d. Batch 3 is b00f70c; b85b18d is Batch 2.
Next step: run the Poco device test. If the preview still fails, build 2200711 and a7cdd78 on the Poco to find the breaking commit.
Open question: delete the branch fix/guard-preview-buffer? The repository has moved to mintyross/OnlyGuarder; should the remote URL be updated?

---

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

