# Plan for step 5: the alarm when home goes silent

Status: written on 2026-12-29 against commit `a1b3d19`, approved by the owner and built the same day. **Parts A to E are done. Part F, the ten minutes with the owner's phone, is open.** It details step 5 of `PAIRING_AND_OFFLINE_ALARM_PLAN.md`, section 5. Section 2 lists where it differs from that plan.

## The plan in short

**If your home says nothing for three minutes, the introducer sends an alarm to every admin's phone.** Your home prepares this alarm in advance and seals it, so the introducer can deliver it but cannot read or change it.

**The app also asks by itself, about every 15 minutes,** whether home is still there. This works without Google.

When home returns, you are told how long it was silent and what the likely cause was.

## 1. What you will see

| Where | What is new |
| --- | --- |
| The phone, three to four minutes after home goes silent | *Your home has gone silent. The power, the internet or the server is off.* |
| The phone, when home returns | *Your home is back. It was silent from 14:32 to 15:10. The server kept running, so the internet was probably down.* |
| The Viewer app, App settings | A button that allows the app to check in the background, followed by Android's own question |
| Settings, Outside connection | Whether the alarm is watching and for how many phones, the waiting time, *Test the offline alarm*, *Pause*, and the last silences |

The alarm is sent in Home mode too. It cannot name the cause, because no power, no internet and a stopped server look the same from outside.

## 2. What differs from the main plan

| Main plan | This plan |
| --- | --- |
| The test of the alarm happens when you press the button | The daily silent test also goes through the introducer, so a broken alarm is noticed within a day |
| The server's *back* message replaces an alarm that has not arrived yet | The app also asks the introducer after every alarm. If home is already back, it corrects the notification itself |
| Nothing about the server's pauses between tries | They get shorter, because today they could cause false alarms (section 4) |
| The one-hour power-cut test comes before the release | Proposed: a test of about ten minutes with your own phone (section 9) |

## 3. The way of the alarm

```mermaid
sequenceDiagram
  participant S as Home server
  participant I as Introducer
  participant G as Google
  participant P as Viewer app
  S->>I: Sealed alarm for each phone, renewed every 6 hours
  S->>I: Sign of life every minute
  Note over S,I: Three minutes of silence
  I->>G: The sealed alarm
  G->>P: Delivers it
  P->>I: Shown, and is home back?
  Note over I,P: Nobody confirms: again after 10 minutes and after 1 hour
  S->>I: Home returns
  I->>S: You were silent since 14:32
  S->>P: Your home is back
```

**The confirmation goes to the introducer**, because home cannot hear it. One confirmation is enough, as for other alerts.

**An alarm can be used for 23 hours.** The standard allows no more than 24. With a renewal every six hours, at least 17 hours are left when home goes silent.

**A phone that was switched off** gets the alarm when it is switched on again, for up to a day. The app then asks the introducer and shows the present state.

## 4. False alarms

**Found while planning: the server can be too slow to come back.** After some failures it waits longer and longer, up to five minutes:

```python
PAUSES_S = (5, 10, 20, 40, 80, 160, 300)
```

Without internet at home it already tries every 30 seconds. After a short problem at Cloudflare it does not, so home could be fine and still silent for more than three minutes. **In the first five minutes of a break, the server will therefore wait 20 seconds at most.** After that, the long pauses stay, because they save the daily allowance.

An update of the server restarts it in well under three minutes and causes no alarm. A restart of the whole computer can take longer. For such work there is *Pause*, and the waiting time can be raised to 5, 10 or 30 minutes.

If Cloudflare itself has a longer problem, you may get an alarm although home is fine. The *back* message then says that the server kept running.

## 5. Pause and test

**Pause** lasts 1, 4, 12 or 24 hours and ends by itself. If home is silent at that moment, the alarm goes out then. A pause needs an admin and the recent check. **All admins get an alert that names who paused and until when**, so nobody can switch the alarm off unnoticed.

A clean shutdown of the server does not silence the alarm. Otherwise an intruder could switch it off properly and stay unnoticed.

**Test the offline alarm** makes the introducer send a visible sealed test to all admin phones. The settings show for each phone whether it arrived.

**The daily test at 9:00 gets a second part** that takes the same way and shows nothing. If a phone does not confirm it by 18:00, the warning says that the offline alarm does not reach this phone.

## 6. What changes in the introducer

It becomes version 4. **This needs one new run of the setup by you.** With version 3, everything works as today and the settings say that the offline alarm needs the setup.

It stores three new things: the sealed alarm and test for each phone, the waiting time with a pause, and the present silence with its tries and its confirmation. They go into new tables, because the existing ones cannot get new columns by the way they are created today.

**It sends only to Google.** The address is checked with the same strict pattern as on the server, so a manipulated home server cannot use the introducer to contact others.

**A removed phone loses its alarm at once.** The same happens when an account loses its admin rights. If home has no connection at that moment, it happens at the next one.

**If Google says that an address no longer exists**, the introducer deletes the alarm. Home notices it by itself when it sends the *back* message there.

**Added while building:** only a phone that has an alarm of its own can confirm one. *Disconnect* in the settings tells the introducer first, because it would otherwise take the goodbye for a silence. It also ends the offline alarm, so all admins get an alert about it.

**The free allowance is sufficient.** The app's questions cost about 96 connections and 200 written rows a day for each phone, out of 100,000 each. The alarms and tests add a few dozen. These numbers are calculated from the code and not measured. Cloudflare allows 50 outgoing requests at a time on the free plan, so at most 40 phones are watched.

## 7. What changes on the home server

`alerts.py` prepares the sealed messages. The encryption and signature exist already; only the time limit for Google is longer. They are renewed every six hours, after every new connection, and when a phone, an account or an address changes.

