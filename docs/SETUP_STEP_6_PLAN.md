# Plan for step 6: the button, the setup guide and the 30-day chart

Status: written on 2026-12-29 against commit `55f41e9`. **Approved by the owner on 2026-12-29 with all five recommendations of section 9. Release 1 (parts A to C) is built and installed. Of release 2, part D is on main, and the separation held in CI. Parts E and F are built on the branch `part-e-service-program`. Part G, the trial at home, is left.** Changed the same day after the owner asked for as few steps as possible. It details step 6 of `PAIRING_AND_OFFLINE_ALARM_PLAN.md`, section 10. It replaces sections 1 to 8 of `INTRODUCER_BUTTON_PLAN.md`, which stays as the record of the trial. Section 2 lists what changed.

## The plan in short

**The button** installs and updates the introducer from the viewer. No computer and no terminal are needed any more. Cloudflare's tool runs on the home server for a few minutes, as a separate user that cannot read the footage, the database or the server's keys.

**The setup guide** is one page that shows every step from the second factor to the tested offline alarm, what is done, and what comes next.

**The chart** shows how much of Cloudflare's free allowance was used on each of the last 30 days.

**They come in two releases,** and each needs only *Update*. The button comes second, because it needs a proof that the separation works.

### What is left to do by hand

| When | Steps |
| --- | --- |
| Every update | Press *Update*. **Only if the introducer changed**, the same page goes on and asks for one approval at Cloudflare |
| A new phone | Scan one code, press *Add this device*, answer Android's questions. The app turns on the alerts, and home tests them and the offline alarm by itself |
| A new home | Run the installer, make the admin account with its second factor, create a Cloudflare account, approve once, then the phone as above |

No step needs a computer with Node.js any more, and after the installer no step needs a terminal. The approval at Cloudflare stays, see section 9.

## 1. What you will see

| Where | What is new |
| --- | --- |
| Settings, Setup guide | A list of seven steps, each with its state and one button |
| Settings, Cloud limits | Two charts of 30 days below today's bars |
| Settings, Outside connection | *Set up* and *Update introducer* work in the page. The way from a computer stays below them |
| The phones of all admins | An alert when the introducer is set up, updated or changed |

For a home where everything works, the guide shows only ticks. Its use there is a quick check. Its main use is a new home, a new phone, or finding the step that broke.

The button pays off with every new version of the introducer. Steps 3, 4 and 5 each needed one run of the setup, and remote video will probably need more.

## 2. What differs from the older plans

| Older plan | This plan | Why |
| --- | --- | --- |
| The installer runs once more with `sudo` | The updater registers the service | It already runs as root, so this gives it no new power and saves a step. The installer would copy the server from the clone in the home folder, and an old clone would put an old server back |
| The introducer is updated separately | *Update* goes on with the introducer when it changed | One press for both |
| The tools go into the private temporary folder | They go into `/var/tmp` inside it | On Debian 13, `/tmp` is in memory, and the tools need about 500 MB |
| The page asks for a `workers.dev` name | The page sends a new Cloudflare account to Cloudflare's own page for the name | Without a terminal, Wrangler asks nothing and stops with an error. Our own question would need our own use of the login |
| Nothing about several Cloudflare accounts | The page shows their names and asks which one | Without a terminal, Wrangler stops when a login covers more than one account |
| A different address is refused until an admin confirms it | The program also looks before the upload whether the present introducer is in the approved account | Otherwise a wrong account would get a second introducer before anybody notices |
| The server compares the introducer with its code | The introducer reports which build it is | Its version number changes only with new messages, so a changed page would stay unnoticed |
| Nothing about phones | The Viewer app gets a small change | Today it opens no web page outside your home, so the button to Cloudflare would do nothing there |
| Bars and one chart | One chart for each of the two allowances | Each has its own limit of 100,000 a day, and together they would hide which one is near it |

## 3. The button

### The way of a setup

```mermaid
sequenceDiagram
  participant A as Admin in the viewer
  participant S as Home server
  participant T as Separate service
  participant C as Cloudflare
  A->>S: Set up, after password and second factor
  S->>T: Starts it with a one-time code
  T->>C: Downloads the tools, asks for a login code
  T->>S: The login code
  S->>A: Shows it, with a button to Cloudflare
  A->>C: Approves three permissions
  T->>C: Uploads the introducer, then logs out
  T->>S: Address and result
  S->>A: Connected
```

### What the admin sees

1. *Set up* or *Update introducer* asks for the usual recent check.
2. *Preparing* while the tools are downloaded.
3. The code, the time left and a button to Cloudflare. The page names the three permissions and says to stop if Cloudflare lists any other. The code is valid for five minutes, and a new one is one tap away.
4. *Installing*, *Logging out*, *Connected*. Or one sentence that says what went wrong and what to do.

If the page is closed, the setup goes on, and the page shows its state when it is opened again. *Stop* ends it and logs out.

### The separate user

A systemd service, `onlyguarder-introducer.service`, uses `DynamicUser=yes`: the user exists only while the service runs.

