# Plan for step 3: the Viewer app for phones, and pairing

Status: written on 2026-12-29 against commit `50f2053` and **approved by the owner the same day**. Part A is published as Guard 0.1.9. Part B is done and showed that the viewer works inside an app, see `experiments/viewer-app-test/RESULT.md`. Part C is published as Viewer 0.1.0 and works at home on the Poco. Part D is built and tested on a computer, and reaches Cloudflare with the setup in part G. Part E is built and tested on a computer. Part F is built and tested in a browser and on an emulator, not yet on a real phone. Part G is open. This version replaces the two from 2026-12-28. It details step 3 of `PAIRING_AND_OFFLINE_ALARM_PLAN.md`. Section 2 lists where it differs from that plan.

## The plan in short

**Phones use only the OnlyGuarder Viewer app.** It does everything the viewer website does. Computers keep the website and are paired through a web page. No phone needs Chrome.

The app grows in four stages, and each one is useful alone:

| After | What the app can do |
| --- | --- |
| This step | Everything the website does, at home. It updates itself and is paired with your home |
| Step 4 | Alerts anywhere, also when the phone is asleep |
| Step 5 | The alarm when your home goes silent |
| The next part, remote video | Everything, away from home |

## 1. Why an app

The Chrome test ran on 2026-12-28 on the Poco, on Wi-Fi, in deep sleep that was started by a command. `experiments/push-test/CHROME_TEST.md` has the details.

| Receiver in deep sleep | Result |
| --- | --- |
| Chrome with its normal battery setting | The first alert appeared only when the phone woke up. Two more never appeared |
| Chrome exempt from battery saving | Three of three alerts in under a second |
| Our small test app, without any special setting | One of one alert in under a second |

A web page cannot check whether the exemption is set. If it is missing, the alarm is silent at night and nobody notices.

## 2. Decided by the owner, and what differs from the main plan

Decided on 2026-12-29: phones use only the Viewer app, the app offers what the website offers, and it updates itself.

| Main plan | This plan |
| --- | --- |
| The first version supports Chrome or Edge, on Android and on computers | Phones use the app. The web page pairs computers only |
| The Android app comes in the next part | It comes now, with every function at home. Remote video stays in the next part |
| Scanning the code opens the web page | The app scans the code itself |
| The device asks for permission to show alerts during pairing | It asks in step 4, when alerts exist |

Who may pair, how a code is protected, removal, the lost phone and the rules for accounts stay as approved. The main plan is corrected at these four places.

**iPhones have no app and are not supported.** When phone browsers are closed (section 9), an iPhone can no longer open the viewer at home either.

## 3. How the app gets every function of the website

Writing all screens again in Kotlin would mean two viewers, and every change would be made twice. **The app therefore shows the existing viewer inside its own window and does the rest itself**: connection, key, scanner, alerts, downloads and updates. It is not a browser. It has no address bar and opens nothing but your viewer.

The website suits this well. It is one file, `viewer/index.html`, with a layout for phones. All requests except pictures, videos, captions and downloads go through a single function:

```js
const response = await fetch(path, options);
```

In the app, this function hands the request to the app instead. The app also answers the other requests. Today it passes them to the home server over your Wi-Fi. **In the next part it sends the same requests over the remote connection**, and the screens do not have to change.

**The screens come from your own server, with a signature.** The server signs `viewer/index.html` with its key. The app checks the signature, keeps the file and uses it until the server has a new one. This has three effects. The app always fits the version of your server. A change of the viewer needs no new app. And after the first contact, neither Cloudflare nor somebody on the Wi-Fi can give the app changed screens.

**The app checks that it talks to your server before it sends a login.** Another Wi-Fi can have a different device at the same address as your server. The app therefore first asks for a signature and compares the key. As today, the traffic at home is not encrypted.

The app itself must handle what a browser normally does: video with jumps, captions, full screen, downloads, copying text, and printing or saving the recovery codes.

**One thing must be tried first.** Jumping within a video whose data is delivered by the app is known only from the documentation. Part B is a small test on the Poco. If it fails, the app plays videos with Android's own player and keeps the other screens.

### Where the app finds your server

A paired phone receives the home address with the pairing. Without pairing, you type it once. The app can store a second address, so that access through Tailscale continues until remote video exists.

## 4. Two apps on one phone

**The Guard and the Viewer cannot overwrite each other.** Android tells apps apart by their application ID, not by their signing key:

