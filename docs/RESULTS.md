# Results

Before something was built, the open question was tried first. Here is what came out, with the numbers, the mistakes, and what was not tested. All of it was measured in December 2026.

**Contents:** [Video from outside on a real phone](#video-from-outside-on-a-real-phone) · [Video over a bad line](#video-over-a-bad-line) · [Alerts on a sleeping phone](#alerts-on-a-sleeping-phone) · [A web page inside an app](#a-web-page-inside-an-app) · [Two months of footage](#two-months-of-footage) · [Ending the server in the middle of everything](#ending-the-server-in-the-middle-of-everything) · [The router that lost packets](#the-router-that-lost-packets) · [Not tested yet](#not-tested-yet)

**The devices:** the home server is a laptop from 2013, a Dell Inspiron 3537 with an Intel i5-4200U and Debian. The phone is a Poco M4 Pro 4G with Android 13.

## Video from outside on a real phone

**Question:** can a phone on mobile data watch the home directly, without an open port and without a server in between?

**Way:** a small test app, mobile data with Wi-Fi off, a generated video, one full run of about three minutes.

| | Goal | Measured |
| --- | --- | --- |
| Time to connect | 2 s | 0.7 s |
| One minute of 720p | at most one pause | no pause, first picture after 2.0 s |
| Jump to another moment | 3 s | 0.1 to 1.0 s |
| Speed | 2.6 Mbit/s, which 720p needs | 21.6 Mbit/s |
| Live video | 12 pictures a second, 0.5 s late | 15 a second, 95% at most 0.31 s late |

**What followed:** it was built this way. The finished app then opened in 3.3 seconds from outside, and twelve starts of the closed app took 3.9 to 4.4 seconds each.

**Limits:** one phone, one mobile network, short runs. Two networks that both refuse direct connections cannot reach each other this way. OnlyGuarder then says so.

## Video over a bad line

**Question:** which library should carry the video, and what happens when packets get lost?

**Way:** three libraries on the home server itself, over an imitated mobile line with delay and loss. A recording needs 0.9 Mbit/s in 480p, 2.6 in 720p and 4.1 in 1080p.

| Line: 60 ms, 20 Mbit/s | One connection | Four side by side |
| --- | --- | --- |
| Almost no loss | 3.4 to 10.8 Mbit/s | 10.5 to 14.0 Mbit/s |
| 0.5% of the packets lost | 2.0 to 2.7 Mbit/s | 8.1 to 9.4 Mbit/s |
| 2% lost | 1.0 to 1.3 Mbit/s | 4.6 to 5.0 Mbit/s |

**The way matters more than the library.** A connection slows down at each lost packet, so all three libraries ended at the same low speed. Four connections share the damage.

**What followed:** *aiortc* with four connections. It is as fast as the engine of Chrome here, widely used, and written in Python, so that faults can be found. The price is about 25% of one processor thread at 9 Mbit/s.

**A mistake on the way:** an option of ffmpeg threw the first picture away, so every delay was counted from the picture before. The numbers in the first report were about 0.07 seconds too bad.

## Alerts on a sleeping phone

**Question:** does a web page in Chrome show an alert while the phone lies on the table and sleeps?

**Way:** the Poco on Wi-Fi, with the deep sleep started by a command.

| Case | Shown after |
| --- | --- |
| Chrome, phone awake | about 0.5 s |
| Chrome, first alert in deep sleep | 48 s, when the sleep ended |
| Chrome, two more alerts in the same sleep | **never** |
| A small app of our own, same sleep | 0.9 s |
| Chrome, after it was exempt from battery saving, three alerts | 0.6 to 0.9 s |

Google handed each alert to Chrome within about a second. Chrome then waits for Android, and Android waits until the phone wakes up.

**What followed:** phones get their alerts only in the Viewer app. A page in Chrome would have needed a hidden setting on every phone, and nobody would have noticed when it was missing.

**Limits:** one phone, one run of each case, and no sleep that began by itself.

## A web page inside an app

**Question:** can an app show the unchanged viewer and answer every request of the page itself? That would allow another way to the home without touching the page.

**Yes.** Login, videos, jumps, full screen and downloads worked. Two surprises had to be solved. Android's web view skips to the wanted moment of a video a second time, so that nothing was left and no video played. And it does not show an app the content that a page sends.

**What followed:** the Viewer app is built like this. The viewer exists once, and phones and computers show the same.

## Two months of footage

**Question:** does the server stay fast when it holds months of footage?

**Way:** 60 days of four cameras, 345,600 recordings and 80,000 events, on a Windows computer.

| | Before | After |
| --- | --- | --- |
| One day of a camera on the timeline | about 10 s | 0.1 s |
| Overview of all cameras | 175 ms | 21 ms |
| Taking a recording, with a storage limit | 1.4 s | 0.1 s |

**It was not fast at all.** For each of the 1,440 recordings of a day, the database went through the events again. Nobody had noticed, because no home had so much footage yet.

Then twelve cameras and ten viewers used the server at once for 25 seconds, on the same computer. No recording was lost. The slowest hundredth of the uploads of 3 MB took 0.7 seconds.

## Ending the server in the middle of everything

**Question:** a phone deletes a recording when the server has confirmed it. Is that promise true, even when the server dies in the same second?

**Way:** four phones send without a pause, and the server is ended suddenly, four times. Then every confirmed recording is compared with what the phone had sent.

**All were complete.** Still, reading the code showed a gap that this test cannot see: the operating system may keep a file in memory for some seconds before it writes it. A real power cut in that time would have lost a confirmed recording. The server now waits for the disk before it confirms.

The same test runs with every change.

## The router that lost packets

At first, the live picture from outside changed only about twice a minute. **The cause was the router at home:** with 5 GHz switched on, it lost much of the incoming UDP, the kind of packets that video calls use too. Ordinary downloads were fine, so nothing else showed the fault. After an update of its firmware, nine minutes were almost without loss.

**What we took from it:** look at the network before you change your code.

## Not tested yet

These would say more than anything above, and they are still open:

| | Why it matters |
| --- | --- |
| **24 hours without touching anything**, and a real power cut | The only honest test of an alarm system. [How it is done](LONG_RUN_TEST.md) |
| Many models of old phones | Two were tried. Each maker stops background apps in its own way |
| Several phones on several mobile networks | Some networks allow no direct connection |
| A slow or worn disk | Homes use old computers |
| Darkness | Phone cameras are weak at night |

**If you try one of them, please [tell us](../CONTRIBUTING.md)**, above all if it fails.
