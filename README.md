<div align="center">

# 🛡️ OnlyGuarder

### Home security from old Android phones and a small server in your home

Each phone watches one place. The server keeps the footage, spots motion, and sends you alerts. You watch every camera in a web viewer, from any device on your home network.

Everything runs on hardware you own. Footage stays in your home.

[![CI](https://github.com/mintyross/OnlyGuarder/actions/workflows/ci.yml/badge.svg)](https://github.com/mintyross/OnlyGuarder/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Status](https://img.shields.io/badge/status-early%20development-orange.svg)

[**What it does**](#-what-it-does) · [**How it fits together**](#-how-it-fits-together) · [**Start here**](#-start-here) · [**Quick start**](#-quick-start) · [**Security**](#-security-and-privacy)

</div>

> [!WARNING]
> **Early development.** OnlyGuarder is not yet approved for real use. The rules on video surveillance and audio recording in Ukraine are checked when development is finished. Until then, use it for testing, and check the rules where you live before you record anyone.

---

## ✨ What it does

<table>
<tr>
<td width="50%" valign="top">

### 🎥 Motion clips
Each motion event becomes a clip, with one second of footage before and after it. Clips are listed per camera.

### 📡 Live preview
Every camera refreshes about every two seconds. Each picture is stamped with the camera's label, room, date and time.

### 🏠 Rooms
Group cameras into rooms. Each room card shows one **general view**, the camera that represents the room.

</td>
<td width="50%" valign="top">

### 🔔 Alerts
Motion sends a push through [ntfy](https://ntfy.sh) (self-hosted), with Telegram as a fallback.

### 🎚️ Sensitivity
Four levels per camera, set from the admin panel or from the phone. Each phone keeps its own level.

### 🧰 One-script install
One command sets up the server on Debian and starts it at every boot. Settings and secrets are set in the admin panel, never in files.

</td>
</tr>
</table>

**Coming next:** continuous recording, live video, AI analysis of events, urgent actions on the phone (sound, flashlight, vibration), viewer accounts with groups, a dashboard, and automatic updates.

---

## 🧭 How it fits together

```mermaid
flowchart LR
    P1["📱 Guard phone<br/>kitchen"] -->|home Wi-Fi| S
    P2["📱 Guard phone<br/>garage"] -->|home Wi-Fi| S
    P3["📱 Guard phone<br/>hallway"] -->|home Wi-Fi| S
    S["🖥️ Server (Debian)<br/>footage · motion · alerts"] --> V["🌐 Viewer<br/>any browser at home"]
    S --> A["🔧 Admin panel<br/>settings and setup"]
```

- **Guard**: the Android app on a phone. It records and watches one place.
- **Server**: a Python program that stores the footage, serves the viewer and the admin panel, and sends alerts.
- **Viewer**: the web page where you watch.
- **Admin panel**: the page where you set things up.

---

## 🚀 Start here

New to servers or to Android apps? This section is for you. Read it fully before you begin.

### 🧾 What you need

| | Item | Notes |
| :-: | --- | --- |
| 🖥️ | **A computer that stays on** | Tested on a Dell Inspiron 3537 with Debian stable. It needs Ethernet or Wi-Fi and enough disk space for the footage you want to keep. |
| 📱 | **One Android phone per camera** | Android 7.0 or newer. Tested on a Samsung Galaxy J5 (2017) with LineageOS 7.1.2. Tests on a Poco M4 Pro 4G are in progress. Keep each phone plugged in, because it records all the time. |
| 📶 | **A Wi-Fi router** | Phones and server must be on the same home network. |
| 💻 | **A device with a browser** | A computer, tablet or phone on the same network, for the viewer and the admin panel. |

**🧰 Tools:** you install nothing on your own computer beyond a web browser. On the server you need a terminal (it comes with Debian) and an internet connection during installation. You do not need Android Studio: the Guard app is downloaded as an APK from GitHub Releases.

**🧠 Skills:** you should be able to open a terminal, paste a command, press Enter, and read what it prints.

### 🗺️ The steps

The full walkthrough, with exact commands and what each screen should show, is in **[docs/SETUP.md](docs/SETUP.md)**. In short:

1. **Prepare the server.** Install Debian and connect the computer to your router.
2. **Install.** Download the repository to the server and run the install script. It prints a **setup code** at the end.
3. **Set the admin password.** Open the admin panel on your network, enter the setup code, and choose a password.
4. **Create a pairing code.** In the admin panel, enter a guard name such as `guard-1` and create a **pairing code**. It is valid for 10 minutes.
5. **Install the Guard app** on each phone from GitHub Releases. Allow the camera, microphone and notifications when asked.
6. **Pair the phone.** Enter the server address (for example `http://192.168.1.50:8000`), the guard name and the six-digit code, then tap **Pair and start**.
7. **Set up the cameras.** In the admin panel, create rooms, give each camera a label and a room, and choose a general view for each room.
8. **Test it.** Walk in front of a camera and check that a motion event appears in the viewer.
9. **Optional.** Set up alerts with ntfy or Telegram in the admin panel.

---

## ⚡ Quick start

For people who already run Linux servers:

```bash
git clone https://github.com/mintyross/OnlyGuarder.git
cd OnlyGuarder
sudo ./server/install.sh --port 8000
```

<details>
<summary><b>What the script does</b></summary>

- Installs the server into `/opt/onlyguarder`.
- Keeps the footage and the database in `/var/lib/onlyguarder`.
- Runs the server as the `onlyguarder` service, which starts at boot.
- Checks that the server answers before it finishes.

Run it again after each update to get the new version.

</details>

---

## 🖥️ Viewer and admin panel

| Page | Address | What you do there |
| --- | --- | --- |
| 👁️ **Viewer** | `http://<server>:8000/` | Watch rooms and cameras. **One click** on a camera opens its motion list. **Double click** opens its action menu. |
| 🔧 **Admin panel** | `http://<server>:8000/admin` | Log in with the admin password. Set storage limits and alerts, create pairing codes, manage rooms, cameras and phones. |

> [!NOTE]
> Viewer accounts with groups are planned. Until they exist, anyone who can log in to the admin panel can see everything.

---

## 🔐 Security and privacy

- 🏠 **Keep it on your home network.** Plain HTTP is acceptable only on a trusted home network. Do not open the server to the internet with port forwarding.
- 🧪 **Tailscale is for development only.** A different solution for remote access is planned for production.
- 🗝️ **No secrets in the repository.** Tokens and passwords are set in the admin panel and kept on the server. Device tokens are stored as hashes.
- 💾 **Footage stays on your server** in `/var/lib/onlyguarder`. Nothing is sent to a cloud service.
- 🎙️ **Audio.** Recording sound can be illegal in some places without consent. Check the law where you live before you use live audio.

> [!TIP]
> Found a security problem? Report it privately through GitHub, not in a public issue.

---

## 🗂️ Project layout

| Folder | Contents |
| --- | --- |
| `guard/` | The Android app that runs on each phone (Kotlin) |
| `server/` | The server (Python, FastAPI, SQLite), the install script and the admin panel |
| `viewer/` | The web viewer |
| `.github/` | Continuous integration |

## 🧪 Tests

The server test suite runs on every push. To run it yourself:

```bash
cd server
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest
```

The Android app has unit tests for motion detection and recording logic. They run in Android Studio.

---

## 📄 License

MIT. See [LICENSE](LICENSE). Copyright © 2026 mintyross.

<div align="center">

*Built for one home. Made to be shared.*

</div>
