# Plan for video from anywhere

Status: written on 2026-12-30 against commit `b1f0970`, and changed on the same day after the owner's questions. The trial of step 1 **was run on 2026-12-30 on the Poco over mobile data and met every goal,** see `experiments/phone-trial/README.md`. On the same day the owner accepted all five recommendations in section 9. **Steps 2 to 4, the home server, the recordings in the app and smooth live video, are built.** Step 5 comes later, as a program for the computer and not as a page (section 9, the fourth).

Changed: the switch has a confirmation and alerts (section 4). HTTPS runs through the line service to the server (section 5), and live video uses it too (section 3). No second app appears on the phone (section 6).

It builds on three things. WebRTC with paired devices was decided on 2026-12-28. Pairing, the introducer and the Viewer app exist. The library was compared on 2026-12-30, see `experiments/webrtc-home/RESULT.md`.

## The plan in short

**Away from home, the Viewer app shows the same screens as at home.** It connects directly to your home server, encrypted from end to end. You log in with your password and your code. The router needs no open port, and no footage passes through Cloudflare.

**At home nothing changes.** The app uses your Wi-Fi as today, and the new way starts only when home does not answer there.

The work has five steps. The first is a short trial with your phone on mobile data, because one part of the plan was not proven. It is done.

| Step | What you have afterwards |
| --- | --- |
| 1 | The answer whether the plan works on your phone and your mobile network |
| 2 | A home server that is ready, with no visible change |
| 3 | **All screens and recordings from anywhere**, with a slow live picture |
| 4 | A smooth live picture from anywhere, protected like the recordings |
| 5, later | The same in a program on your own computer |

## 1. How a connection starts

```mermaid
sequenceDiagram
  participant A as Viewer app
  participant I as Introducer
  participant S as Home server
  participant L as Line service at home
  A->>A: Home does not answer on this network
  A->>I: Signed request with the phone's address
  I->>S: Pass it on unread
  S->>S: Is the device paired, and is access from outside on?
  S->>L: Expect this phone
  S-->>I: Signed answer with the address of home
  I-->>A: Pass it on
  A->>L: Direct encrypted connection
  A->>S: HTTPS through this connection, then password and code
  S-->>A: Screens, pictures and recordings
```

**Both sides sign.** Each request contains the fingerprint of the key that encrypts the connection. The introducer passes it on, but it cannot change it or put itself in the middle. The phone checks the server with the key from the pairing, and the server checks the phone.

**The introducer needs no change for phones.** It already passes signed messages between a paired phone and home, up to 8 kB each. One request fits. The further connections of section 2 are arranged through the first one, so an opening needs only a few of the 100,000 free requests of a day.

**The addresses are sent after one second at most.** In the experiment the useful ones were known after 0.01 s, while waiting for the end of the search took many seconds.

The goal is a first screen within three seconds. On 2026-12-28 the direct link itself took 0.4 to 0.5 s over LTE.

## 2. Recordings

The app already answers every request of the viewer page itself. Today `HomeServer.kt` sends them over Wi-Fi. **There it gets a second way**, so the screens, the timeline, jumps, captions and downloads work without a change in the page. A tapped alert opens its event in the same way.

**Four connections side by side carry the data.** The server cuts each answer into numbered pieces and gives the next piece to the connection with the least waiting. The app puts them in order again. In the experiment, one connection fell to 1.1 to 2.4 Mbit/s with packet loss, and four reached 4.1 to 9.4.

**Little waits inside each connection.** Otherwise a jump would first receive old data for many seconds. The app also says when it no longer wants an answer, and the server stops at once.

| Size | Needed speed | Data for one minute | Data for one hour |
| --- | --- | --- | --- |
| 480p | 0.9 Mbit/s | 6.5 MB | 0.4 GB |
| 720p | 2.6 Mbit/s | 19 MB | 1.2 GB |
| 1080p | 4.1 Mbit/s | 31 MB | 1.8 GB |

**These are the original recordings.** Your home internet must send at this speed, and your mobile plan pays for the data. A smaller copy for mobile data is left out for now, because the server would have to compress every minute again. In step 1 the original 720p played without a pause, so it is not needed on that line.

## 3. Live video

**What exists today is a series of pictures.** While somebody watches, a camera phone sends up to 15 pictures a second to the server, 640 by 480, without sound. At home this works well. From outside each picture is sent whole, which at 15 a second needs several Mbit/s by estimate.