| | Guard | Viewer |
| --- | --- | --- |
| Application ID | `dev.onlyguarder.guard` | `dev.onlyguarder.viewer` |
| Name on the phone | OnlyGuarder | OnlyGuarder Viewer |
| File in the release | `OnlyGuarder.apk` | `OnlyGuarder-Viewer.apk` |
| Tag | `v0.1.9` | `app-v0.1.0` |

An installation replaces an app only if **both** the ID and the key are the same. With a different ID, Android installs a second app with its own data. On the Poco, Gmail, Google Maps and Google Play services carry the same signing key and live side by side.

**What the key is for.** It proves that an update comes from the same publisher as the installed app. It is not a name.

**Why I recommend the Guard's key for both.** A second key would have to be created and stored in the same GitHub account, so a thief of that account would have both anyway. The shared key saves you that work. Its price is that a thief of only this key could sign false versions of both apps. **This must be decided before the first release**, because a later change of the key can force a new installation.

The Guard has no icon of its own today. The Viewer gets one, so that the two are easy to tell apart.

If the Guard is recording on a phone, scanning a code there would take the camera away from it for a moment. On such a phone, use *Pair this phone* (section 7), which needs no camera.

## 5. Updates for both apps

**The fault is in the Guard.** It asks GitHub for the latest release and takes the first app file in it:

```kotlin
.firstOrNull { it.optString("name").endsWith(".apk", ignoreCase = true) }
```

With two apps in one project, this can hide Guard updates or download the Viewer. It would not overwrite the Guard, but the Guard would stay old.

**The repair comes first, as Guard version 0.1.9.** The Guard reads the list of releases, considers only tags of the form `v0.0.0`, and takes only the file named exactly `OnlyGuarder.apk`. Before the installation it also checks the application ID and the version inside the downloaded file. The Viewer uses the same rules with its own tag and file name.

**Older Guards still have the fault.** All Guard phones should therefore have 0.1.9 before the first Viewer release. As a second protection, Viewer releases are never marked as latest, and the Guard's workflow marks its own as latest. After the first Viewer release, a check confirms that GitHub still names the Guard. The Viewer tag starts with `app-`, because the Guard's workflow starts for every tag that begins with `v` and has two dots.

**The Viewer updates itself.** It looks for a new version when it is opened and once a day, and downloads it. From Android 12 on, an app may install its own update without a question if certain conditions are met. The app uses this. Where Android or the phone maker still asks, you tap once. **The Poco refuses installations without a question**, and Google Play Protect can ask about a new file on any phone. The app then keeps the old version and offers the update when it is opened. The very first installation is always by hand.

A new app version is needed only for the app's own parts. Changes of the screens arrive with the server's Update button.

## 6. The web page for computers

Three small files, `index.html`, `page.js` and `style.css`, in `introducer/page/`. Cloudflare delivers such files free and without a limit. Strict headers allow only the page's own files and connections to its own address, and no other site may show the page in a frame.

The page supports Chrome and Edge on computers. On a phone it says only *Install the OnlyGuarder Viewer app and scan the code there*, and it does not use the code. This is a help and not a protection, because a browser can pretend to be another one.

The browser creates the key and marks it as not exportable. The page asks the browser to keep its data permanently, but a person can still delete it. It removes the secret from the address bar as soon as it has read it.

In step 4, a computer receives alerts only while its browser is running. This is one more reason why only phones count for the confirmation of an alert.

## 7. Pairing

**Nobody is asked whether the device is a phone or a computer.** The app is always a phone, and the web page is always a computer. *Pair a device* opens one window with both ways: the QR code with the words *Scan this with the OnlyGuarder Viewer app*, and the button *Pair this computer*. The new device says by itself what it is. You then see for example *Android phone, OnlyGuarder Viewer* and press *Add this device*.

**Without a computer**, you type the home address into the app, log in and press *Pair this phone*. The app then needs no QR code. In this case the app trusts the server that it finds at this address the first time, as the website does today.

### How it is protected

The QR code and the link have the same form, `https://<introducer>/#<secret><fingerprint>`. Both parts have 128 bits. Browsers do not send the part after `#`, so Cloudflare never receives it, and the app reads it directly from the code. The link fits into the viewer's present QR code, also with the longest possible address.

