# The viewer inside an app

The question of part B in `docs/PAIRING_STEP_3_PLAN.md`: can an app show the unchanged viewer and answer all of its requests itself, including jumps within videos?

## Result of 2026-12-29

**Yes, on the Poco** (Android 13) and in the emulator (Android 17). Login, captions, six jumps, full screen, a download and all main pages work. A jump took less than 0.2 seconds on the Poco and up to 0.8 seconds in the emulator. The test server ran on the computer and was reached through the USB cable, not over Wi-Fi. The page cannot read the login, because the app keeps the cookie.

**Found:** without help, no video plays. Android's web view takes every answer for the whole file and skips to the requested position a second time, so no data is left. `PartOfFile.kt` lets this second skip do nothing. The data is also right on a phone that does not skip.

**Found:** Android does not show an app the body of a request. The app therefore replaces the page's `fetch` function and carries these requests itself.

## Run it

Build the app with `./build.sh assembleDebug`. Start the throwaway server with `../../server/.venv/Scripts/python server.py 720p.mp4 480p.mp4`, which needs the test videos in `../webrtc-test/data`. Then run `node run.mjs`, with the serial of the phone if more than one is connected.
