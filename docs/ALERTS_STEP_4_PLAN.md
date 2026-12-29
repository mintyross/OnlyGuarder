# Plan for step 4: alerts anywhere, with confirmation, backup and a daily test

Status: written on 2026-12-29 against commit `8077f5a`. **Approved by the owner the same day**, with the four recommendations in section 11 and a short test in place of a whole night. **Part A passed the same day**, see section 13. **Parts B to E were built on 2026-12-29.** Part F, with real phones, is open. **The trial of a week was postponed by the owner on 2026-12-29, and step 5 does not wait for it.** Part G stays undecided. It details step 4 of `PAIRING_AND_OFFLINE_ALARM_PLAN.md`. Section 2 lists where it differs from that plan.

## The plan in short

**Your home sends each alert to the Viewer app on every admin's phone, wherever the phone is.** The phone tells your home that it has shown the alert. If no phone does so within 30 seconds, the alert goes out the way it does today: through ntfy if it is still set, otherwise through Telegram.

**Once a day, your home tests each phone without a sound.** If the test fails, your home warns you, and the phone also notices by itself.

The alert contains only text. Google delivers it but cannot read it. Pictures and footage are never sent this way.

## 1. What you will see

| Where | What is new |
| --- | --- |
| The Viewer app, once after the update | *Turn on alerts on this phone*, followed by Android's own question |
| The phone, also when locked | For example *Motion: Kitchen*, *Motion at 14:32:10, score 0.81* |
| My security, Paired devices | For each phone *Alerts work, last confirmed today at 09:02*, or what is wrong, and *Send a test alert* |
| Accounts, Paired devices | The same state for the phones of other accounts |
| Telegram or ntfy | Only alerts that no phone has confirmed, with the added line *No phone has confirmed this alert* |

Home and Away work as before. In Home mode, ordinary alerts are stored and not sent. The daily test continues, because it is not visible.

Tapping an alert opens the viewer. Away from home the viewer cannot load yet, so the app shows the text of the alert instead of only an error.

## 2. Decided by the owner, and what differs from the main plan

Decided on 2026-12-28: only admins' devices receive alerts, and ntfy is removed last, in step 7. Decided on 2026-12-29: the app receives alerts directly through Google Play services, without Google's official library, on condition that failures are noticed.

| Main plan | This plan |
| --- | --- |
| A failure shows only when Google says that an address no longer exists | A daily test for each phone, and a check by the phone itself |
| The encryption alone protects an alert | The server also signs each alert, so a false one is refused (section 5) |
| Phones and computers in the same step | Phones first. Computers are the last part and can wait (section 10) |

## 3. The way of an alert

```mermaid
sequenceDiagram
  participant S as Home server
  participant G as Google
  participant P as Viewer app
  participant I as Introducer
  participant T as ntfy or Telegram
  S->>G: Encrypted alert for each admin phone
  G->>P: Delivers it, also to a sleeping phone
  P->>P: Decrypts it, checks the signature, shows it
  P->>I: Shown
  I->>S: Passes it on
  Note over S: No phone after 30 seconds
  S->>T: The same alert, with a note
```

**One confirmation is enough.** If one of three phones has shown the alert, nothing is sent through Telegram. A single broken phone would stay hidden this way, which is why the daily test looks at each phone separately.

**The app confirms only what it has shown.** If alerts are switched off for the app in Android's settings, it does not confirm, and the backup is used. A confirmation does not mean that somebody has *read* the alert.

**In these cases the server does not wait 30 seconds:**

| Situation | What the server does |
| --- | --- |
| No admin phone has alerts turned on | Uses today's way at once, exactly as now |
| No connection to the introducer, so nothing can be confirmed | Sends to the phones and through today's way at once |
| Google refuses the alert for every phone | Uses today's way at once |
| 90% of the free allowance at Cloudflare is used | Sends both ways and asks for no confirmation |

**Sending moves to the background.** Today, a Guard phone that reports motion waits until ntfy or Telegram has answered:

```python
if not muted:
    send_alert(title, message)
```

After the change, this line only puts the alert into a queue. Two threads take care of the rest, one for sending and one for the 30 seconds, so a slow Google does not delay the backup either. Alerts that wait for a confirmation are kept in memory. If the server restarts in those seconds, the backup message can be lost, but the alert is still in the viewer.

