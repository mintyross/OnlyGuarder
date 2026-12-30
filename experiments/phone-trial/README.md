# Trial with a phone: video from anywhere through an invisible web view

Step 1 of `docs/REMOTE_VIDEO_PLAN.md`. The app has no icon, and `run.py` starts it over the USB cable. An invisible web view holds four connections to the home server, Android's own TLS runs through them, and a visible page plays a generated recording and generated live video. Nothing of the real server or the real apps is used.

## Run it

Build the app with `sh build.sh assembleDebug`, then follow the first lines of `run.py`. The phone needs Wi-Fi off and mobile data on. One full run takes about three minutes and 60 MB.

## Result on a phone, 2026-12-30

Poco (Android 13, web view 159) on mobile data with Wi-Fi off, one full run. Both sides were reached at their public addresses, without a relay. **All goals of the plan are met.**

| Question | Goal | Result |
| --- | --- | --- |
| Time to connect, after the offer and the answer | 2 s | 0.7 s |
| 720p for one minute | at most one pause | no pause, first picture after 2.0 s |
| Jumps | 3 s | 0.1 to 1.0 s |
| Speed through HTTPS, 8 MB | enough for 720p, which needs 2.6 Mbit/s | 21.6 Mbit/s |
| Live video | 12 pictures a second, 0.5 s late | 15 a second, half within 0.25 s, 95% within 0.31 s, no stop |

The round trip took about 0.12 s, and the clocks of both sides could be compared to about 0.13 s, so the delay of the live video is only that exact. The run used 55 MB. Handing data from the invisible web view to the app reached 91 Mbit/s.

The web view did not name the kind of network, so `run.py` first reported that goal as not met. Android listed only a mobile network at that time. `run.py` now asks Android.

Not tried: other mobile networks, a Wi-Fi elsewhere, a weak signal, a change of the network during a video, long runs, and the offer through the introducer instead of the cable.

## Result on an emulator, 2026-12-30

Android emulator (API 37, web view 159) on the computer, with the home server in the same home network. **This says that the way works, and nothing about a phone or a mobile network.**

| Question | Full run |
| --- | --- |
| Time to connect, after the offer and the answer | 0.17 s |
| Address search, phone and home | 1.2 s and 1.0 s, both ended by the limit of about one second |
| Speed through HTTPS, 8 MB | 10.6 Mbit/s |
| 720p for one minute | no pause |
| First picture | 1.8 s |
| Jumps | 0.2 to 1.1 s |
| Live video | 15 pictures a second, half within 0.13 s, 95% within 0.17 s, one stop of about 1 s |
| Handing data from the invisible web view to the app | 77 Mbit/s |

In two short runs of 10 s the live video had one stop of about a second too, probably at the start, so 95% took 0.8 to 1.1 s there. In the full run one of the five jumps was not measured, because the test counted a picture from before the jump. This is repaired, and the jumps of the next short run took 0.2 and 1.2 s.

With a false server key, the app refused every request.

## Learned for the real build

The address search of aioice also asks through network cards without internet and then waits five seconds. The trial limits this to one second. An invisible web view that was never added to the window does not count as hidden, so it is not slowed down. The server must stop writing when the phone has jumped away, because asyncio does not do this by itself.
