# Plan for the first serious release: OnlyGuarder 1.0

Status: draft, written on 2026-12-31 against commit `4bf7ad2`. The owner decided that this comes before the AI, and gave the order of the steps on the same day. The details, the goals and the answers in section 10 are proposals. The preparation in section 2 is done, and of step 1 the frame, both themes, the phone menu, the Dashboard, the page of a camera, Cameras, Events, the player, the settings, everything before the login, the Guard, the pairing page and the Viewer app are built. What the owner missed after the first try is listed at the end of step 1.

## The plan in short

**Version 1.0 means that a stranger can set it up from the guide alone, and that it then runs without help.** Today it runs in one home, with its builder beside it.

The work has five steps in the owner's order. A short preparation comes before them, and the invitation of people after them.

| Step | What you have afterwards |
| --- | --- |
| Before, **done on 2026-12-31** | No picture of your home in the README, a private way to report security problems, and tests that notice when the new look breaks something |
| 1 | **A new design**, the same in the viewer, both apps and the two small pages |
| 2 | **A tidy project**, without leftovers in files, releases and tags |
| 3 | **Bugs hunted on purpose**, under abuse, and a proof that the tidy-up removed nothing important |
| 4 | **Documents for visitors**: a README like a scout book, which points to results and plans that are written well |
| 5 | **Version 1.0**, with updates that are safe for other homes |
| Afterwards | **People**: first two or three homes, then the public |

## 1. What exists today

Checked on 2026-12-31, before the work of section 2.

| Part | What was found |
| --- | --- |
| Visibility | The repository is public, with no description, no topics, 0 stars and 0 forks |
| History, all 172 commits | **No key, no real address and no recording was found** by a search for known shapes. The commits show the e-mail address of the git account |
| Pictures | **`guard-live.jpg` and `guard-controls.jpg` show a real room**, with a door and a sheet of paper on it. The paper cannot be read at this size. They are in the README since 2026-12-27, against the rule in `CLAUDE.md` |
| Security reports | The README asks for private reports through GitHub, but **that function is switched off** |
| Updates | *Update server* installs the newest commit of main. **Every push would reach every home that updates**, tested or not |
| README | Says that live video and access from outside are not built, and that the phone ignores *Pause recording* and *Recording size*. All of this is out of date |
| Tests, as counted in `CLAUDE.md` and not run again | 797 for the server, 99 for the Viewer app, 73 for the Guard, 55 for the introducer. **The viewer page, with 6,966 lines, has none**, and CI does not even check its syntax |

## 2. Before step 1

| Work | Who | Why now |
| --- | --- | --- |
| Take the two pictures of a real room out of the README and delete their files | Agent | They are public today. New pictures come in step 4, because step 1 changes the screens anyway |
| Switch on *Private vulnerability reporting* in the settings of the repository, and add a short `SECURITY.md` | Owner, agent | The README points to it already |
| Automatic tests that open every page of the viewer in a real browser and use its main buttons, with drawn cameras, in CI | Agent | **Step 1 changes the part that has no tests.** Without them, a button that stops working is found by chance |

The tests of the viewer do not belong in `server/tests`. The Update button runs that folder in every home, and a home has no browser for tests.

**The old pictures stay in the history.** Removing them there means rewriting all commits and tags, which cannot be undone, and copies may exist anyway. See the first decision in section 10.

## 3. Step 1: a new design, the same everywhere

**Today there are three families of colours.** The viewer and the Viewer app are cool blue. The Guard is green with purple buttons, and steps 2 and 3 of its pairing still have an older blue look. The admin page is plain grey.