| It can | It cannot |
| --- | --- |
| Reach the internet and the server's own web address | Read `/var/lib/onlyguarder`, where footage, database and keys are |
| Write into its own temporary folders | Change the server, the viewer or the system |
| Read the introducer's code, which only root can change | See other programs, cameras, microphones or disks |
| Use limited memory, at low priority | Run longer than 20 minutes, or gain rights |

It should also not reach other devices at home. systemd can block private addresses, and the home server supports this. The block must still allow the name server, so it is tried on the real network. It is an extra protection and not a condition.

**The login lives in `/run`,** which is only in memory. systemd removes it, the tools and the user when the service ends. A last command logs out before that, also after an error or a timeout. If the logout is not confirmed, the page says where to remove the access at Cloudflare.

### How the server and the service talk

The server may run one more exact `sudo` command, which starts this service and takes no text. It writes the one-time code into a file, and systemd hands only that file to the service. systemd reads it as root, so the file is in a folder that only root can change. Otherwise the server could put a link to any other file in its place.

The service uses `/outside/begin` and `/outside/finish`, like the setup from a computer, and one new address, `/outside/progress`. That one answers only on the server itself and only to the running setup.

**The server does not trust what comes back.** It accepts only known steps, a login code of the expected form, account names as plain text and an address at `workers.dev`. The link to Cloudflare is fixed in the viewer and never comes from the service.

Only one setup runs at a time. A setup and a server update refuse each other. When the service says nothing for two minutes, the page reports that the setup ended.

### The tools

The version and the SHA-256 of Node.js are in the repository, and a wrong file is never started. Wrangler and its packages come from `package-lock.json` with their checksums, and their install scripts stay off. Everything is downloaded for each setup and nothing is kept.

The steps are shared with `setup.js`, so there is one program with two ways to talk to a person.

### Noticing an old introducer

The upload writes a short checksum of the introducer's code into the introducer, and the introducer reports it with every connection. The server compares it with the checksum of its own copy. Line endings do not count, because a Windows copy has different ones. When they differ, the page offers *Update introducer*. **After a server update, the page goes on with this by itself**, and you only approve at Cloudflare. If the page was closed, all admins get one alert that an approval is waiting. Until then, the old introducer keeps working with the new server, as today.

## 4. The setup guide

| Step | Done when | Its button |
| --- | --- | --- |
| 1. Second factor | It is switched on | Opens the present setup |
| 2. Outside connection | The server is connected and the introducer is not too old | *Set up*, or *Update introducer* |
| 3. Your phone | A phone of this admin is paired | *Pair a device*, or *Pair this phone* in the app |
| 4. Alerts on the phone | The phone has confirmed its first test | None. The app starts this right after the pairing, and only Android's questions are left |
| 5. Test alert | A visible test was confirmed | None. Home sends it as soon as step 4 is done. *Send again* if it did not arrive |
| 6. Offline alarm | It is watching, and a test was confirmed | None. Home sends the test after step 5. *Send again* if it did not arrive |
| 7. A second way | Telegram or ntfy is set up. Marked as recommended, not required | Opens *Storage and alerts* |

**The guide has no rights of its own.** Its buttons open the dialogs that exist today, with the same checks. One new address, `/admin/guide`, reads the states and changes nothing.

**The tests of steps 5 and 6 start once for each newly paired phone of an admin.** Phones that are paired already are not tested again. In release 1, step 4 still needs one tap on *Turn on alerts*, which the app offers after the pairing. Release 2 brings the new app that does it alone.

Only the first open step is unfolded. The page looks again every few seconds, so a tick appears while you hold the phone. A step that breaks later loses its tick.

An admin sees a small hint on the dashboard while one of the first six steps is open. *Not now* hides it in that browser. Viewer accounts see neither the hint nor the guide.

Cameras are not part of the guide. They have their own way under *Cameras and rooms*.

## 5. The 30-day chart

**Two charts,** *Written rows* and *Requests*, with one bar for each UTC day, in the style of the present charts in *Server*. A tap or the arrow keys show the day, the number and the percentage.

**The scale follows the highest day.** Normal use is only a few percent of the allowance, so bars on a scale up to 100,000 would be too small to see. The lines for 70% and 100% appear as soon as a day comes near them. The percentage is always written next to the number.

**A day without a report stays empty** and is not shown as zero. The numbers exist since 2026-12-28, so the chart starts almost empty and fills by one bar a day. The present day is marked as unfinished.

The table `cloud_usage` already holds everything. The server only reads 30 days in place of two. Four small rows are added a day, so nothing has to be deleted.

As today, requests from strangers that are refused early are missing, and Cloudflare's own page can show more.

## 6. Installation and updates

**Both releases need only *Update*.** Release 1 teaches the updater three things. It copies `introducer/` from then on, and restores the old copy when an update fails. It works in a folder of its own that only root can change, because the code of the introducer is taken from there. And it runs `introducer-service.sh` from the new version, if there is one.

The updater that runs is always the old one, so the copy of `introducer/` arrives with the update after that. This is why the button comes in a second release.