**In step 3 the live view works as today, only slower.** The page asks for the next picture when the last one has arrived, so it adapts by itself.

**In step 4 the server turns these pictures into a video.** *ffmpeg*, which the server already has, compresses them as H.264 to less than 1 Mbit/s. The compressed pictures travel **through the same HTTPS as everything else**, so nobody on the way can watch. The page unpacks them with a function of the web view and draws them.

**An earlier version of this plan used a *video track*,** the method of video calls. Its encryption ends in the line service, which could then have seen the live picture. It is dropped.

**The price was measured before it was built, and it is small.** `experiments/webrtc-home/live.py` runs the whole way over imitated lines, with 15 pictures a second. The numbers of what was built are in section 8.

| Line | Pictures shown | Usual delay | 95% within | Stops over half a second in 30 s |
| --- | --- | --- | --- | --- |
| 20 Mbit/s, 0.5% loss | 99% | 0.12 s | 0.24 s | none |
| 20 Mbit/s, 2% loss | 98% | 0.12 s | 0.38 s | none |
| 8 Mbit/s, 0.5% loss, far away | 98% | 0.16 s | 0.30 s | none |
| 8 Mbit/s, 2% loss, far away | 73% | 0.16 s | 0.74 s | 9 |
| 1 Mbit/s, 0.5% loss, far away | 97% | 0.18 s | 0.45 s | 1 |
| 0.4 Mbit/s, 0.5% loss, far away | 45% | 0.40 s | 1.16 s | 12 |

**A slow line shows fewer pictures instead of falling behind.** The server leaves a picture out before compressing it when the phone has not received the earlier ones. When the web view cannot unpack the video, the page goes back to single pictures.

**The Guards do not change for this.** The price is that the live view has no sound and stays at 640 by 480. Real camera video with sound needs a second recording stream on the camera phone. Whether an old phone such as the Galaxy J5 can do this next to its recording is unknown, so it would be a part of its own.

**The live view ends by itself** after ten minutes with the question *Are you still watching?*, but only outside your home. It also ends when you leave the page or the app, or watch a recording. This saves mobile data and the battery of the camera phone.

## 4. Who gets in, and what is allowed

### Three proofs

| Proof | What it shows |
| --- | --- |
| The key of the paired device | It is a device that an admin added at home |
| The password | It is the right person |
| The code from the authenticator app | A stolen password is not enough |

An account without a second factor cannot connect from outside. The code from outside is asked for separately: a phone that is remembered at home still needs it.

**A login from outside belongs to one paired device.** The session is marked `remote` and carries the device. Home sessions are refused from outside, and remote ones at home. A copied session is therefore useless on any other device. It ends after four hours, or after 24 hours when it is extended, as at home.

**Every login from outside that needed the code is reported to all admins**, with the name of the account and the device.

**Removing a paired device ends its connections and logins at once.** This also becomes possible from another paired device, so you can remove a lost phone while you are away.

### What is possible from outside

This is a recommendation, see section 9.

| Allowed | Only at home |
| --- | --- |
| Live view, recordings, events, downloads | Deleting footage, cameras, rooms or accounts |
| Notifications, and switching to *Away* | Creating accounts, changing roles and groups |
| Switching to *Home*, after the password and code are confirmed again | Pairing phones, computers or cameras |
| Protecting footage from being deleted | Pausing recording, sensitivity and recording size |
| Removing a paired device, after the same check | Telegram, the outside connection and the offline alarm |
| Changing the own password | *Update server*, storage limit and clean up |
| Looking at the settings | Second factor and recovery |

**The reason is a thief with your unlocked phone.** They could watch, but they could not erase what the cameras saw or switch the cameras off. The update is on the right side because a failed one could cut you off while nobody is at home.

**New functions are closed from outside until somebody opens them.** The server has about 100 requests, and it keeps a list of the ones allowed from outside. A test fails when a new request is on neither side. The page hides what is not possible, but the server decides.

### A switch for everything

*Settings*, *Outside connection* gets **Video from outside**, which is off until an admin turns it on. The setup guide gets a step for it. It can only be changed at home.

**The switch could be used against you.** Somebody at your home with an admin's login could cut you off. The protections are the same as for the offline alarm:

| Moment | What happens |
| --- | --- |
| Before turning it off | A box says how many devices are connected, that they are cut off at once, and that it can only be turned on again at home |
| To confirm | Password and code are checked again |
| Turning it off | All connections from outside end at once. All admins get an alert with the name and the time |
| Turning it on | All admins get an alert too, because this opens a way into the home |
| The line service stops by itself for five minutes | All admins get an alert |

