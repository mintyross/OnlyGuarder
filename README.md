<div align="center">

# OnlyGuarder

**Old Android phones become the security cameras of your home. A small computer of your own keeps the footage.**

[![CI](https://github.com/mintyross/OnlyGuarder/actions/workflows/ci.yml/badge.svg)](https://github.com/mintyross/OnlyGuarder/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Status](https://img.shields.io/badge/status-before%201.0-orange.svg)

[What is it for?](#what-is-it-for) · [How does it work?](#how-does-it-work) · [Set it up](#set-it-up) · [What you should know first](#what-you-should-know-first) · [Read more](#read-more)

![The dashboard: four cameras with their pictures, the motion of the day on a timeline, and the latest events](docs/images/dashboard.png)

</div>

## What is it for?

You have an old phone in a drawer, and you would like to know what happens at your front door while you are away. The usual answer is a camera from a shop, a subscription, and your hallway in somebody else's cloud.

OnlyGuarder is the other answer. **Each old phone watches one place.** It records all day and notices movement. A computer in your home keeps the footage, and your own phone gets an alert. There is no subscription, and nobody else has a copy.

| One camera | The whole home | The old phone that films |
| :-: | :-: | :-: |
| <img src="docs/images/phone-camera.png" width="230" alt="One camera with its live picture and the timeline of the day"> | <img src="docs/images/phone-dashboard.png" width="230" alt="The dashboard on a phone"> | <img src="docs/images/guard-camera.png" width="205" alt="The Guard app while it records"> |

*All scenes are drawn. No real home is shown here.*

**It suits you** if you have a computer that can stay on, and are willing to copy a few commands into it. **It does not suit you** if you need a certified alarm system, an iPhone app, or somebody to call when it fails.

## How does it work?

```mermaid
flowchart LR
    P["Old phones<br/><b>Guard</b> app"] -->|"home Wi-Fi"| S["Your computer<br/><b>Server</b>"]
    S --> B["Browser at home"]
    S <-->|"encrypted, directly"| V["Your phone<br/><b>Viewer</b> app, anywhere"]
```

The **Guard** is the app on the old phones. The **Server** keeps the footage and decides who may see it. The **Viewer** is where you watch: in the browser at home, or in its app on an Android phone, wherever you are.

Three problems were the most interesting to solve:

**A burglar who cuts the power also cuts the alarm.** So the home seals its last message in advance and leaves it with a small helper outside. If the home says nothing for three minutes, the helper delivers it: *Your home has gone silent.* The helper itself cannot read it.

**Watching from outside usually means opening a door to the internet.** Here the phone and the home find each other through the same helper, and then talk directly. No port of the router is opened, and nobody on the way can see the picture or your password.

**An old phone is not reliable, and neither is a home network.** So a phone deletes a recording only after the server has written it to its disk. If the server is away, the footage waits on the phone.

[How it works](docs/HOW_IT_WORKS.md) explains all of it on a few pages.

## Set it up

You need a computer with [Debian](https://www.debian.org/) that stays on, one old phone with Android 7 or newer for each camera, and chargers. An old laptop is enough. To watch on your own phone, it needs Android 8 or newer.

1. **Install the server** on the computer, with four commands.
2. **Open its address** in a browser and make your account.
3. **Install the Guard** on an old phone and type the six digits that the viewer shows.
4. **Install the Viewer app** on your own phone and scan a code.
5. **Walk past the camera.** Your phone should tell you.

**[The setup guide](docs/SETUP.md) leads you through it**, with every command and what you should see. It is written for people who have never set up a server.

## What you should know first

> [!IMPORTANT]
> **This is a hobby project of one person, made with much help from AI.** It has not been checked by independent security experts, and it does not replace a certified alarm system. The present version, 0.9.0, is a trial before 1.0, so expect rough edges.

**The law decides what you may record.** Filming a street, a neighbour or a guest is restricted in many places, and the rules for sound are often stricter than those for pictures. OnlyGuarder records both. Read the rules of your country before you start, and tell the people who live with you.

**What leaves your home:** alerts go through Google, encrypted so that Google cannot read them. If no phone answers, a text without a picture can go to Telegram, but only when you have set that up. The helper outside runs in a free Cloudflare account of your own. The programs look at GitHub for updates. They count and report nothing.

**What it cannot do yet:** it does not recognise people, the live picture has no sound, and there is no app for iPhones.

## Read more

| If you want to | Read |
| --- | --- |
| set it up | [Setup guide](docs/SETUP.md) |
| understand it | [How it works](docs/HOW_IT_WORKS.md) |
| see what was measured, and what failed | [Results](docs/RESULTS.md) |
| know what comes next | [Plans](docs/PLANS.md) |
| report a bug, or help | [Contributing](CONTRIBUTING.md) |
| report a security problem in private | [Security](SECURITY.md) |
| know what changed | [Changelog](CHANGELOG.md) |

## License

[MIT](LICENSE). Copyright © 2026 mintyross.

*Built for one home. Made to be shared.*