From the secret, both sides calculate a pairing number, which the introducer may see, and two keys, which it cannot know. All messages are encrypted with these keys (HKDF and AES-GCM). The server also signs its answer, and the device compares the server's key with the fingerprint.

**The same rules now exist three times**: in Python on the server, in JavaScript in the page and in Kotlin in the app. One file with fixed examples is used by the tests of all three, so a difference is found before a release.

**Only one device can use a code.** The introducer accepts the first one and shows the others *Code already used*. The server checks this again itself. The viewer adds one sentence: *Press Add only if your device shows "Waiting for your home".* This makes it easier to notice when somebody else was faster.

A code ends after ten minutes, when a new one is made, when the window is closed, when the outside connection is lost, and when the server restarts.

The device's key is created in Android's key store or in the browser. The app can use the key but cannot read it out. The app is excluded from backups, so a restored phone must be paired again.

## 8. What changes in the introducer

**A second address, `/device`**, used by the app and the page in the same way. The home server keeps `/server`. Devices connect either with a pairing number or with a signature made by their own key.

**Three things in the present code must change**, because they were written for one connection only:

| Today in `introducer/src/index.js` | What would go wrong with devices |
| --- | --- |
| Every connection may send `alive` | A paired device could pretend that home is alive and hide a real silence |
| A new connection closes all others | Each time the server reconnects, every device would be thrown out |
| The check for silence closes all connections | A device would lose its connection exactly when it should show that home is silent |

Connections therefore get a fixed mark, *server* or *device*, when they are accepted. Only the server's connection may send signs of life, open a pairing or change the list of devices.

**The list of devices.** The server sends the whole list, a random number and a public key for each device, after every connection and every change. A removal during a break therefore needs no extra memory: the next list no longer contains the device, and the introducer closes its connection.

**The version.** The introducer already reports a version, but the server does not read it. The new one reports 2. With an older introducer, the viewer says *Run the setup again* instead of waiting forever.

## 9. What changes on the home server and in the viewer

**A new table, `paired_devices`**, with the account, a name, phone or computer, the public key, and first and last contact. The columns for alerts are added now and stay empty until step 4. The name `pairing_codes` is already used for the Guard phones, so codes for devices are kept in memory under another name.

**New requests.** Admins make a code for an account, see who answered, and add or refuse. Everyone can list, rename and remove their own devices. Making a code and removing need the recent check. Making a code also needs a second factor on the account that gets the device, a connection from the home network and a connected introducer. *Until 2026-12-29 every account could pair its own devices, which allowed a stolen viewer login to pair a stranger's phone unnoticed.*

**The connection in `outside.py` learns to pass on messages.** Today it only waits for the answer to its sign of life and drops everything else. It gets a list of messages to send and a place that handles received ones. An error in pairing must never end the connection.

**Removal** follows the main plan: by the owner of the device, by admins under *Accounts*, with a deleted account, with the recovery command, and when the second factor is switched off or reset. A new password keeps the devices, and the viewer offers to remove them. After a removal the viewer also offers to end the logins of that device. When a device is paired again, the viewer offers to remove its old entry.

The server treats the app and the page alike. Recording, uploads and the start of the server do not depend on any of this, also without internet and without the two packages.

**For the app**, the server offers its signed viewer file and an answer that proves its identity. The viewer's request function gets the way through the app.

**Phone browsers are closed last.** When the app has proven itself on your phone, the website shows a phone browser only where to get the app. Computers keep the website, so you can always reach the viewer if the app has a fault.

In *My security*, below the remembered devices, there is *Paired devices* with *Pair a device*, the list, *Rename*, *Remove* and *I lost a device*. The app and the page show *Waiting for your home*, *Code already used*, *Paired and connected to your home*, *Your home has been silent since 14:32*, or *This device was removed*.

## 10. Strangers

Everybody can open the web page, and it says only *This device is not paired*. Everybody can also download the app, because the project is public. **The app contains no address and no secret of your home**, and it shows nothing of your home before you log in. Wrong numbers and signatures are refused without writing a row.

**There is one new weakness.** To check a device, the introducer's stored part must wake up, and this uses its daily allowance. Someone who knows the address could use it up and so stop the offline alarm until midnight UTC. Three things reduce this: requests of the wrong form are refused earlier, Cloudflare's rate limit allows only a few tries a minute, and the address has a random part. Cloudflare calls its limit approximate, so it is a brake and not a wall. Cloudflare's pages do not say whether the free plan includes it (checked 2026-12-29), so the setup in part G will show it. The introducer also works without it.

