# Which WebRTC library suits the home server? Result of 2026-12-30

**Recommendation: aiortc, with four connections side by side for recordings and a video track for live video.** It is a recommendation, and nothing is decided or built.

## What was compared

Three libraries that come ready-made for Python 3.13: *aiortc* 1.18.0, *libdatachannel-py* 2026.1.0 and *wrtc* 0.2.1 (Chrome's engine). They ran on the home server itself, an Intel i5-4200U with four threads. Chrome's engine played the phone, in a private network with the delay, speed and loss of a mobile connection. A recording needs about 0.9 Mbit/s at 480p, 2.6 at 720p and 4.1 at 1080p, sound included.

## Recordings, over data channels

Megabits per second as the median of three runs with one connection, and the mean of two runs with four.

| Network | Connections | aiortc | libdatachannel | wrtc |
| --- | --- | --- | --- | --- |
| 60 ms, 20 Mbit/s, almost no loss | 1 | 10.8 | 3.4 | 10.3 |
| | 4 | 14.0 | 10.5 | 11.8 |
| 60 ms, 20 Mbit/s, 0.5% loss | 1 | 2.4 | 2.0 | 2.7 |
| | 4 | 9.4 | 8.1 | 9.2 |
| 60 ms, 20 Mbit/s, 2% loss | 1 | 1.1 | 1.0 | 1.3 |
| | 4 | 4.6 | 4.8 | 5.0 |
| 120 ms, 8 Mbit/s, 0.5% loss | 1 | 1.1 | 0.5 | 1.5 |
| | 4 | 4.1 | 2.7 | 4.2 |

**The way matters more than the library.** A data channel must slow down at every lost packet, so all three end at the same low speed. This probably explains the 1.1 to 3.4 Mbit/s of the phone on 2026-12-28. Several connections share the damage.

## Live video, over a video track

Test pictures of 12 seconds, about 300 frames, over one connection. The numbers are freezes and their total time.

| Network | 480p | 720p | 1080p |
| --- | --- | --- | --- |
| Almost no loss, libdatachannel, two runs | none | none | one of 0.2 s in one run |
| 0.5% loss, libdatachannel, two runs | none | none | none |
| 0.5% loss, aiortc, one run | none | one, 0.3 s | none |
| 2% loss, libdatachannel, two runs | one of 0.2 s in one run | up to 2, 0.6 s | up to 3, 0.6 s |
| 2% loss, aiortc, one run | not run | one, 0.2 s | not run |
| 120 ms, 8 Mbit/s, 0.5% loss, libdatachannel, two runs | one of 0.2 s in one run | one, up to 0.4 s | up to 5, 1.8 s |
| 120 ms, 8 Mbit/s, 0.5% loss, aiortc, one run | not run | one, 0.4 s | two, 0.6 s |

The waiting time in the player was 0.03 to 0.18 s. A video track does not lower its speed by itself, so the server must choose a smaller size when the line is too slow.

## Why aiortc

It is as fast as the engine of Chrome, carries both ways, and passes pictures on without compressing them again. It is the most used of the three, and written in Python, so it can be read and fixed. The price is processor time: about 25% of one thread at 9 Mbit/s, where the others need 10%. On a fast line without delay it reached 88 Mbit/s with a full thread. It also brings 105 MB of ffmpeg libraries. *wrtc* is the way out, with nearly the same functions, but it is young and largely the work of one person.

## What the real build must respect

**Do not wait for the end of the address search.** Where IPv6 is announced but does not work, it takes many seconds. The useful addresses are there after about 0.01 s, so they should be sent as they come, or after one second at most.

**Keep little waiting in the library.** With 1 MB for each connection, a stop or a jump took 2 to 25 s on slow lines.

**Run it in a process of its own**, because one busy connection can fill a processor thread.

## Not verified

A real mobile network with the home server as the sender. A real phone. H.264, sound and real recordings in a video track: the test used VP8, because Chrome's engine brings no H.264 for Linux. Long runs, and several viewers at once. A real browser was tested only at home over Wi-Fi: every library connected in about 0.1 s and carried 44 to 61 Mbit/s over one connection.

## Repeat it

On a Linux computer with ffmpeg, without administrator rights, in a temporary folder with the files from here:

```sh
python3 -m venv v && v/bin/pip install aiortc==1.18.0 libdatachannel-py==2026.1.0 wrtc==0.2.1
sh compare.sh 4 2
v/bin/python track.py make 2600 && sh track.sh aiortc 2600 delay 30ms rate 20mbit limit 200 loss 0.5%
```

`browser.py` tests with a real browser from a Windows computer, through SSH.
