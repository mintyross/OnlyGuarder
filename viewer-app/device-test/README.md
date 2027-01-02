# Trying the Viewer app on a phone

`run.mjs` uses the app like a person would, on a phone or an emulator with USB debugging. It stands between the app and a throwaway home server, so it can also behave like a false server and like GitHub. The test builds have their own application ID, so an installed OnlyGuarder Viewer and its login are not touched.

First build two versions with the Guard's Gradle wrapper, in the folder `viewer-app`, and copy each `app-debug.apk` to a place of its own:

`../guard/gradlew -p . assembleDebug -PviewerVersionName=0.0.1 -PviewerTestReleases=http://127.0.0.1:8796`, then the same with `0.0.2`.

Then start `viewer_home.py` as its first lines describe, and run `node run.mjs <serial> <0.0.1.apk> <0.0.2.apk>`. The names `viewer`, `trust` or `update` at the end choose single parts. With `PERSON=1`, the update part waits for you to confirm the installation on the phone.

## Video from outside

`outside.py` tries recordings from outside with the real app, the real server with its line service, and the introducer's code on this computer. The throwaway home server runs on a Linux computer in a temporary folder, because the line service needs Linux. The first lines of the script say how to start it. Home stops answering, the phone leaves the Wi-Fi, and the app has to find its other way. The script also breaks the line during a video, changes the network, puts a false server in the place of home, turns the switch off and removes the phone. It takes about six minutes. With `live` at the end, it tries only the login and the **live video**: how smooth and how old the pictures are, the question after the limit, and that the encoder ends when nobody watches. This takes about three minutes. In Git Bash, set `MSYS_NO_PATHCONV=1`, or it changes the name of the folder on Linux. On a phone with a SIM card, the recordings travel through the mobile network. Only the test build is used, and its data is deleted first.

## The alerts

`alerts.py` tries the alerts with the real app, the real server and introducer code on this computer, and **the real push service of Google** in between. The phone needs the Google Play services and a free USB connection. Build `app-debug.apk`, then run `../../server/.venv/Scripts/python alerts.py <serial> <app-debug.apk>`. It takes about three minutes and deletes the data of the test build, which stays installed.

With `offline` at the end, it tries the **offline alarm** instead: it cuts the test server off from the introducer and waits for the alarm on the phone, also with the app closed, in deep sleep, without Google, and during a pause. `introducer/test/quick.js` makes the three minutes of waiting 15 seconds long. This takes about five minutes. With `asleep`, the phone stays in deep sleep without Google until the app finds the silent home by itself, which takes up to 50 minutes.

## The fingerprint

`finger.py` turns the fingerprint on in **both apps** and uses it, with the real question of Android. It needs an emulator, because a real sensor cannot be touched from a computer. It also tries a strange finger, a short and a long absence, and a finger that is added to the phone later. Build both apps, start the emulator with `-read-only`, and run `../../server/.venv/Scripts/python finger.py <serial> <viewer.apk> <guard.apk>`. It takes about five minutes and deletes the data of both test builds.