| Found | Normalized |
| --- | --- |
| 26 text sizes in the viewer | 6 |
| 14 kinds of rounded corners | 3, and the circle |
| Colours written directly into the page beside the named ones | Only named colours |
| The Guard has its own colours, set in three places | The colours of the viewer, set in one place |
| The Guard's navigation shows the letters G, C and D | Drawn icons |
| The Guard has no icon and shows Android's own | An icon that belongs to that of the Viewer app |
| In *Cameras and rooms*, messages such as *Cellar added.* vanish at once, because the page is rebuilt over them | Messages stay long enough to be read. Done on 2026-12-31, with a test |
| In *Server*, the harmless line *No update has run yet.* is red like an error | Red is only for errors. Done on 2026-12-31, with a test |
| Different words for one thing, such as *Guard*, *camera* and *phone* | One list of words, used everywhere |

**The direction, still a draft:** a dark *control room* with the calm of a home app. Live video comes first, one timeline shows all cameras, and a short headline says the state. Colour has a meaning: green is live, orange is motion or something that waits, red is recording or an error, and the strongest contrast is what is chosen.

**Border lines give the structure.** Cards, rows, buttons and the hours of the timeline have thin lines, in two strengths: one around a thing, a softer one inside it. Shadows are only under menus.

**No function is lost.** The third draft of 2026-12-31 was compared with a list of 155 entries, 136 of them from the viewer and 19 from the Guard. The first list had missed the *general view* of a room and *Extend* for the session, so the list is checked against the code of the page again when it becomes a test. *Setup*, *Alerts* with the offline alarm, *People* and *Remote access* with the free allowance get places of their own in the settings.

**One grid for everything.** A row has a mark, a name and one thing at its end, and all rows of a card start and end on the same two lines. Fields and buttons in a card have one width and one height. A text never breaks into two lines and never leaves its box. A name that is too long is shortened, with the full name under the mouse. A test measures this on every page, from 320 to 1600 pixels, with long names and with large text.

**Features may change to fit.** A row with an arrow opens a window, which replaces the menus with three dots. On a phone the window comes from below. The zoom of the timeline and the preview rate have fixed steps, the dates of the events are one choice, and one bar at the bottom saves all changes of a settings page.

**The menu of the phone** floats above the page. The chosen page shows its name, the others only their icon. The Guard has the same menu.

**Text only where it is needed**, as the owner decided on 2026-12-31. A title names the thing and is not explained below. A picture, a number or a known icon replaces words where it says the same. Every icon still has a name for screen readers and a hint under the mouse. An explanation appears in the moment it matters: before something is deleted, before a protection is weakened, when something failed, and in the setup. On 2026-12-31 the Dashboard had 157 words, the page of a camera 141, and *Storage and alerts* 165.

**Themes:** *System*, *Light* and *Dark*, chosen in the settings and kept on each device. The Guard has the same three.

**The named values are written down once**, in a short `docs/DESIGN.md`. A test compares the viewer, both apps and the small pages with it, as the project already does for its messages.

**Buttons, lists, charts, forms and messages each get one form**, with the same states: normal, touched, chosen, switched off and dangerous. Today the pages build them in several ways.

**Rules for every screen:** it works at the widths of a phone, a tablet and a laptop, with the keyboard alone, with large text, and with enough contrast. Every screen also has a proper empty state, loading state and error state.

**This is a redesign**, as the owner decided on 2026-12-31. The arrangement of the pages may change, not only their sizes and colours. No function is lost: whatever moves keeps a place, and the tests of the viewer check it. First the owner chooses a direction from drafts, then one page is built, and the design goes further only once that page is approved.

**Battery and upload queue on the page of a camera come after the design**, as the owner decided on 2026-12-31. The page has a place for both and shows it as soon as `GET /layout` sends `battery` and `queue_size` for a camera. The Guard already sends both with every heartbeat and the server keeps them, but only `GET /admin/guards` passes them on. So the server needs a small change, with a test, and the Guard probably none.

**The pairing page at Cloudflare changes once.** Every change of its files changes the checksum of the introducer, and each home must then approve an update at Cloudflare. So this page is done in one go.

### After the first try of the new design

The owner tried the new design on 2026-12-31 and named what is missing. **All of it was built on the same day, except the drawing of people and cameras.** The rules are in `DESIGN.md`.

