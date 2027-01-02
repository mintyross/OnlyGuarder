# How it works

This page explains the design of OnlyGuarder and the reasons behind it. You do not need it to use the system.

**Contents:** [The parts](#the-parts) · [From movement to alert](#from-movement-to-alert) · [Footage that does not get lost](#footage-that-does-not-get-lost) · [When home goes silent](#when-home-goes-silent) · [Watching from outside](#watching-from-outside) · [Who gets in](#who-gets-in) · [Updates](#updates) · [What remains a risk](#what-remains-a-risk)

## The parts

| Part | Where it runs | What it does |
| --- | --- | --- |
| **Guard** | An old Android phone for each camera | Records, notices movement, and sends both to the server |
| **Server** | A Debian computer in your home | Keeps the footage and the accounts, shows the viewer, and writes the alerts |
| **Viewer** | A browser at home, or the Viewer app on an Android phone | Shows everything, and is the only place for settings |
| **Introducer** | Your own free Cloudflare account | Helps phones and home to find each other, and notices when home goes silent |
| **Line service** | The same computer as the server, as a user of its own | Holds the connections with phones outside, and cannot read them |

The Guard and the server are enough for a system that works only at home. The introducer is optional. It is needed for everything outside: alerts in the Viewer app, the alarm when home goes silent, and watching from anywhere. Without it, alerts can still go to Telegram.

## From movement to alert

The Guard compares each camera picture with the one before, in 80 by 60 squares. When enough squares change, an event begins. How many are enough is a setting of each camera, with four levels. While the phone itself is being moved, nothing is counted.

```mermaid
sequenceDiagram
  participant C as Camera phone
  participant S as Server
  participant G as Google
  participant P as Your phone
  participant T as Telegram, if set up
  C->>S: Movement, with a picture
  S->>G: Alert, encrypted and signed
  G->>P: Delivers it, also to a sleeping phone
  P-->>S: I have shown it (through the introducer)
  Note over S: Nobody after 30 seconds?
  S->>T: The same alert as text
```

**Google delivers the alert but cannot read it.** The phone decrypts it and checks that it really comes from your server.

**An alert that nobody has seen is not enough.** The app confirms only what it has shown. If no phone confirms within 30 seconds, the alert goes out through Telegram as well.

**A broken alert should not be found out by a burglar.** Each morning the server sends every phone a silent test. If a phone does not answer, you are told.

## Footage that does not get lost

Footage is made of files of about a minute. The viewer joins them into one day.

A phone keeps each file until the server confirms it. The server confirms only after the file and its entry are written to the disk, so even a power cut at that moment loses nothing that was promised. Without a server, the files wait on the phone. Afterwards the newest goes first, so that the present is visible again quickly, and then the rest.

**When something is full, it says so.** The server stops taking footage before its disk is completely full and tells you. A phone without room stops recording, says why, and goes on by itself when there is room again.

**Only two things delete footage:** you, and the storage limit that you set. The limit removes the oldest first and never what you chose to keep.

## When home goes silent

No power, no internet and a stolen server look the same from outside: silence. So the server gives a sign of life to the introducer every minute. After three minutes without one, your phone gets an alarm.

```mermaid
flowchart LR
  S["Server"] -->|"sign of life, every minute"| I["Introducer"]
  S -->|"sealed alarm, in advance"| I
  I -->|"after 3 minutes of silence"| P["Your phone"]
  P -.->|"asks by itself, about every 15 minutes"| I
```

**The introducer cannot write an alarm of its own.** The server prepares and seals one for each phone in advance and renews it every few hours. The introducer only decides when to deliver it. When home is back, the server tells you how long it was silent and what probably happened.

An admin can pause the alarm, for example while the router is replaced. All admins are told who did it and until when, so nobody can do it unnoticed.

## Watching from outside

Usually you would open a port of your router, or send your video through the servers of a company. OnlyGuarder does neither.

```mermaid
sequenceDiagram
  participant P as Your phone
  participant I as Introducer
  participant S as Server
  participant L as Line service
  P->>I: Signed request with my address
  I->>S: Passed on
  S->>S: Is this phone paired, and is it allowed now?
  S-->>P: Signed answer with the address of home
  P->>L: Direct encrypted connection (WebRTC)
  P->>S: HTTPS through this connection, then password and code
```

**The phone and the home know each other.** They exchanged keys when the phone was paired at home, by a code on the screen. Each checks the signature of the other, so the introducer cannot put itself in the middle.

**The program that talks to the internet cannot read what it carries.** The line service is separate from the server and has no access to the footage, the accounts or the keys. Inside its connection there is a second encryption between the app and the server. If somebody took over the line service, they could cut connections and see when somebody watches, but not what.

**Four connections side by side carry the data.** One connection slows down at every lost packet, which is common on mobile networks. With four, the damage is shared. [The measurements](RESULTS.md#video-over-a-bad-line) show the difference.

**Live video adapts to the line.** The server turns the pictures of the camera into a video of less than 1 Mbit/s. When a phone falls behind, pictures are left out before they are compressed, so you see fewer pictures and not old ones.

**From outside, you can watch but not destroy.** Deleting footage, removing cameras, pairing, accounts and updates work only at home. A thief with your unlocked phone could look, but not erase what the cameras saw. Every request that works from outside is on a list, and a new one is closed until somebody opens it on purpose.

## Who gets in

| At home | From outside |
| --- | --- |
| Password | A phone that was paired at home |
| For admins, a code from an authenticator app on each new device and then every 30 days | Password, and the code |

**Guessing gets slow without locking you out.** After five wrong tries, each further one must wait longer, up to 15 minutes. Devices that have logged in before have a count of their own, so a stranger who guesses cannot keep the family out.

**Sensitive changes ask again.** A new password, a removed device or a switched-off protection needs the password and the code, unless they were typed in the last ten minutes. The other admins are told.

**A fingerprint can replace the typing.** In the Viewer app, your finger unlocks a key inside the phone, and the phone signs a random question of the server with it. The fingerprint itself never leaves the phone, and the server only knows the public half of the key. It is switched on at home, after the password and the code, and the other admins are told. Three limits keep it safe. Sensitive changes still ask for the password and the code. The key ends when the device is removed, when the password is changed on another device, or when somebody adds a finger to the phone. From outside, only a paired phone can use it. **The risk that stays:** every finger that the phone knew before can log in.

**The Guard can be unlocked with a finger too.** This opens only the screen of that one phone. The password stays, and an added finger ends it there as well.

**People see only their rooms.** An account that is not an admin sees the cameras of its groups and nothing else.

**A lost phone** is removed under *Security*, and loses its access at once. Ten recovery codes, printed on paper, replace the authenticator. If they are gone too, one command at the server itself lets an admin choose a new password.

At home the viewer uses plain HTTP, because browsers accept no certificate for a home address without a warning. Whoever controls your home network could therefore read along there. That is why the server belongs only in a network that you trust.

## Updates

**The server** updates when you press a button. It loads the package of the newest released version, checks its checksum, runs the tests that came with it on your own computer, and only then installs it. If the new version does not start, the old one comes back by itself.

**The apps** look for a new release at GitHub and offer it. Android accepts it only when it is signed with the same key as the installed one.

## What remains a risk

| Risk | What it means |
| --- | --- |
| Your home network | At home, passwords and pictures travel without encryption |
| Your Cloudflare account | Whoever controls it could switch the offline alarm off or send a false one. They cannot see footage. Use a strong password and a second factor |
| The GitHub account of this project | Updates are trusted because they come from there |
| The server itself | Somebody who carries it away has the footage. Encrypt its disk if that matters to you |
| Home and introducer silent at once | Then no alarm comes |
| One author, no independent check | There can be faults that nobody has found yet. Please [report them in private](../SECURITY.md) |

## Where things are

| Folder | What is in it |
| --- | --- |
| `guard/` | The Guard (Kotlin, Jetpack Compose) |
| `server/` | The server (Python, FastAPI, SQLite), its installer and updater, and the line service |
| `viewer/` | The viewer, one page without a framework |
| `viewer-app/` | The Viewer app (Kotlin) |
| `introducer/` | The introducer (JavaScript, a Cloudflare Worker) |

`CLAUDE.md` in the main folder describes every part in detail. It is written for AI agents and is useful for people too.