## 4. How failures are noticed

**Your home checks every phone.** Each morning at 9:00 the server sends every phone with alerts a test that shows nothing. The app confirms it like a real alert. If a phone has confirmed neither the test nor any alert by 18:00, all admins get one warning: *Poco has not confirmed an alert since yesterday at 09:02. It may be switched off, without internet, or alerts no longer reach it.* The server cannot tell these causes apart. The warning is an ordinary alert, so it reaches the other phones or, if there are none, Telegram. When the phone confirms again, its entry in the list is correct again.

If the server was off at 9:00, it sends the test as soon as it runs. If the connection to the introducer was missing or the free allowance was almost used up, no phone is blamed, because both have their own warnings.

The test is sent with *normal* priority. Google can lower the priority of an app whose urgent messages show nothing, and the real alerts would then suffer. **The test therefore proves that the address, the encryption and the way back work. It does not prove delivery in deep sleep.** Only the test in part A and real alerts show that.

**The phone checks itself.** A small daily job looks at when the last message from home arrived. After 36 hours without one, the app connects to the introducer and acts on what it learns:

| What the app learns | What it does |
| --- | --- |
| It cannot reach the introducer | Tries again later, because the phone may only be offline |
| This phone was removed | Says so |
| Home is silent | Shows *Your home has been silent since 14:32* |
| Home is there | Gets a new address from Google, reports it and asks for a test at once |
| That test does not arrive either | Shows *Alerts no longer reach this phone*, **without needing Google** |

The app's daily search for updates runs only on Wi-Fi, so this check gets a job of its own that also runs on mobile data.

**What neither side can repair:** if you stop the app with *Force stop* in Android's settings, it receives nothing and checks nothing until you open it again. Only your home notices this, by 18:00. If Telegram and ntfy are not set and you have only one phone, that warning is visible only in the viewer. **Telegram should therefore stay set up.**

## 5. How alerts are protected

**Google and Cloudflare cannot read alerts.** The server encrypts each alert for each phone by the Web Push standard (RFC 8291). Only the phone has the key to open it. Google sees the time, the size and which phone.

**Nobody else can write alerts.** The server signs the text inside the encryption with its own key, which the app has known since the pairing. In step 5 the introducer will hold prepared messages, so encryption alone would no longer be enough.

**The phone's address reaches your home with a signature.** When alerts are turned on, the app sends its Google address and its new public key through the introducer, signed with the key from the pairing. The introducer can see the address, which the main plan accepts, but it cannot put its own key in its place. The signed time makes an old message worthless.

**The server sends only to Google.** It accepts no address outside `https://fcm.googleapis.com`. A manipulated phone therefore cannot make the server contact any other address.

**What stays open.** The private key for alerts lies in the app's private storage and not in Android's key store, because the key store can do this calculation only from Android 12 on and the app supports Android 8. It is excluded from backups and replaced with every new address. A stolen phone can show new alerts until you remove it. Whether the text is visible on the lock screen follows the phone's own setting for private notifications.

The standard asks senders to name a contact for the push service. The server names the public page of the project, and not your e-mail address.

## 6. What changes in the introducer

**A paired phone may send messages to your home, and your home may answer.** Today the introducer ignores everything a paired phone says. It gets one new message in each direction and passes the content on without looking at it. It adds the phone's number itself, so a phone cannot pretend to be another one. If home is not connected, the phone is told so.

The introducer then reports version 3. With version 2, nothing breaks: alerts go today's way, and the settings say *Run the setup again*. **This needs one new run of the setup by you.** Step 5 will need another one.

**The free allowance is sufficient.** A confirmation costs 2 requests and 3 written rows. With 200 alerts a day and three phones, this makes 1,200 requests and 1,800 rows out of 100,000 each. These numbers are calculated from the code and not measured.

**One limit must be raised.** The introducer allows 10 connections a minute from one address, and all phones on your Wi-Fi share one. Three phones would reach the limit with four alerts in a minute, and Telegram would then repeat alerts needlessly. The limit becomes 20. The limit of 40 for everybody together stays, so a stranger cannot use up more than today. The app also keeps its connection open for a few seconds, so that alerts in quick succession share it.

## 7. What changes on the home server