| What the owner saw | What to do |
| --- | --- |
| The system is too plain | An accent colour for the logo, progress bars and key buttons, in the viewer and both apps. Until now a colour always has a meaning, so the accent must not look like *runs*, *motion* or *error*, and `DESIGN.md` gets the new rule |
| A pinch on the timeline only moves the playback | A pinch zooms the timeline |
| The back gesture closes the app | It goes back to the page before, and first closes an open window |
| Three windows lie on top of each other when a device is logged out | Only one window is seen at a time, everywhere |
| Pages snap into place | Short, calm animations for pages, windows and lists, and none for people who switched them off |
| The settings tear when they are scrolled: the bar on top comes loose, and `settings-nav` leaves a gap below | Repair the scrolling, or leave out the parts that stand still |
| Buttons turn blue when they are pressed on a phone | They get a touched state in the colours of the design |
| *People* and *Cameras* in the settings are only lists | **Later:** a drawing of people and cameras, maybe with zones and connections that can be moved |

Found while trying the Viewer app: on a phone on its side, the sign at the top of the rail is slightly cut.

## 4. Step 2: tidy up

**What a home gets today** was read in `install.sh` and `update.sh`: only `server`, `viewer` and `introducer`, without their tests. Experiments are never installed. They do lie in the copy of the project that everybody downloads first, about 300 KB.

| What | Proposal |
| --- | --- |
| `check_ffmpeg_again.py`, `find_ffmpeg.py`, `test_drawtext.py` | Delete. Nothing uses them |
| `experiments/`, five trials | Delete the code. The results move into a well written document in step 4. The code stays in the history |
| Releases and tags | Keep the newest Guard and the newest Viewer app, and delete Guard 0.1.10 and 0.1.11 and Viewer 0.5.0 and 0.6.0 |
| Traces of ntfy and Tailscale | Remove what no home needs any more. The step that ends ntfy in older homes stays |
| Texts and code that nothing calls | Found with tools, then checked one by one |

**What must stay, although it looks unnecessary:**

| What | Why |
| --- | --- |
| `server/tests` | **The Update button runs these tests at home before it installs anything.** Without them, no home can update |
| The newest release of each app | Every phone looks there for its update |
| `experiments/viewer-app-test/server.py` | The phone tests in `viewer-app/device-test` use it, so it moves there first |
| The example files `*_example.json` | They hold the server, the introducer and the app to the same messages |

**The complete list, approved by the owner and deleted on 2026-12-31.** Files can be brought back from the history (`git show 474a28b:<path>`), releases and their numbers of downloads cannot.

| What | Why it can go |
| --- | --- |
| `check_ffmpeg_again.py`, `find_ffmpeg.py`, `test_drawtext.py` | Three old trials in the main folder. Nothing uses them |
| `experiments/`, 65 files | The results are in `docs/RESULTS.md`. On the owner's computer, the folder also holds 110 MB that were never published: built apps and the test data in `push-test/data` and `webrtc-test/data` |
| `docs/images/guard-device.jpg`, `guard-pairing.jpg` | They show a real room, and no document uses them any more |
| `docs/images/login-plan/`, seven drawings | They belong to the finished login plan |
| Finished plans: `ALERTS_STEP_4_PLAN`, `GUARD_UI_PLAN`, `IMPLEMENTATION_PLAN`, `INTRODUCER_BUTTON_PLAN`, `LOGIN_PROTECTION_PLAN`, `OFFLINE_ALARM_STEP_5_PLAN`, `PAIRING_AND_OFFLINE_ALARM_PLAN`, `PAIRING_STEP_3_PLAN`, `REMOTE_VIDEO_PLAN`, `SETUP_STEP_6_PLAN`, `UI_SCOPE` | They are built. Their lasting parts are in `docs/HOW_IT_WORKS.md` and `docs/RESULTS.md` |
| Old notes: `CODING_AGENT_PROMPTS`, `HANDOFF_SLICE3`, `REPORT_2026-12-29` | Nobody needs them any more |
| `docs/HANDOFF.md`, the entries before 2026-12-31 | 25,000 words. The newest ones say where the work stands |
| Releases and tags `v0.1.10`, `v0.1.11`, `app-v0.5.0`, `app-v0.6.0` | Replaced by newer ones. `v0.1.12` and `app-v0.7.0` stay |