**The alerts do not need the video connection.** They go through Google, with Telegram as the backup, so they arrive although the video is cut off.

**Turning it off is not delayed**, because it is also the emergency brake. The alert tells you, but you cannot turn the switch on from far away. Otherwise somebody with a stolen phone could do it too.

## 5. The line service at home

The part that talks to the internet is a separate program with a user of its own. This follows the service for the setup of the introducer, which already works this way.

```mermaid
flowchart LR
  P["Your phone"] <-->|"direct connection"| L["Line service<br/>passes on, cannot read"]
  L <-->|"the same data, unopened"| S["Home server<br/>accounts, footage, keys"]
  P -.-|"HTTPS from end to end"| S
```

**It cannot open the footage, the database or the keys.** It only passes data on, and it cannot reach other devices at home. The server gives it a random ticket for each accepted connection, and only the server knows which device belongs to it. The service cannot invent a device.

**HTTPS runs through it, from the app to the server.** The connection to the line service is encrypted, but that encryption ends there. So the app and the server put HTTPS inside it. The line service carries only unreadable data: no passwords, no logins, no recordings and no live video.

**No bought certificate is needed.** The phone knows the server's key from the pairing and accepts no other. The login is also signed with the key of the phone, inside the HTTPS, so the line service cannot pretend to be a paired device.

**What remains.** Somebody who took over the line service could cut connections, and see the addresses of the phones and when and how much they load. Two other ways were considered. A login that never sends the password would protect only the password. Merging the line service into the server would put footage and keys next to the library that talks to the internet.

**A trap in the present code must be closed.** The server treats requests from its own computer as coming from home:

```python
return address is not None and address.is_private and not any(address in network for network in TAILSCALE)
```

Requests that the line service passes on would count as home, and somebody outside could pair devices. They therefore arrive at an entrance of their own, a file that only the two programs can open. Everything from there is marked as outside by the server itself, and never counts as home.

**Recording comes first.** The service runs with low priority and a memory limit. It accepts three devices at once at the start. If it stops, only access from outside is missing.

**The packages stay apart.** *aiortc* brings well over 100 MB, mostly ffmpeg libraries. It gets its own folder, so a faulty package cannot stop the server. The updater that is installed today calls only `introducer-service.sh` after an update, so that script starts the new one. One press on *Update* is then enough. The download can take longer than the two minutes that the updater waits, so it runs by itself afterwards, and *Outside connection* shows how far it is.

## 6. The part in the app

**Android brings WebRTC along in its web view**, the same part that shows the viewer today. The app opens a second, invisible one with a small program of our own. That program holds the connections and hands the data to the app.

| | Android's web view (recommended) | A library in the app |
| --- | --- | --- |
| Size of the app | Stays below 1 MB | Many times larger |
| Security updates | From Google Play, by themselves | Only with a new version of our app |
| Use for computers | The same program works in the browser | Has to be written twice |
| Proven | Yes, on the Poco over mobile data | Widely used, but not tried here |

Step 1 decided this: the web view is fast enough, so the app needs no library.

**That program cannot read anything either.** The HTTPS ends in the app itself, so the invisible web view passes on unreadable data, like the line service. It is part of the signed app, loads nothing from the internet and shows no page. The key of the phone and the login stay with the app, as today. A login from outside is stored apart from the login at home.

**There is no second app.** The invisible web view is a part of the Viewer app and has no icon. The trial of step 1 uses a test app without an icon. It is started over the USB cable and removed at the end.

**When the network changes**, for example from Wi-Fi to mobile data, the app looks for home again. The first time, you log in once for outside. After that, both logins stay valid beside each other.

## 7. When it does not work

**Some networks do not allow a direct connection**, mostly mobile ones that share one address among many people. How many is not known: one mobile network was tried, and it worked. The way out would be a *relay*, which passes on the encrypted data. **It stays off, as decided on 2026-12-28, and is not part of this plan**, because it could cost money and needs further permissions at Cloudflare. The app says clearly what happened, so we learn how often it is needed.

| What the app says | When |
| --- | --- |
| *Your home has been silent since 14:32.* | The introducer has no contact with home |
| *This network does not allow a direct connection. Try another Wi-Fi or mobile data.* | Both sides answered, but no way was found within 15 seconds |
| *Video from outside is turned off. An admin can turn it on at home.* | The switch is off |
| *Your home server is too old for this. Update it at home.* | It does not know the request |
| *This phone was removed.* | It is no longer paired |

