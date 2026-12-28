# Alerts through Chrome on the locked phone

The question: does Chrome show an alert while the phone is locked, on mobile data and without the cable? The answer decides whether the device page of `docs/PAIRING_STEP_3_PLAN.md` is the right base.

## Result of 2026-12-28

**With its normal battery setting, Chrome does not show alerts while the phone is in deep sleep. Exempt from battery saving, it does.** Measured on the Poco (Android 13, Chrome 159) on Wi-Fi with the short test below. The phone's clock was about 0.5 s behind the computer's, and the times are corrected for this.

| Case | Shown after |
| --- | --- |
| Chrome, phone awake | about 0.5 s |
| Chrome, first alert in deep sleep | 48 s, when the sleep was ended |
| Chrome, two more alerts in the same sleep | never shown |
| The small test app, same sleep | 0.9 s |
| Chrome exempt from battery saving, three alerts in deep sleep | 0.9, 0.6 and 0.7 s |

Google handed every alert to Chrome within about a second. Chrome then puts it into an Android job (number 1 in `dumpsys jobscheduler com.android.chrome`), and Android runs such jobs only when the phone is not in deep sleep. The job ran in the same second in which the sleep ended. An earlier run with the screen on gave the same picture: 52 s for the first alert, and the other two were lost.

The exemption was set with `dumpsys deviceidle whitelist +com.android.chrome` and removed with `-com.android.chrome`. Android then no longer counts Chrome as rarely used.

Not tested: the same exemption chosen by hand in the phone's settings, whether it survives an update or a restart, mobile data, and sleep that begins by itself.

## Short test

It takes about two minutes and keeps the cable connected. A charging phone does not sleep by itself, so the sleep is forced. Prepare the page as described below, then use `adb shell`:

```
dumpsys battery unplug                            Android behaves as if the cable were unplugged
dumpsys power | grep mWakefulness=                wait until this is no longer Awake
dumpsys deviceidle force-idle                     deep sleep at once
am set-standby-bucket com.android.chrome rare     Chrome counts as rarely used
```

The Poco refuses `input keyevent`, so the screen must switch itself off, which it does once Android believes that the cable is unplugged. Do not use `am force-stop`: it blocks all alerts until Chrome is opened again. Check for roaming before switching from Wi-Fi to mobile data.

Always finish with `dumpsys deviceidle unforce`, `dumpsys battery reset` and `am set-standby-bucket com.android.chrome active`, also when something failed.

## Long test

It takes over an hour without the cable and covers sleep that begins by itself.

### Prepare

Start `node chrome-test.mjs` in this folder and leave it running. Connect the phone with USB debugging allowed. The page opens in Chrome by itself. Press *Allow alerts* and accept Chrome's question. The page then says *Ready*.

Leave Chrome's battery setting as it is and note it. Close Chrome from the list of recent apps, turn Wi-Fi off, unplug the cable and lock the phone.

### Send

`node send.mjs send 60` sends one alert after 60 seconds. Send one after about one minute, one after five more minutes and one after an hour. Do not touch the phone in between. For each alert, note whether it appeared on the lock screen, and whether there was a sound. The alert itself says how long it took.

An alert that Google cannot deliver within ten minutes is dropped.

## Read the results

Unlock the phone and connect the cable. The page opens again and sends its list to the computer, which writes it to `data/chrome-results.json`. The times there are corrected by the difference between the two clocks.

## Judge

Passed: all three alerts appeared on the locked phone, each within about ten seconds. The small test app needed 1 to 2 seconds in the same three cases.

If an alert is late or missing, repeat the test once with Chrome's battery setting on *No restrictions*. If only that works, each phone needs this setting. If that fails too, pairing should be built for the Android app first.

## Clean up

Press *End the test on this device*, then stop the program with Ctrl+C. The address of the separate test app is kept in `data/subscription-app.json`.