**What stays from the first proposal:** `docs/AI_PLAN.md`, because the work on it begins after the release, and `docs/LONG_RUN_TEST.md`, because the long run is still to be done.

**Large files are not split now.** `main.py` has 210 KB and the viewer 319 KB. Splitting them would touch everything right before a release. It comes after 1.0.

**The versions of the server are built here**, see section 7, so that step 3 already tests the new way of updating.

## 5. Step 3: hunting bugs

**Tests are missing where bugs are most likely to be seen.** The server is well tested. The viewer page and the recording part of the Guard are not.

| Part | How it is tested | Good enough when |
| --- | --- | --- |
| Viewer page | The tests from the preparation grow to every button, as an admin and as a viewer | Every page and every button is used once in CI |
| **Abuse by load** | Many cameras and viewers at once, a full disk, a slow disk, thousands of events, cut connections, a wrong clock, power off in the middle of writing | It gets slower, but loses no recording and recovers alone |
| **Abuse by people** | Wrong and huge requests, broken files, guessed codes and passwords, repeated messages. Only against throwaway servers | Everything is refused, and the server keeps running |
| **After the tidy-up** | The files of a fresh installation and of an update are compared with those before it. Every missing file must be on the approved list | No difference without a reason |
| Rights | Every one of the 111 requests is tried without a login, as a viewer of another group, and from outside | None gives more than it should |
| Security | A review of the whole code, above all login, pairing, update and the introducer | No serious finding is open |
| Guard | Emulators with Android 7, 10, 14 and 17, then real phones: turn, lock, restart, lost Wi-Fi, full memory, no permission | No recording is lost without a message |
| Installation | From nothing on a fresh Debian, only with the guide | It works without knowledge that is not in the guide |
| Update | From 0.1.12 and 0.7.0 to 1.0, and a broken update that goes back | No footage, pairing or setting is lost |
| Long run | 24 hours and a power cut, as in `docs/LONG_RUN_TEST.md` | The goals written there |

**The long run blocks nothing.** It runs while other work goes on. It should still have passed before strangers are told that this protects a home.

**Every bug gets a line in one list**, with how bad it is. 1.0 waits for the bad ones only: lost footage, wrong rights, a missing alert, or a setup that gets stuck.

## 6. Step 4: documents for visitors

**The README is a scout book:** short, friendly and in simple words. It answers three questions and points to the rest.

| Question | Answer in the README | Points to |
| --- | --- | --- |
| What is it for? | Two sentences, a picture, and who it suits | |
| How was it achieved? | One drawing of the parts, and the three most interesting solutions | How it works, results |
| How do I set it up? | What you need, five steps, and how long it takes | The setup guide |

| Document | What becomes of it |
| --- | --- |
| `docs/SETUP.md` | Stays the complete guide. Somebody who has never seen the project tries it |
| **How it works**, new | The design and the protection on a few pages, from the plans that are built |
| **Results**, new | The trials as short reports: question, way, numbers, what followed, and what was not tested |
| **Plans**, new | What comes next, rewritten: the AI, the program for the computer |
| 14 finished plans, reports and old handoffs | Leave `docs/` once their lasting parts are in the new documents. The originals stay in the history |
| `docs/HANDOFF.md`, 813 lines | Keeps the entries of the last week |
| `CONTRIBUTING.md`, forms for bug reports and ideas | New |

**What the README must say honestly:** it is made by one person with much help from AI. It has not been checked by independent security experts. It does not replace a certified alarm system. Whoever records must follow the law of their country, and sound is often stricter than pictures.

**The rules in Ukraine** were to be checked *when development is finished*. That moment is now, before 1.0. An agent can collect the sources, but not replace a lawyer.

## 7. Step 5: version 1.0

