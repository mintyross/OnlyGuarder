<div align="center">

# 🛡️ OnlyGuarder

### Home security from old Android phones and a small server in your home

Each phone watches one place. The server keeps the footage and sends you alerts when something moves. You watch every camera on your home network: in the browser of a computer, or in the OnlyGuarder Viewer app on an Android phone.

It runs on hardware you own, and the footage stays in your home.

[![CI](https://github.com/mintyross/OnlyGuarder/actions/workflows/ci.yml/badge.svg)](https://github.com/mintyross/OnlyGuarder/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Status](https://img.shields.io/badge/status-early%20development-orange.svg)

[**Screenshots**](#-screenshots) · [**What it does**](#-what-it-does) · [**How it fits together**](#-how-it-fits-together) · [**Start here**](#-start-here) · [**Security**](#-security-and-privacy)

</div>

> [!WARNING]
> **Early development.** OnlyGuarder is not yet approved for real use. The rules on video surveillance and audio recording in Ukraine are checked when development is finished. Until then, use it for testing, and check the rules where you live before you record anyone.

---

## 📸 Screenshots

The viewer pictures use drawn demo scenes and made-up data. The Guard pictures come from a test phone.

![Dashboard with camera status, incidents, storage, a 24-hour motion strip and notifications](docs/images/dashboard.png)

| Cameras by room | One camera and its day timeline |
| :-: | :-: |
| ![Cameras page grouped by room](docs/images/cameras.png) | ![Camera page with live preview, controls and timeline](docs/images/camera-timeline.png) |
| **Motion events** | **Settings** |
| ![Events list with filters](docs/images/events.png) | ![Storage and alert settings](docs/images/settings.png) |

### Guard app

| Live view | Controls | Pairing | Device |
| :-: | :-: | :-: | :-: |
| <img src="docs/images/guard-live.jpg" width="200" alt="Live view with the camera preview"> | <img src="docs/images/guard-controls.jpg" width="200" alt="Motion score, sensitivity and recording size"> | <img src="docs/images/guard-pairing.jpg" width="200" alt="Pairing screen"> | <img src="docs/images/guard-device.jpg" width="200" alt="Device status and updates"> |

---

## ✨ What it does

<table>
<tr>
<td width="50%" valign="top">

### 🎥 Recording and timeline
Phones record continuously, with sound, in one-minute files. The viewer joins them into one day timeline with motion highlighted. Pick a time range to download it as one video.

### 🚨 Incidents
Nearby motion events on one camera are grouped into one incident. Play it, download it, or **keep** it so the storage limit does not remove it.

### 📊 Dashboard
Cameras online, incidents today and yesterday, storage used, last motion per camera, a 24-hour motion strip and notifications.

### 📡 Live preview
A still picture that refreshes about every two seconds by default, stamped with the camera's name, room, date and time.

</td>
<td width="50%" valign="top">

### 🔔 Alerts
Encrypted alerts in the Viewer app on the paired phones of all admins. When no phone confirms an alert within 30 seconds, it goes out through Telegram, if you have set that up. Switch to **Home** to silence pushes while notifications keep arriving in the viewer.

### 👥 Accounts and groups
Viewer accounts see only the rooms of their groups. Admin accounts see everything.

### 🏠 Rooms and sensitivity
Group cameras into rooms. Set one of four motion sensitivity levels for each camera.

### 🔒 Guard screen lock
A password locks the app on the phone and hides the preview while recording continues.

### 🧰 Install and update
One script sets up the server on Debian. An **Update server** button installs new versions, and the Guard app checks GitHub Releases for its own.

</td>
</tr>
</table>

**Not built yet:** live video, AI analysis of events, urgent actions on the phone (sound, flashlight, vibration) and remote access for production.

**Known limits:** *Pause recording* and *Recording size* in the viewer are not yet applied by the phone. Set the size on the phone itself. The newest Guard app features still need testing on a real phone.

---

## 🧭 How it fits together

```mermaid
flowchart LR
    P1["📱 Guard phone<br/>kitchen"] -->|home Wi-Fi| S
    P2["📱 Guard phone<br/>garage"] -->|home Wi-Fi| S
    P3["📱 Guard phone<br/>hallway"] -->|home Wi-Fi| S
    S["🖥️ Server (Debian)<br/>footage · events · alerts"] --> V["🌐 Viewer<br/>computer browser or Android app"]
```

- **Guard**: the Android app on a phone. It records one place and detects motion.
- **Server**: a Python program that stores the footage, serves the viewer and sends alerts.
- **Viewer**: the page where you watch and, as an admin, set things up. **Phones need the Viewer app for it**, because phone browsers do not open it. There is no app for iPhones.

---

## 🚀 Start here

The full walkthrough, with exact commands and what each screen should show, is in **[docs/SETUP.md](docs/SETUP.md)**. It is written for someone who has never set up a server.

### 🧾 What you need

| | Item | Notes |
| :-: | --- | --- |
| 🖥️ | **A computer that stays on** | Tested on a Dell Inspiron 3537 with Debian stable. It needs enough disk space for the footage you want to keep. |
| 📱 | **One Android phone per camera** | Android 7.0 or newer. Tested on a Samsung Galaxy J5 (2017) with LineageOS 7.1.2. Tests on a Poco M4 Pro 4G are in progress. Keep each phone plugged in. |
| 📶 | **A Wi-Fi router** | Phones and server must be on the same home network. |
| 💻 | **A computer with a browser, or an Android phone with the Viewer app** | For the viewer. The app needs Android 8.0 or newer. |

### 🗺️ The steps

1. **Install the server.** On a Debian computer:

   ```bash
   git clone https://github.com/mintyross/OnlyGuarder.git
   cd OnlyGuarder
   sudo ./server/install.sh --port 8000
   ```

   The script prints a **setup code** at the end.
2. **Create the admin account.** Open `http://<server>:8000/admin` and enter the setup code.
3. **Create a pairing code.** In the viewer, open **Settings**, then **Cameras and rooms**. The code is valid for 10 minutes.
4. **Install the Guard app** on each phone from GitHub Releases.
5. **Pair the phone** with the server address (for example `http://192.168.1.50:8000`), the guard name and the code.
6. **Add rooms and name the cameras** in the same Settings section.
7. **Test it.** Walk in front of a camera and check that an event appears.

<details>
<summary><b>What the install script does</b></summary>

- Installs the server into `/opt/onlyguarder`.
- Keeps the footage and the database in `/var/lib/onlyguarder`.
- Runs the server as the `onlyguarder` service, which starts at boot.
- Sets up the **Update server** button.
- Checks that the server answers before it finishes.

</details>

---

## 🔐 Security and privacy

- 🏠 **Keep it on your home network.** Plain HTTP is acceptable only on a trusted home network. Do not open the server to the internet with port forwarding.
- 🧪 **Tailscale is for development only.** A different solution for remote access is planned for production.
- 🗝️ **Passwords and tokens** are set in the app and kept on the server. Viewer passwords and device tokens are stored as hashes.
- 💾 **Footage stays on your server.** Alerts are text only. Updates are fetched from GitHub.
- 🎙️ **Audio.** Recordings include sound. That can be illegal in some places without consent, so check the law where you live.

> [!TIP]
> Found a security problem? Report it privately through GitHub, not in a public issue.

---

## 🗂️ Project layout

| Folder | Contents |
| --- | --- |
| `guard/` | The Android app that runs on each phone (Kotlin) |
| `server/` | The server (Python, FastAPI, SQLite), the install and update scripts |
| `viewer/` | The web viewer |
| `viewer-app/` | The Android app that shows the viewer on phones and gets the alerts (Kotlin) |
| `docs/` | Setup guide, plans and screenshots |
| `.github/` | Continuous integration and the Guard release workflow |

## 🧪 Tests

The server test suite runs on every push. To run it yourself:

```bash
cd server
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest
```

The Android app has unit tests for its recording and motion logic.

---

## 📄 License

MIT. See [LICENSE](LICENSE). Copyright © 2026 mintyross.

<div align="center">

*Built for one home. Made to be shared.*

</div>
