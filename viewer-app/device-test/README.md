# Trying the Viewer app on a phone

`run.mjs` uses the app like a person would, on a phone or an emulator with USB debugging. It stands between the app and a throwaway home server, so it can also behave like a false server and like GitHub. The test builds have their own application ID, so an installed OnlyGuarder Viewer and its login are not touched.

First build two versions with the Guard's Gradle wrapper, in the folder `viewer-app`, and copy each `app-debug.apk` to a place of its own:

`../guard/gradlew -p . assembleDebug -PviewerVersionName=0.0.1 -PviewerTestReleases=http://127.0.0.1:8796`, then the same with `0.0.2`.

Then start `experiments/viewer-app-test/server.py` as its first lines describe, and run `node run.mjs <serial> <0.0.1.apk> <0.0.2.apk>`. The names `viewer`, `trust` or `update` at the end choose single parts. With `PERSON=1`, the update part waits for you to confirm the installation on the phone.