Access through Tailscale stays possible until you decide otherwise.

## 8. Order of work and tests

Each step is a separate change with its own tests, and can be released alone.

### Step 1: a trial with your phone (done)

A small test app **without an icon** opens an invisible web view on the Poco, on mobile data. It is removed at the end. The home server plays a *generated* video from a temporary folder, as in the last experiment. Nothing is installed on the server, and no real footage is used. Your part is the phone on the USB cable for about 15 minutes, with Wi-Fi off.

| Question | Goal |
| --- | --- |
| Does the connection start? | Within 2 seconds |
| Does 720p play over four connections? | One minute with at most one pause |
| How long does a jump take? | At most 3 seconds |
| What does HTTPS inside the connection cost? | The speed stays high enough for 720p |
| Does live video through HTTPS show? | At least 12 of 15 pictures a second, at most half a second late |

If a second mobile network or a Wi-Fi elsewhere is at hand, the first question is repeated there. If the speed is not enough, the smaller copy from section 2 comes back into the plan.

### Step 2: the home server (done)

The line service with its registration, the entrance for outside, remote sessions, the list of allowed requests, the signed request and answer, the HTTPS, and the switch with its confirmation and alerts. The switch says that it needs a newer app.

**Tests.** A request from outside never counts as home. Each forbidden request is refused, also with an admin's session. A home session does not work outside, nor a remote one at home or with another device. Removing a device ends its connection within a second. A repeated or changed request is refused. **The line service never sees readable data:** a test looks for a known password, login and picture in everything that it passes on. A false server key is refused. The switch sends its alerts in both directions. Without the packages, the server starts and records. `server/tests/separation/prove.py` is extended and proves in CI that the service reaches neither footage nor keys. Two real ends exchange data in CI, also over a network with delay and loss.

**Built differently from the plan.** The step in the setup guide comes with step 3, because nobody can finish it before the app exists. The further connections of a phone are arranged through its first one, so the introducer needs no change. The service needs Python 3.12 or newer, which Debian 13 has.

**For step 3:** `server/app/remote.py` describes the messages, the signatures and the login, and `server/line/service.py` the pieces inside the connections. `server/tests/phone.py` is a small working phone.

### Step 3: recordings in the app (done)

The second way in `HomeServer.kt`, the login from outside, the messages of section 7, and what the page hides from outside. Released as a new Viewer version. **This is the first step that you will notice.**

**Tests.** The order and completeness of the pieces, a cut connection in the middle of a video, stopping an answer, and the change between Wi-Fi and mobile data. On the emulator the complete way with a throwaway server and introducer. On your phone, one session with real recordings.

**Built differently from the plan.** When home gives no answer at all, the app cannot know whether the server is too old or just starting, so it says both. After a failed try it waits 15 seconds and later up to five minutes before the next one, because every try uses the introducer, which the alerts need too. A person who taps *Try again* does not wait. The line ends a minute after the app was left.

**For step 4:** `Outside.kt` opens the line, `LinePage.kt` and `assets/line.js` hold its connections, `Tunnel.kt` orders the pieces, and `HomeHttps.kt` speaks HTTPS through them. The live view still loads single pictures. The question *Are you still watching?* belongs to step 4.

### Step 4: smooth live video (done)

The server compresses the pictures, and the page shows them, with single pictures as the way back.

**Tests.** Only cameras that the account may see. It ends when the page closes. The load on the home server with three viewers while all cameras record, measured there. The picture on a slow, imitated line.

**Built differently from the plan.** The page does not read one endless answer. It keeps three short requests open, each of which waits for new pictures and says what has arrived. So the server knows what the phone has, although the line service can hold back up to 1 MB. This needs no change in the app: Viewer 0.7.0 shows the video as soon as the server is updated. The pictures travel as text, which adds a third to their size, because the app hands only text to the page. `server/app/live.py` describes the requests.

**Measured on the home server** with `server/tests/measure_live.py`, played cameras with 15 pictures a second and generated pictures of a room. The delay runs from the finished picture at the camera to the unpacked one at the viewer.