A new file, `server/app/alerts.py`, holds the queue, the encryption, the confirmations and the daily test. `send_alert` in `main.py` stays the only way in, so no other part of the server has to know about it. The key for Web Push has existed in `keys.py` since step 1.

**The table `paired_devices`** has had four empty columns for this since step 3: address, public key, secret and time of the last failure. Three more are added: the last confirmation, the last test and the time of the last report from the phone. Nothing else in the database changes. An older version of the server ignores them, so going back stays possible.

**Who receives alerts is decided for each alert.** An account that loses its admin rights gets no more alerts at once. A removed phone loses its address together with its entry.

**What Google answers decides what happens next:**

| Answer | Reaction |
| --- | --- |
| Accepted | Waits for the confirmation |
| The address no longer exists | Deletes it, shows *Alerts stopped* and warns the admins. The phone renews it at its next contact |
| Too many messages, or an error at Google | One more try within the 30 seconds |
| Anything else | Notes the error for this phone, without the address in the log |

An ordinary alert that cannot be delivered is dropped after one hour, and a security alert after one day.

**One request is new:** *Send a test alert*, for your own devices and at most once every ten seconds. It shows a visible alert, also in Home mode.

## 8. What changes in the Viewer app

The connection to Google, the decryption and the receiver exist in `experiments/push-test` and are moved over with their tests. The app needs **no new library**. New are the signature check, the confirmation, the daily check, and a place in the app's settings that shows the state and turns alerts on or off.

If the app is open, it uses its present connection for the confirmation. A second one would push out the first, because the introducer allows one connection for each phone.

**A new address can be dead from the start.** This happened on the emulator on 2026-12-29: Google gave an address and refused every alert to it for at least four minutes. Asking again under the same name returned the same dead address, and a new name worked at once. The cause is not known. The app therefore uses a new name for every registration, and *Turn on alerts* succeeds only after a first test alert has arrived.

**Permissions.** From Android 13 on, Android asks whether the app may show notifications. Nothing else is needed. **The exemption from battery saving belongs to step 5**, where the app starts to ask for the state of your home by itself.

A phone of an account without admin rights shows *Alerts go only to admins*. A phone without Google Play services shows that it cannot receive alerts. Nothing changes for either of them.

A known weakness of the app's connection on Android 8 and 9, where a connection attempt can hang, is repaired in this step, because a confirmation has only seconds.

## 9. Tests

**Encryption and signature.** The published example of the standard gives the same result. One file with fixed examples is checked by the tests of the server and the app, as for pairing. A changed alert, a wrong server key and an alert for another phone are refused.

**Confirmation and backup.** With a simulated clock: Telegram is used when no phone confirms and not when one does, once and not twice. The four cases in section 3 do not wait. A late confirmation does no harm. A Guard phone gets its answer at once, also when Google does not answer. Home mode stays silent.

**Daily test.** A missing confirmation gives one warning, and a missing introducer gives none. A server that was off at 9:00 catches up. A clock change in spring or autumn causes neither two tests nor a false warning.

**Rights.** Accounts without admin rights never receive an alert. A removed phone and an old signed message have no effect.

**Old and new together.** A new server with the old introducer, a new app with an old server, and an old app with the new server keep working as today. The database survives the new version, the old one and the new one again. Tests never contact Google.

**On real phones**, with you: locked on mobile data, app swiped away, after a restart, notifications switched off, *Force stop*, flight mode, and home without internet.

## 10. Order of work

| Part | What is built or tried | Your help |
| --- | --- | --- |
| A | **A short test with the test app on the Poco**, before anything is built. The app gets one addition: after each alert it opens a web connection, as the confirmation will. A command puts the phone into deep sleep, and three alerts follow | The Poco on the cable for about ten minutes |
| B | Server: queue, encryption, signature, backup, daily test | None |
| C | Introducer version 3 | None |
| D | Viewer app: turning alerts on, receiving, confirming, checking itself. Tried on an emulator with a local server and introducer | None |
| E | Viewer: state, *Send a test alert*, texts in the settings, `docs/SETUP.md` | None |
| F | Release and real phones | *Update*, one run of `node introducer/setup.js`, the app update, and the tests from section 9 |
| G | Computers: alerts in Chrome and Edge while the browser runs | Pairing the computers again |