## 11. Order of work

| Part | What is built | Main tests | Your help |
| --- | --- | --- | --- |
| A | Guard 0.1.9 with the repaired updater | A list with both apps, in any order, gives only Guard files. A file with a wrong ID or version is refused | Permission for the tag, then the update on each Guard phone |
| B | A small test app with the viewer inside, not for release | On the Poco: log in, watch, jump, captions, full screen, download | The Poco on the cable |
| C | The Viewer app for use at home, with signed screens and updates | Every page of the viewer in the app. A changed file and a wrong server are refused. It updates from one version to the next | *Update* on the server, permission for the tag, one installation |
| D | Introducer: marks for connections, version 2, `/device`, the list, the rate limit | A device cannot send signs of life or change the list. A reconnecting server leaves devices connected. Old and new versions work together | None |
| E | Server: table, messages, requests, removal in all cases | The tests in section 10 of the main plan under *Pairing* and *Removal*. An old database survives the new version, the old one and the new one again | None |
| F | Pairing in the app, the web page for computers, the window in the viewer, `docs/SETUP.md` | Fixed examples give the same results in all three languages. A changed message, a wrong secret and a wrong server key are refused | None |
| G | Real devices, then closing phone browsers | Pair, remove, pull the internet cable, a second device with a used code | *Update*, one run of `node introducer/setup.js`, permission for the new app version, the test itself |

Each part is a separate change, and the work can stop after any of them. **After part C you already have the app at home**, without pairing. The setup in part G updates the present introducer and keeps its address.

This step is clearly larger than the one in the main plan. Part C is the largest piece.

## 12. Decisions for the owner

**One signing key for both apps.** Recommended: yes, for the reasons in section 4.

**Screens from your server, with a signature.** Recommended: yes. The other way is to pack the screens into the app, and then the app and the server can have versions that do not fit together.

**Closing phone browsers at the end.** This follows from your decision. The price is that iPhones are shut out, also at home.

**Changes to `introducer/src`.** Pairing is not possible without them, and they need one new run of the setup.

**Permission to show alerts.** Recommended: ask in step 4, because a permission without a use looks suspicious and is easily refused.

## 13. Not part of step 3

Alerts, the offline alarm, its test and pause, remote video, remote login, the setup button, and changes to ntfy. Guard token encryption and a PIN or fingerprint lock also stay out.

## 14. Not proven yet

**For this step:** an update of the Viewer that a person confirms on the Poco, the scanner on a real phone, and the rate limit on the free plan. One question is answered: a request for an unknown address does start the introducer's program once, but not its stored part. Only the files of the page are free.

**The scanner needed the app's first library**, `com.google.zxing:core` 3.5.3, because Android itself cannot read QR codes. It runs on the phone, needs no Google services and sends nothing.

**For step 4:** the test app received its alert in *forced* deep sleep once, and earlier after an hour of rest on mobile data. A whole night is untested, and so are other phones. The test app talks to Google Play services directly, without Google's official library, which would need a Google project of its own. Google could change this way without notice. Step 4 must decide whether to accept this and how you would notice a failure, because Telegram backs up ordinary alerts but not the offline alarm.

Sources, checked 2026-12-28 and 2026-12-29: [free delivery of pages](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/), [headers for pages](https://developers.cloudflare.com/workers/static-assets/headers/), [which requests start the program](https://developers.cloudflare.com/workers/static-assets/binding/), [rate limit](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/), [Android's deep sleep](https://developer.android.com/training/monitoring-device-state/doze-standby), [Android's key store](https://developer.android.com/privacy-and-security/keystore), [application ID](https://developer.android.com/build/configure-app-module), [app signing](https://developer.android.com/studio/publish/app-signing), [updates without a question](https://developer.android.com/reference/android/content/pm/PackageInstaller.SessionParams), [answering requests inside an app](https://developer.android.com/reference/android/webkit/WebViewClient), [GitHub's latest release](https://docs.github.com/en/rest/releases/releases).

## Summary

Phones get one app that does what the website does, first at home and in the next part everywhere. The Guard's updater is repaired before the Viewer is published, and both apps then update themselves independently. The two apps cannot overwrite each other. Pairing needs no question about the kind of device. After part C you can already use the app at home.
