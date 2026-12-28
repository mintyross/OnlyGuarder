# Plan for step 3: device page, pairing, device list and removal

Status: proposed on 2026-12-28 against commit `c9c1fd9`. **Not approved yet, and nothing is built.** It details step 3 of `PAIRING_AND_OFFLINE_ALARM_PLAN.md`, which stays the approved description of what pairing does.

## The plan in short

You press *Pair a device* at home, scan the QR code, and press *Add this device*. Afterwards the device page on the phone or computer shows whether your home is connected. Alerts follow in step 4 and the offline alarm in step 5. **A paired device cannot see footage and is not logged in.**

## 1. Before we build: the Chrome test

Our alert test on the Poco used a small app of our own. Whether Chrome also receives alerts while the phone is locked is not known. The main plan places this test before step 4. **I recommend doing it before step 3**, because the device page is built for exactly this. If Chrome fails, pairing should be built for the Android app first.

The test needs a cable, the Poco and the existing sender in `experiments/push-test`. The page comes from the computer through the cable, which Chrome treats as secure, so nothing is put at Cloudflare.

## 2. What changes in the introducer

**The device page.** Three small files, `index.html`, `page.js` and `style.css`, in `introducer/page/`. Cloudflare delivers such files free and without a limit. Strict headers allow only the page's own files and connections to its own address, and no other site may show the page in a frame.

**A second address, `/device`.** The home server keeps `/server`. Devices connect to `/device`, either with a pairing number or with a signature made by their own key.

**Three things in the present code must change**, because they were written for one connection only:

| Today in `introducer/src/index.js` | What would go wrong with devices |
| --- | --- |
| Every connection may send `alive` | A paired device could pretend that home is alive and hide a real silence |
| A new connection closes all others | Each time the server reconnects, every device would be thrown out |
| The check for silence closes all connections | The page would lose its connection exactly when it should show that home is silent |

Connections therefore get a fixed mark, *server* or *device*, when they are accepted. Only the server's connection may send signs of life, open a pairing or change the list of devices.

**The list of devices.** The server sends the whole list, a random number and a public key for each device, after every connection and every change. A removal during a break therefore needs no extra memory: the next list no longer contains the device, and the introducer closes its connection.

**The version.** The introducer already reports a version, but the server does not read it. The new one reports 2. With an older introducer, the viewer says *Run the setup again* instead of waiting forever.

## 3. How pairing is protected

The link has the form `https://<introducer>/#<secret><fingerprint>`. Both parts have 128 bits. Browsers do not send the part after `#`, so Cloudflare never receives it. I checked that the link fits into the viewer's present QR code, also with the longest possible address.

From the secret, both sides calculate a pairing number, which the introducer may see, and two keys, which it cannot know. All messages are encrypted with these keys (HKDF and AES-GCM, both part of every browser and of the package `cryptography`). The server also signs its answer, and the page compares the server's key with the fingerprint.

The device creates its own key in the browser. It is marked as not exportable, so the page's own code cannot copy it out. The page asks the browser to keep its data permanently, but a person can still delete it.

**Only one device can use a code.** The introducer accepts the first one and shows the others *Code already used*. The server checks this again itself. The viewer adds one sentence: *Press Add only if your device shows "Waiting for your home".* This makes it easier to notice when somebody else was faster.

A code ends after ten minutes, when a new one is made, when the window is closed, and when the server restarts.

## 4. Strangers

Everybody can open the page, and it says only *This device is not paired*. Wrong numbers and signatures are refused without writing a row.

**There is one new weakness.** To check a device, the introducer's stored part must wake up, and this uses its daily allowance. Someone who knows the address could use it up and so stop the offline alarm until midnight UTC. Three things reduce this: requests of the wrong form are refused earlier, Cloudflare's rate limit allows only a few tries a minute, and the address has a random part. Cloudflare calls its limit approximate, so it is a brake and not a wall. Whether the free plan includes it must be checked first.

## 5. What changes on the home server

**A new table, `paired_devices`**, with the account, a name, phone or computer, the public key, and first and last contact. The columns for alerts are added now and stay empty until step 4. The name `pairing_codes` is already used for the Guard phones, so codes for devices are kept in memory under another name.

**New requests**, all for the logged-in person: make a code, see who answered, add or refuse, list, rename and remove. Making a code and removing need the recent check. Making a code also needs the second factor, a session from home and a connected introducer.

**The connection in `outside.py` learns to pass on messages.** Today it only waits for the answer to its sign of life and drops everything else. It gets a list of messages to send and a place that handles received ones. An error in pairing must never end the connection.

**Removal** follows the main plan: by the owner of the device, by admins under *Accounts*, with a deleted account, and with the recovery command. A new password keeps the devices, and the viewer offers to remove them.

Recording, uploads and the start of the server do not depend on any of this, also without internet and without the two packages.

## 6. What you will see

In *My security*, below the remembered devices, there is *Paired devices* with *Pair a device*, the list, *Rename*, *Remove* and *I lost a device*. The device page shows one of these states: *This device is not paired*, *Waiting for your home*, *Code already used*, *Paired and connected to your home*, *Your home has been silent since 14:32*, or *This device was removed*.

The first version supports Chrome and Edge, on Android and on computers. Other browsers get a clear sentence instead of an error.

## 7. Order of work

| Part | What is built | Main tests |
| --- | --- | --- |
| A | Marks for connections, version 2, `/device`, the list, the rate limit | A device cannot send signs of life or change the list. A reconnecting server leaves devices connected. An old server works with the new introducer, and the other way round |
| B | Table, messages in `outside.py`, requests, removal in all cases | The list of tests in section 10 of the main plan under *Pairing* and *Removal*. An old database survives the new version, the old one and the new one again |
| C | The device page | Fixed examples give the same results in the browser code and in Python. A changed message, a wrong secret and a wrong server key are refused |
| D | The parts in the viewer, `docs/SETUP.md` | In a browser, also at phone width, with the introducer in Cloudflare's local engine |
| E | Real devices | The Poco and a computer: pair, remove, pull the internet cable, second phone with a used code |

Parts A to D can be tested without Cloudflare and without your help. **For part E, you press Update and then run `node introducer/setup.js` once on your computer.** This updates the present introducer and keeps its address.

## 8. Not part of step 3

Alerts by Web Push, the offline alarm, its test and pause, remote video, remote login, the setup button, and changes to ntfy. Guard token encryption and a PIN or fingerprint lock also stay out.

## 9. Decisions for the owner

**The Chrome test first.** Recommended: yes. It is small, and its result can change step 3.

**Changes to `introducer/src`.** Step 3 is not possible without them, and they need one new run of the setup.

**When the page asks for notifications.** The main plan asks during pairing. Recommended: ask in step 4, when alerts exist, because a permission without a use looks suspicious and is easily refused. The price is that you open the page once more on each device.

## 10. Not proven yet

Alerts through Chrome on the locked Poco. The rate limit on the free plan. Whether requests for unknown addresses can be answered without starting the program. How long Chrome on Android keeps the key when the page is rarely opened.

Sources, checked 2026-12-28: [free delivery of pages](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/), [headers for pages](https://developers.cloudflare.com/workers/static-assets/headers/), [which requests start the program](https://developers.cloudflare.com/workers/static-assets/binding/), [rate limit](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/).

## Summary

Step 3 builds pairing, the device page, the list and removal. The introducer needs three corrections so that a device can never speak for your home. Most of it can be tested without your help, and at the end you run the setup once more. The Chrome test should come first, because it shows whether the device page is the right base.