**Release 2 brings that script.** It registers the service and the one `sudo` rule, and checks both before they are used. If a check fails, the button stays off, the page shows the way from a computer, and the rest of the update goes on. The installer calls the same script, so new homes have the button from the start.

Recording, uploads and the start of the server never depend on any of this. The database gets no new table.

## 7. Tests

**The separation, in CI.** The machines of GitHub Actions have systemd and administrator rights. There the real service must fail to read the data folder, to write into the installation, to see other programs and to gain rights. Its folders and its login must be gone after a normal end, an error, a timeout and a kill. This runs first, before the rest of the button is built.

**The program,** with the present stand-in for Wrangler: a wrong checksum, an expired and a refused login code, several accounts, an account without a name, a wrong account, an error in the upload, a stop in every step, and a logout in every case.

**From *Update* to the introducer:** unchanged, changed, a closed page, a refused approval, and a check of the password that has become too old meanwhile.

**The server:** wrong steps, codes, links, names and addresses are refused. So are a second setup, a setup during an update, a request from another device and a request without a recent check.

**The guide:** the tests start once for a new phone and not again, every state of every step, a step that breaks later, a viewer account, and an admin without a second factor.

**The chart:** no data, one day, missing days, a month boundary, a day over 100%, midnight UTC, and a narrow phone.

**Old and new together:** the new server with the present introducer, the new introducer with the present server, and Viewer 0.4.0 with the new server. The updater goes from the present version to the new one, and back after a failure.

Automatic tests upload nothing to Cloudflare.

## 8. Order of work

| Part | What is built or tried | Your help |
| --- | --- | --- |
| A | The updater: its own folder, and the copy of `introducer/` | None |
| B | The chart | None |
| C | The setup guide. Step 2 still shows the way from a computer | None |
| **Release 1** | Server and viewer | *Update* |
| D | The service and its script, with the separation tested in CI. **If it does not hold, the button is not built** | None |
| E | The program that runs in the service, shared with `setup.js`, and the build checksum | None |
| F | The page, `/outside/progress`, the way from *Update* to the introducer, the alerts to all admins, and in the Viewer app the link to Cloudflare and the alerts right after the pairing | None |
| **Release 2** | Server, viewer and a new Viewer app, which phones install by themselves if they are allowed to | *Update* |
| G | The real run: the same page goes on with your own introducer. Its address must stay the same, the alerts and the offline alarm must work, and nothing may be left on the server | One approval at Cloudflare and one test of each alarm |

If part G fails, `node introducer/setup.js` repairs the introducer from the computer, as today.

## 9. Decisions of the owner

All five were answered with yes on 2026-12-29. For the first one, the owner may still decide otherwise until release 2.

**One approval at Cloudflare each time the introducer changes.** Recommended: yes. It could be saved by keeping the login on the home server. Only root and the separate service could read it. But that login can change every Worker in the Cloudflare account, and it would lie at home all the time, also if the server is stolen. It would save one tap each time the introducer changes. How long Cloudflare keeps such a login alive is also not known. This can be added later without building anything again.

**The updater registers the new service.** Recommended: yes. An earlier version of this plan asked for one command with `sudo` instead. The updater already runs as root, so the command would not make the server safer.

**The introducer stays in the present Cloudflare account.** Recommended: yes, if nothing else of value is in that account. The approval covers every Worker there, so an account of its own would protect the others. Moving would give the introducer a new address, and **every phone and computer would have to be paired again**.

**Two releases.** Recommended: yes. You get the guide and the chart early, and they do not depend on the button.

**An alert to all admins when the introducer is set up or changed.** Recommended: yes. Today this leaves no notice, although pairing a device and pausing the offline alarm do.

## 10. What this does not protect against

**During a setup, a manipulated package could change every Worker in the Cloudflare account.** The separate user protects the footage and not the account. The setup from a computer has the same limit.

A manipulated package could also ask for more rights at Cloudflare. Only the person who approves can notice this, so the page names the three permissions.

Whoever controls the Cloudflare account can still do what `PAIRING_AND_OFFLINE_ALARM_PLAN.md` describes in section 12.

## 11. Not proven yet

The trial of 2026-12-28 ran as a normal user from a temporary folder. In CI, the real tools were installed and built the introducer inside the separate service, and private addresses were blocked. A login and an upload from there, and the block on the real network at home, have not been tried. The page for the name of a new Cloudflare account cannot be tried with the present account, which already has one. What Cloudflare's approval page lists was not written down in the trial, so part G records it.

How Wrangler behaves without a terminal was read in the code of version 4.177.0. The login code was tried without approving it: eight letters and digits, at `https://dash.cloudflare.com/oauth2/device/verify`. The questions for an account and for a name were not tried, and neither were an approval, an upload and a logout with a real login. The facts about systemd come from the manual of version 257 on the home server.

## Summary

Release 1 brings the setup guide and the chart with a normal update. Release 2 brings the button, after CI has shown that the service cannot reach the footage. Your part is to press *Update* twice and to approve once at Cloudflare. The five decisions of section 9 are made as recommended.