**The server has versions.** Built on 2026-12-31. A home updates to the newest *release*, from a package at GitHub, and no longer to the newest commit. Until the first release of the server exists, the newest commit is still used. A switch under *Server*, *Install*, keeps a home on the newest changes, so that you try everything first.

| Decision | Proposal |
| --- | --- |
| Numbers | Server, Guard and Viewer app all start at 1.0.0. Later each counts alone |
| Trial version | 0.9.0 goes out as a normal release first, because both apps ignore releases that GitHub marks as a trial |
| Release notes | Written for people: what is new, what is fixed, what to do. A `CHANGELOG.md` collects them |
| Phones | Guards older than 0.1.9 look only at the *latest* release, so that must stay a Guard, as today |

**One check comes last:** the guide is followed from nothing on a fresh Debian and a phone that never had the app, with the files of the release itself.

### The way to 1.0, once the owner has tested

| Step | What happens | Who |
| --- | --- | --- |
| 1 | *Update server* at home installs the newest main, as long as no server was released | Owner |
| 2 | The viewer, both apps and the updates are tried at home, with the list from the last report | Owner |
| 3 | The list in section 4 is deleted. Done on 2026-12-31 | Agent |
| 4 | Trial version: the tags `server-v0.9.0`, `v0.9.0` and `app-v0.9.0`, one after another. Each workflow must pass, and the *latest* release must still be a Guard. The owner asked for it on 2026-12-31 | Agent |
| 5 | Both apps offer their update, and the server goes from main to 0.9.0 and says so. Tried on 2027-01-01: the notifications and the dashboard with one camera were repaired | Owner |
| 6 | The guide from nothing: a fresh Debian and a phone without the app, with the files of the release. CI does the part of the server on a fresh system. By hand it is still to be done | Both |
| 7 | `CHANGELOG.md` gets the parts for 1.0.0, part 1.3 of `docs/SETUP.md` names 1.0.0, and the badge and the sentence about the trial version leave the README. `CLAUDE.md` no longer says that there are no public users. Done on 2027-01-01 | Agent |
| 8 | CI passes, then the tags `server-v1.0.0`, `v1.0.0` and `app-v1.0.0`. The server comes first, because the Viewer app needs it. The owner approved it on 2027-01-01 | Agent |
| 9 | The page of the project at GitHub gets a description, topics, a picture and *Discussions* | Owner |

**Notes for people come from `CHANGELOG.md`.** Each workflow reads the part of its version with `.github/release_notes.py` and stops when there is none, or when it still says *not released yet*.

### Android makes installing harder