| Line | Pictures a second | Usual delay | 95% within | Stops over half a second in 25 s |
| --- | --- | --- | --- | --- |
| None imitated, inside one computer | 15.2 | 0.03 s | 0.04 s | none |
| 20 Mbit/s, 0.5% loss | 14.1 | 0.13 s | 0.20 s | 3 |
| 1 Mbit/s, 0.5% loss, far away | 13.9 | 0.37 s | 0.70 s | 3 |
| 0.4 Mbit/s, 0.5% loss, far away | 7.1 | 0.85 s | 1.32 s | 15 |

The stops on the first two mobile lines come from lost requests of the played phone, which waits a second before it repeats one. Loss only on the way to the phone caused none.

| Four cameras record at home, and | Server | Line service | Encoders |
| --- | --- | --- | --- |
| nobody watches | 8% | 0% | 0% |
| three of them send 15 pictures a second, as for a viewer at home | 78% | 0% | 0% |
| three phones watch these three from outside | 99% | 14% | 39% |

The numbers are percent of one of the four processor threads. Recordings and pictures arrived as quickly as without viewers. Most of the load is the time and the name that the server writes into every picture, which is the same at home. One video needs about 0.6 Mbit/s.

### Step 5: a program for the computer (later)

**Decided by the owner on 2026-12-30: a program that is installed on the computer, and not the page at Cloudflare.** Like the Viewer app, it brings its own code and checks the server's key from the pairing. It shall show live pictures on several monitors and have strong tools for watching and searching. Which tools and which technology is open, and it gets a plan of its own before anything is built. A computer must be paired at home in any case, so the main advantage of a page, that it opens on any computer, would not count here.

**The page, which was not chosen,** would work like this. The page at Cloudflare gets the viewer from home, checks its signature and shows it. A *service worker*, a small program in the browser, answers pictures and videos. The early experiment already played a recording this way. The introducer needs an update for this, with the button that exists.

**It would protect less than the app.** The page comes from Cloudflare. Whoever controls that account could deliver a changed page that reads a login typed into it. The app brings its own program and does not have this weakness. A page in a browser also cannot check the server's key as the app does, so the HTTPS of section 5 would need another solution there.

### The database and updates

Only one column is added: the paired device of a session. The older version accepts only sessions marked `home`, so after a failed update it ignores the others. Footage, accounts and pairings are not touched.

## 9. Decisions for the owner

**All five recommendations were accepted on 2026-12-30.**

**First: what is possible from outside?** Recommended: the table in section 4, so watching and everyday things, but nothing that deletes or switches off. The other choice is everything as at home. It is more convenient, and a thief with an unlocked phone could erase evidence.

**Second: how often is the code asked for outside?** Recommended: at the first login of a phone and then every 30 days, as at home. Your password is still needed for every login. Asking for the code each time is stricter.

**Third: is a live view without sound enough at first?** Recommended: yes. It needs no change on the camera phones. Sound and a sharper picture would get a plan of their own, starting with a test on the J5.

**Fourth: should computers get it too?** Recommended: decide after step 4. The phone covers most cases, and the page for computers is the weakest point of the system. Decided after step 4: yes, but later and as a program, see step 5 in section 8.

**Fifth: is it off until an admin turns it on?** Recommended: yes, because it opens a new way into your home.

## 10. What could go wrong

| Case | Result | Protection |
| --- | --- | --- |
| Phone stolen while unlocked and logged in | The thief can watch until the login ends, at most 24 hours | Remove it from another device. Nothing can be deleted from outside |
| Password stolen | No access | The paired device and the code are missing |
| Introducer taken over | It can block connections and see addresses and times | Signatures and end-to-end encryption |
| Fault in *aiortc* | At worst the line service is taken over. It can cut connections | It cannot read what it passes on, because of the HTTPS. Its own user has no access to the stored footage or keys |
| Somebody turns the switch off | You cannot watch from outside | Confirmation with password and code, and an alert to all admins |
| Cloudflare not reachable | No new connection from outside. Open ones continue | At home everything works |
| Slow internet at home | Pauses in recordings | Three devices at most, and live video that adapts |

## 11. Not known yet

How many mobile networks allow a direct connection. One does, with one phone. The size of real live pictures: all measurements used generated ones.

This plan does not include the relay, sound in the live view, a smaller copy of recordings, iPhones, Guard token encryption, or a PIN or fingerprint lock.

## Summary

You open the app anywhere, log in, and see what you see at home. Recordings come first, smooth live video second, and a program for the computer later. Nothing that deletes or switches off works from outside. Only your phone and your server can read what travels between them. Recordings and smooth live video are built. The program for the computer gets a plan of its own.
