# Which WebRTC library suits the home server? Result of 2026-12-30

**Recommendation: aiortc, with four connections side by side for recordings and live video.** It is a recommendation, and nothing is built. The first version recommended a video track for live video, which is measured below but no longer needed.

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

## Live video without a video track

Tried later on the same day, because the encryption of a video track ends in the process that holds the connection. `live.py` compresses JPEG pictures (640 by 480, 15 a second) with ffmpeg as H.264 and sends them through TLS over data channels, with aiortc at home and Chrome's engine as the viewer. The delay runs from the finished JPEG to the complete picture. One run of 30 s each, three at a time.

| Line | Connections | Shown | Half within | 95% within | Stops over 0.5 s |
| --- | --- | --- | --- | --- | --- |
| 60 ms, 20 Mbit/s, 0.5% loss | 4 | 447 of 449 | 0.12 s | 0.24 s | 0 |
| the same | 1 | 449 of 449 | 0.12 s | 0.19 s | 0 |
| 60 ms, 20 Mbit/s, 2% loss | 4 | 442 of 449 | 0.12 s | 0.38 s | 0 |
| the same | 1 | 446 of 449 | 0.13 s | 0.26 s | 0 |
| 120 ms, 8 Mbit/s, 0.5% loss | 4 | 438 of 449 | 0.16 s | 0.30 s | 0 |
| the same, uneven by 20 ms | 4 | 436 of 449 | 0.17 s | 0.39 s | 1 |
| 120 ms, 8 Mbit/s, 2% loss | 4 | 329 of 449 | 0.16 s | 0.74 s | 9 |
| the same | 1 | 387 of 449 | 0.28 s | 0.56 s | 1 |
| 120 ms, 1 Mbit/s, 0.5% loss | 4 | 437 of 449 | 0.18 s | 0.45 s | 1 |
| the same | 1 | 418 of 449 | 0.19 s | 0.49 s | 0 |
| 120 ms, 0.4 Mbit/s, 0.5% loss | 4 | 202 of 449 | 0.40 s | 1.16 s | 12 |
| the same | 1 | 250 of 449 | 0.42 s | 0.93 s | 7 |

The video needed 0.48 Mbit/s, and ffmpeg about 30% of one processor thread. **Corrected later:** ffmpeg does not hold a picture back, as an earlier version said. The option `-fflags nobuffer` dropped the first picture, so each delay was counted from the picture before. The real delays are about 0.07 s shorter than in the table. A picture is left out before the compression while the viewer is behind, so nothing has to be thrown away later. This is good enough, and the video track is not needed.

Not measured: the time until the phone has unpacked and drawn a picture, and real pictures of a camera.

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
v/bin/python live.py make && sh live.sh 4 30 800 delay 30ms rate 20mbit limit 200 loss 0.5%
```

`browser.py` tests with a real browser from a Windows computer, through SSH.