Google now demands that developers of apps outside the Play Store are verified. Since September 2026 this applies to users in Brazil, Indonesia, Singapore and Thailand, and in 2027 it is planned for the whole world ([Google](https://android-developers.googleblog.com/2026/03/android-developer-verification-rolling-out-to-all-developers.html)). Without it, a user must go through a longer way, which reportedly includes a wait of 24 hours ([Android Authority](https://www.androidauthority.com/android-developer-verification-rollout-sideloading-flow-3653395)).

There is a free account without an identity card for hobby developers, but only for up to 20 devices. **That is enough for the first homes and not for the public.** Full verification means that Google learns who you are. The present conditions must be read again before you decide. This was a quick search, not a check of every rule.

## 8. Afterwards: people

### Who it is for

**People who have an old phone in a drawer and a small computer at home, and who do not want their living room in a cloud.** They already know words like *home server*. People who want a finished product from a shop are not the first audience.

**There are others, and visitors will ask about them.** [Haven](https://ghacks.net/2017/12/25/haven-turns-old-android-phones-into-privacy-respecting-home-security-systems/) turns one phone into an alarm. [Husk](https://f-droid.org/en/packages/co.xplat.husk/) is open source too and reports movement of a phone's camera. Frigate is a strong server for real cameras. What may set OnlyGuarder apart is the whole chain without a subscription: camera, server, viewer, encrypted alerts, an alarm when home goes silent, and video from outside that nobody between can read. *The others were not tried. That is done before the README compares anything.*

### What to show

| What | Why |
| --- | --- |
| A video of 60 to 90 seconds: old phone, pairing, a person walks past, the alert arrives, the recording plays on mobile data | Shows in one minute what the README needs ten for |
| **A demo to click through** in the browser, with drawn cameras and no server | Nobody has to install anything to understand it |
| A page with results: 15 pictures a second from outside, the app open in about 4 seconds, four test cameras on an old laptop | Measured in trials, and still to be repeated with real camera phones. Such numbers are rare and convince this audience |
| The story of how it was built, also what failed, such as the router that lost packets | People share stories more than features |

**All of it uses drawn scenes or a room prepared for it**, never your home as it is.

### In which order

| Wave | Who | Goes on when |
| --- | --- | --- |
| A | Two or three people you know, each with their own server and phone | Every one of them set it up alone, and it ran for a week |
| B | One place with a kind audience, such as a forum for home servers or a Ukrainian developer community | The questions of the first days are answered, and the guide is corrected |
| C | The big places: Hacker News (*Show HN*), Reddit, Lemmy | Bad bugs from wave B are repaired |
| D | Lists of self-hosted software, app catalogues, and writers who cover this subject | |

**The rules of each place are read on the day of the post.** They change quickly, above all about AI. The forum r/opensource has refused projects made with AI since October 2026 ([Linux Magazine](https://www.linux-magazine.com/Online/News/r-opensource-Bans-AI-Assisted-and-AI-Related-Projects)). The self-hosting community on Lemmy asks for a mark that says where AI helped. Hacker News does not want [comments written by AI](https://news.ycombinator.com/newsguidelines.html). **So you write the posts and answers yourself.** An agent can collect the facts and check them.

**Saying openly that AI helped is the only safe way.** 48 commits have Claude as their author, so anybody can see it.

### How people answer

Bug reports go to *Issues*, questions and pictures to *Discussions* on GitHub. No chat group at first, because somebody has to be there every day. The README says how quickly you usually answer.

**The program itself reports nothing about its users.** The number of downloads, stars and reports is enough to see whether people come. Counting homes in secret would destroy the reason to choose it.

### What success looks like

Not stars. **Ten homes of strangers that still run after a month** are worth more than a thousand visitors. In wave C many people come on one day and most never return, which is normal.

## 9. What this costs you

**Public users bring duties.** Security problems must be repaired quickly, and questions come at bad times. An update that breaks something then breaks it in homes that you cannot reach. You can say in the README that this is a hobby, and you should.

`CLAUDE.md` said until version 1.0 that the project *has no public users*. It now says that strangers may run it too.

## 10. Decisions for the owner

**First: should the pictures also leave the history?** Recommended: delete the files now and leave the history alone. Nothing readable or personal was seen in them. If you recognise something in them that must not be public, the history is rewritten, once and before anybody copies the project.

**Second: do the original plans leave `docs/`?** Recommended: yes, once the new documents hold their lasting parts. They stay in the history for whoever looks for them.

**Third: whose look wins?** Recommended: that of the viewer, for all surfaces. It is the largest, and the Viewer app has it already.

**Fourth: do homes update to releases instead of commits?** Recommended: yes. Without it, 1.0 has no meaning for the server.

**Fifth: verification by Google?** Recommended: the free account for wave A, and the decision about full verification before wave C.

**Sixth: under which name and address do you appear?** Recommended: the present account name, and an e-mail address only for this project.

## Not in this plan

The AI, the program for the computer, an iPhone app, the Play Store, donations, and splitting the large files.

## Summary

Your five steps are the plan. Before them, the two pictures of a real room leave the README and the viewer gets its first tests, because step 1 changes exactly the part that has none. The tidy-up keeps the server's tests and the newest releases, because homes and phones need them for updates. The versions of the server are built before the bug hunt, so that they are tested too. After version 1.0, people come in waves, beginning with two or three homes that you know.