**Part A decides whether we continue.** If the alerts or the web connection fail in deep sleep, I stop and we choose again between the ways compared on 2026-12-29. There is no separate test overnight, by the owner's decision of 2026-12-29. The trial after part F covers real nights in everyday use.

A trial of about one week was planned after part F and is postponed without a date, by the owner's decision of 2026-12-29. Whenever it takes place, Telegram shows by itself how good the new way is: **every alert that arrives there with the note was missed by all phones.** Step 5 does not wait for it. Its plan is `OFFLINE_ALARM_STEP_5_PLAN.md`.

**Part G is separate**, because a computer receives alerts only while its browser runs, and it never counts as a confirmation. The page for computers also did not save the server's key when it was paired, so it cannot check signatures. Computers that are paired today would have to be paired again.

## 11. Decisions for the owner

**One confirmation is enough for all phones.** Recommended: yes. The other way is that Telegram also reports when a single phone is off, which would happen often.

**Test at 9:00, warning at 18:00.** Recommended: yes, fixed and without a setting. A phone that is switched off all day also causes a warning.

**Alerts name the camera as you named it.** Today some say `Motion: guard-1`. Recommended: yes, as a small addition, because the alert is now the first thing you see.

**Computers later.** Recommended: decide after the trial whether part G is still wanted.

## 12. Not part of step 4

The offline alarm, the app's question every 15 minutes and the battery exemption are step 5. The guided setup is step 6, and the removal of ntfy with the change to `README.md` is step 7. Pictures in alerts, alerts for accounts without admin rights, quiet hours, remote video, Guard token encryption and a PIN or fingerprint lock also stay out.

## 13. Not proven yet

A whole night of sleep, other phones than the Poco, and sending from the home server are untested. The trial after part F shows all three. The trial also shows whether the real confirmation through the introducer works at night.

**Part A, on 2026-12-29: alerts arrive in deep sleep, and the app can then use the internet.** Three of three on each device, on Wi-Fi, in deep sleep started by a command, without an exemption from battery saving. The times on the Poco are corrected by its clock, which was 0.6 seconds behind.

| Device | Alert shown after | Web connection took |
| --- | --- | --- |
| Poco, Android 13 | 0.3 to 0.6 s | 0.1 to 0.3 s |
| Emulator, Android 17 | 0.3 to 0.4 s | 0.5 to 0.6 s |

The connection went to a public page of Cloudflare and not to the introducer. `experiments/push-test/sleep-test.mjs` repeats the test. Mobile data was not part of it.

Google does not document the direct way for apps, and it declared its registration tokens outdated in 2026 without naming a date. Whether this includes Web Push is not stated. Mastodon's Android app and the UnifiedPush library use the same way. If Google closes it, the daily test shows this within a day, and the official library is the way out. Its price would be a Google project and a private key file for each home.

Sources, checked 2026-12-29: [Google's change from tokens to installation IDs](https://firebase.google.com/docs/cloud-messaging/migrate/tokens-to-fids.md.txt), [message priority](https://firebase.google.com/docs/cloud-messaging/android-message-priority.md.txt), [Android's deep sleep](https://developer.android.com/training/monitoring-device-state/doze-standby), [Mastodon's registration](https://github.com/mastodon/mastodon-android/blob/master/mastodon/src/main/java/org/joinmastodon/android/api/PushSubscriptionManager.java), [the UnifiedPush library](https://codeberg.org/UnifiedPush/android-embedded_fcm_distributor), [Web Push encryption, RFC 8291](https://www.rfc-editor.org/rfc/rfc8291), [Web Push signatures, RFC 8292](https://www.rfc-editor.org/rfc/rfc8292).

**Parts B to E, on 2026-12-29:** `viewer-app/device-test/alerts.py` tries the real app, server and introducer code together, with the real Google in between. On the emulator (Android 17) an alert was confirmed after 0.3 seconds with the app open and after 0.9 seconds with the app closed, also in deep sleep. Without permission for notifications nothing was confirmed, and the backup went out after 31 seconds. A lost address was renewed when the app was opened, and by the daily check of the closed app.

## Summary

Phones get encrypted and signed alerts anywhere, and Telegram steps in when no phone confirms. A daily test and the phone's own check make a silent failure visible within about a day. A test of about ten minutes comes first, because it can still change the plan. Your part is that test, one update, one run of the setup and the tests on real phones.