The new table `home_outages` holds the start, the end, the likely cause and whether an alarm was sent. An older version of the server ignores it.

**The likely cause** comes from three things the server can see:

| What the server finds when it returns | What the message says |
| --- | --- |
| It ran the whole time | The internet was probably down |
| It ran the whole time, but without mains power | The power was off, and the server ran on its battery |
| Only OnlyGuarder was restarted | The program was stopped |
| The computer was started again | The server was off. The power may have failed |

The *back* message is an ordinary alert with confirmation and Telegram as backup. It is sent only when the silence was long enough for an alarm and the alarm was not paused.

The existing warning after ten minutes without a connection adds that phones may say that home is silent, and that they cannot notice a real failure until the connection is back.

## 8. What changes in the Viewer app

**The app shows the time of the silence**, which the introducer knows, and not the time at which home prepared the alarm. An app without this step would show a wrong time. Home therefore prepares alarms only for apps that say they understand them. **After the update, each phone must open the app once.**

**The question every 15 minutes** uses the job that Android offers for this, and in deep sleep an alarm that wakes the app, because part A showed that such jobs do not run there. In deep sleep the pauses are longer than 15 minutes. If home is silent and the alarm has not arrived through Google, the app shows it and confirms it. Both ways use the same notification, so you see one and not two.

**The exemption from battery saving** makes this reliable. Android asks you once. Google's shop restricts this question, but the app is not distributed there. Without the exemption, the app still asks, but in deep sleep much less often. The app settings then say so. Xiaomi phones may also need *Autostart*.

**Force stop** in Android's settings ends both ways until you open the app again. Your home notices this by 18:00, as today.

## 9. Tests

**With a simulated clock:** no alarm after two minutes and one after three. Repeats only without a confirmation. None during a pause, and one at its end if home is still silent. One *back* message. A restart of the introducer loses nothing, and an expired alarm is not sent. An error at Google does not stop the checks.

**Rights:** a removed phone and a former admin get nothing. A phone cannot confirm for another one. The introducer refuses every address outside Google.

**Old and new together:** a new server with introducer version 3, app 0.3.0 with the new server, and the database with the new version, the old one and the new one again.

**On an emulator:** the real app, server and introducer code with the real Google in between, as in `viewer-app/device-test/alerts.py`. The server is ended, and the alarm must arrive with the app open, closed and in deep sleep. No phone is needed for this.

**With you, about ten minutes, on the phone you use every day:** switch it to mobile data, then switch off the router and the server's power together. Wait for the alarm, switch both on again and wait for the *back* message. This also shows whether the laptop runs on its battery. **I propose that this replaces the one-hour power-cut test as the condition for the release.** The long test, which checks the footage, stays on the list of postponed trials.

## 10. Order of work

| Part | What is built or tried | Your help |
| --- | --- | --- |
| A | A short check on the emulator: does the question every 15 minutes run in deep sleep with the exemption? | None |
| B | Introducer version 4 | None |
| C | Server: sealed alarms, shorter pauses, silences, *back* message, pause and test | None |
| D | Viewer app: alarm, question, exemption | None |
| E | Viewer: settings and `docs/SETUP.md` | None |
| F | Release | *Update*, one run of `node introducer/setup.js`, the app update, and the ten minutes from section 9 |

**Result of part A, 2026-12-29, on an emulator with Android 17 in forced deep sleep for 32 minutes:** the job of an app with the exemption did not run at all. An alarm set for ten minutes went off after 17 minutes. The app with the exemption then had internet, and the one without it had none. The app therefore uses both: the job, which survives a restart of the phone, and the alarm. The finished app found a silent home this way after 26 minutes in deep sleep, with Google cut off.

There is no trial of a week, by the owner's decision of 2026-12-29.

## 11. Decisions of the owner

The owner approved all four recommendations on 2026-12-29.

**The ten-minute test replaces the one-hour power cut before the release.** Recommended: yes.

**A pause sends an alert to all admins.** Recommended: yes. The main plan only records it in the notifications.

**The daily test also covers the offline alarm.** Recommended: yes. Otherwise a broken alarm shows only when you need it.

**Three minutes stay the standard waiting time.** Recommended: yes, as approved on 2026-12-28.

## 12. What the alarm does not cover

**If the introducer is down together with your home, there is no alarm.** The same is true when the free allowance at Cloudflare is used up, until midnight UTC. The app cannot help here, because it asks the same introducer.

Whoever controls your Cloudflare account can send a false alarm or hold back a real one. They cannot read alerts or write their own.

Telegram does not back up this alarm, as decided on 2026-12-28.

## 13. Not proven yet

Part A answers for the emulator only how the app's own question behaves in deep sleep. Xiaomi phones can behave differently. How fast the introducer notices a pulled cable is calculated from the code and not measured. Cloudflare's pages do not say what happens to its timed checks when the daily allowance is used up, so this plan assumes that they stop.

Sources, checked 2026-12-29: [Android's deep sleep](https://developer.android.com/training/monitoring-device-state/doze-standby), [Android's power limits](https://developer.android.com/topic/performance/power/power-details), [Workers limits](https://developers.cloudflare.com/workers/platform/limits/), [Durable Objects limits](https://developers.cloudflare.com/durable-objects/platform/limits/), [Durable Objects pricing](https://developers.cloudflare.com/durable-objects/platform/pricing/), [timed checks](https://developers.cloudflare.com/durable-objects/api/alarms/).

## Summary

Your home seals an alarm in advance, and the introducer sends it after three minutes of silence. The app asks by itself as a second way. A daily test covers the whole path, and a pause cannot stay unnoticed. Your part is one update, one run of the setup and about ten minutes with your own phone.
