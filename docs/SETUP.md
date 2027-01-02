<div align="center">

# 🧭 OnlyGuarder setup guide

### From an empty computer to your first motion alert

This guide is for someone who has never set up a server or an Android app. Follow it in order. Every step says what you should see, so you know you are on track.

[**Before you start**](#-before-you-start) · [**Server**](#-part-1-the-server) · [**Phones**](#-part-2-the-guard-phones) · [**Cameras**](#-part-3-rooms-and-cameras) · [**Test it**](#-part-4-test-it) · [**Trouble?**](#-trouble)

</div>

> [!WARNING]
> OnlyGuarder records pictures **and sound**. Read the rules of your country before you record anyone, and tell the people who live with you. It is a hobby project and does not replace a certified alarm system.

---

## 🧾 Before you start

### What you need

| | Item | Notes |
| :-: | --- | --- |
| 🖥️ | **A server computer** | An old laptop is enough. Tested on a Dell Inspiron 3537 with Debian stable. It stays on, so keep it plugged in. How much disk space you need is in part 3.3. |
| 📱 | **One Android phone per camera** | Android 7.0 or newer. Tested on a Samsung Galaxy J5 (2017) with LineageOS 7.1.2, and in part on a Poco M4 Pro 4G. |
| 📶 | **Your Wi-Fi router** | Phones and server must be on the same home network. |
| 💻 | **A computer with a browser** | For first-time setup and the viewer. Android phones show the viewer in an app of their own (part 5). |
| ⌨️ | **A keyboard and a screen** | For the server computer during installation. You can unplug them afterwards. |

### What you need to know

You only need to be able to open a terminal, paste a line, press Enter, and read the output. Every command is given in full below.

> [!TIP]
> Write down three things as you go: the **server address** (for example `192.168.1.50`), the **admin password** you choose, and the **guard names** you use. You will need them on every phone.

---

## 🖥️ Part 1: The server

### 1.1 Install Debian

1. Download **Debian stable** (the *netinst* image) from [debian.org](https://www.debian.org/distrib/).
2. Write it to a USB stick. On Linux or macOS, the `dd` tool does this. On Windows, use [Rufus](https://rufus.ie).
3. Boot the server computer from the USB stick and follow the installer.
4. When it asks what software to install, tick **SSH server** and **standard system utilities**. Untick the desktop environment if you do not need one.
5. Finish the installation and let the computer restart.

You should see a login prompt, or a desktop, on the server.

### 1.2 Find the server address

Log in on the server and run:

```bash
hostname -I
```

The first address printed is the **server address** (for example `192.168.1.50`). Write it down.

> [!NOTE]
> Give the server a fixed address in your router's settings, so the address does not change after a restart. Your router's manual shows how.

### 1.3 Download OnlyGuarder

Download the package of the server and unpack it:

```bash
wget https://github.com/mintyross/OnlyGuarder/releases/download/server-v1.1.0/OnlyGuarder-Server.tar.gz
tar -xzf OnlyGuarder-Server.tar.gz
```

A newer version may exist. The [releases](https://github.com/mintyross/OnlyGuarder/releases) show it: the server has names such as *OnlyGuarder Server 1.1.0*. You can also install 1.1.0 now and update later with one button.

Go into the new folder:

```bash
cd OnlyGuarder-Server
```

### 1.4 Run the install script

```bash
sudo ./server/install.sh --port 8000
```

The first run can take a while, because it downloads the Python packages. It shows a numbered step from 1 to 8, and it may print dots while it waits. This is normal.

When it finishes, it prints three things:

- The address of the viewer, such as `http://192.168.1.50:8000/`.
- A line that starts with **First start: enter this setup code**.
- The server answers, and the service starts at every boot.

> [!IMPORTANT]
> Copy the **setup code** exactly. It is needed in the next step, and it is printed only until you set the admin password.

<details>
<summary><b>I missed the setup code</b></summary>

Run this on the server to see the last one that was printed:

```bash
sudo journalctl -u onlyguarder --no-pager -n 200 | grep 'setup code' | tail -n 1
```

The code is the last word on the line.

</details>

### 1.5 Set the admin password

1. On a computer on your network, open the address from the installer, for example `http://192.168.1.50:8000/`.
2. You should see the heading **Welcome**.
3. Type the **setup code** into **Setup code**.
4. Choose a password of at least 8 characters and type it twice.
5. Tap **Create admin account**.

The viewer then opens, already logged in, and offers to set up your second factor. From now on, everything is done in the viewer.

> [!NOTE]
> The admin password is the key to everything in the system. Write it down somewhere safe.

### 1.6 Set up your second factor

Admins also need a 6-digit code from an authenticator app. Any standard app works, and it needs no internet. **Until this is done, an admin can watch but not change anything**, so you cannot pair a phone yet.

1. Install an authenticator app on your own phone.
2. In the viewer, open **Settings**, then **Security**, tap **Second factor**, and then **Set up**.
3. Type your password.
4. Scan the picture with the app. If the viewer is open on the same phone, tap **Open the authenticator app on this phone** instead.
5. Type the code the app shows and tap **Switch on**.
6. Print or copy the ten **recovery codes**. They are shown only once.

> [!IMPORTANT]
> Do not keep the recovery codes only on the phone with the authenticator app. You need them when that phone is lost.

From now on, the code is asked for on each new device, and then every 30 days. Viewers can do the same setup if they wish.

From here on, **Settings**, **Setup** shows what is done and what comes next, up to the tested offline alarm. It looks again every few seconds, so a tick appears while you hold the phone. A step that stops working later loses its tick, and a line on the dashboard then says so. What it says about a phone is about the one you paired last.

**Security** is also where you change your password and see the devices that use your account. Sensitive changes ask for your password and a code again when the last check is older than ten minutes. A login lasts four hours and can be extended, but after 24 hours you have to log in again.

---

### Password managers

A password manager such as Bitwarden can fill in and save the login, on Windows and on Android. On a computer, save the login when the browser extension offers it.

The Viewer app does not use the address of your server, so a password manager may not recognise it the first time. Search for the entry of OnlyGuarder there once, and let the manager remember it for the app. If it asks for an address, add `https://viewer.onlyguarder.home.arpa` to the entry as a second one. Before version 1.1.0 of the app, this address ended with `.invalid`. Such an entry fits nothing in Bitwarden, so change it once. On Android the manager must be chosen in the settings of the phone, under **Passwords, passkeys and accounts** or **Autofill service**.

> [!TIP]
> The recovery codes can be kept in the password manager too. Then a lost phone does not lock you out.

### Log in with your fingerprint

The Viewer app can log you in with your finger, at home and from outside. It needs Android 9 or newer, and a finger that your phone already knows.

1. At home, log in with your password in the Viewer app.
2. Open **Settings**, then **Security**, and switch **Fingerprint on this phone** on. If your last check is older than ten minutes, the app asks for your password and a code first.
3. Touch the sensor.

From then on the app asks for your finger when it needs a login. **Your password keeps working**, and sensitive changes still ask for it. The fingerprint login ends when you remove the phone under **Signed in**, when you change your password on another device, and when somebody adds a finger to the phone. Then log in with the password and switch it on again.

> [!IMPORTANT]
> Every finger that your phone knows can log in. Do not switch it on when somebody else's finger is stored on your phone.

### 1.7 Another way from outside: Tailscale (optional)

**Most people can skip this.** To watch from outside on a phone, use the Viewer app (part 5.6), which needs nothing else. Tailscale is a separate service that also lets a *computer* open the viewer from outside, without opening anything on your router.

<details>
<summary>Set up Tailscale</summary>

1. On the server, install Tailscale by following the steps on the [official Linux page](https://tailscale.com/download/linux).
2. On the server, run:

   ```bash
   sudo tailscale up
   ```

   Open the link it prints and sign in.
3. On the device you watch from, install Tailscale from its official page and sign in with the **same account**.
4. On the server, find its Tailscale address:

   ```bash
   tailscale ip -4
   ```

5. On a watching computer, open `http://<tailscale address>:8000/`. The viewer should load as it does at home. On a phone, type `<tailscale address>:8000` in the Viewer app, under **App settings**, as the second address.

> [!NOTE]
> The Tailscale address works only while both devices are online and signed in to the same account. Pairing works only at home, not through Tailscale.

</details>

### 1.8 Remote access through Cloudflare (optional)

The **introducer** is a small helper program in your own free Cloudflare account. Your server keeps one outgoing connection to it, so your router needs no open port. **Today it lets you pair phones and computers, and phones confirm their alerts through it** (part 5). It also tells your phone when your home goes silent (part 5.4). You can skip this part. Recording and the viewer at home never need it.

1. Create a free account at [Cloudflare](https://dash.cloudflare.com/sign-up), confirm your email address and switch on a second factor there. **You do not need a payment card.** If Cloudflare asks for one, stop.
2. In the viewer, open **Settings**, **Remote access**, and tap **Set up**. Your server loads the tools it needs, which can take a few minutes.
3. The page shows a **code**. Tap **Copy**, then **Open Cloudflare**, enter the code there and approve it. The code is valid for five minutes, and you can make a new one.
4. If your Cloudflare account has no `workers.dev` name yet, the page asks you to choose one there. Take a **neutral name**, because it is part of a public address. Then come back and tap **Go on**.

**Connection** should then show **Connected**. The first time can take a few minutes. You can leave the page during the setup and come back to it.

> [!IMPORTANT]
> Cloudflare should ask for three permissions: to see your account, to change Workers scripts, and to stay logged in. If it lists any other, do not approve it and press **Stop**. The setup ends this login by itself. If it could not, the page says so and tells you what to remove at Cloudflare.

The setup runs on your server as a separate program that cannot read your footage, your accounts or your settings.

> [!NOTE]
> When a new version of the server needs a new introducer, the **Server** page goes on with it right after **Update server**, and you approve one code. It updates the same introducer and keeps its address. Until then, the old one keeps working. If nobody approves, all admins get a notification.

<details>
<summary>Another way: from a computer</summary>

Use this if the button is missing or does not work. You need a computer with [Node.js](https://nodejs.org/) 22.19 or newer and a copy of this project.

1. Open a terminal in the `OnlyGuarder` folder and install the tools of the introducer. This is needed once for each new version:

   ```bash
   npm ci --prefix introducer
   ```

2. Start the setup:

   ```bash
   node introducer/setup.js
   ```

3. Your browser opens a Cloudflare page. It should ask for the same three permissions. Approve it within two minutes. The tool ends this login when it finishes.
4. When the tool asks for the address and the code, open **Set up from a computer** under **Settings**, **Remote access** in the viewer, and make a code there. When a connection exists already, tap **Connection** first. Type both into the tool. The code works once and for ten minutes.

</details>

When the connection is down for ten minutes, you get one alert. If your home internet is down, Telegram cannot be reached either, and you find the alert in the viewer. The **offline alarm** (part 5.4) tells you also then. **Disconnect**, which you find under **Connection**, makes the server forget the introducer. To remove it completely, also delete it in your Cloudflare account.

**Free allowance** on the same page shows how much of Cloudflare's free daily allowance the introducer has used. You get one warning a day when 70% is used. The allowance starts again at midnight UTC. Tap **30 days** for two charts. Tap a bar to see its day and its number. A day without a bar had no report.

---

## 📱 Part 2: The Guard phones

Each phone becomes one **Guard**. Repeat these steps for every phone.

### 2.1 Install the Guard app

The Guard app is published as an APK file on the project's **GitHub Releases** page.

1. On the phone, open the release page in a browser and download the newest APK file.
2. Open the downloaded file. Android will ask whether you allow installs from this source. Allow it for the browser or file manager you used, then install.

> [!NOTE]
> Signed APK releases are available on the project's **GitHub Releases** page. Build from the `guard/` folder only for development or recovery; the steps are in the expandable section below.

<details>
<summary><b>Build the APK yourself (development or recovery)</b></summary>

1. On any computer, install [Android Studio](https://developer.android.com/studio).
2. Open the `guard/` folder from the project as a project.
3. Choose **Build → Build Bundle(s) / APK(s) → Build APK(s)**.
4. Copy the APK from the `app/build/outputs/apk/` folder to the phone.

Android Studio is needed only for this build. Once releases are published, you do not need it.

</details>

### 2.2 Place the phone

Where the phone sits decides what it sees, so choose the spot before you pair it.

| Do | Don't |
| --- | --- |
| 📐 Mount it high, about 2 metres or more, so it is out of reach | 🪟 Point it at a window or a bright lamp, because the glare hides the picture |
| 🎯 Aim it at the place you want to see, with a clear view of the door or the room | 🌞 Leave it in direct sunlight or next to a heater, because the phone overheats |
| 📶 Check that the phone has a good Wi-Fi signal where it sits | 🏘️ Point it at your neighbours' property or a public street |
| 🔌 Put it within reach of a power socket and a short, tidy cable | 🧱 Hide it behind a curtain or a plant, because it cannot see through them |

> [!TIP]
> Test the spot before you fix it. After you pair the phone, look at its picture in the viewer at different times of day, and move the phone until the picture is clear.

> [!NOTE]
> The live preview stops when the phone's screen turns off, because the Guard app does not keep the screen on. The phone is designed to keep recording with the screen off. Check this on your own phone before you rely on it.

### 2.3 Keep the phone running

- Plug the phone in and keep it plugged in. It records all the time.
- Turn off battery optimization for OnlyGuarder if your phone has it. Phones made by Xiaomi, Poco and some other brands stop background apps unless you allow them to run in the background.
- Allow OnlyGuarder to start automatically after a reboot, where your phone has that setting.
- After pairing, open **Device** in the Guard app. If *After a restart* lists settings, tap each one and allow it for OnlyGuarder. Newer Android versions block the camera after a restart until the app is open, and with these settings the app opens itself. Xiaomi, Redmi and Poco phones need three: **Autostart**, **Display over other apps** and **Display pop-up windows while running in the background**. Then restart the phone once, unlock it, and check that the app opens by itself and records again. Give it a few minutes, because Android tells the apps about a restart one after another.

### 2.4 Pair the phone

1. Open **OnlyGuarder** on the phone.
2. Choose a **password** for the app and tap **Set password**. The app asks for it each time it is opened, so nobody who holds the phone can stop the recording. Later you can also unlock it with your finger: open **Device**, and switch **Fingerprint** on under **Lock**.
3. In the viewer, open **Settings**, then **Cameras**, and tap **Pair a phone**. Type a name for this phone in **Guard id**, for example `guard-1`. Tap **Create code**.
4. The window shows a six-digit **pairing code**. It is valid for 10 minutes. If a camera with this name exists already, the viewer asks first, because the new phone takes its place. The name, the room and the footage stay.
5. On the phone, fill in the three boxes:
   - **Server**: the address of the server, such as `http://192.168.1.50:8000`.
   - **Guard id**: the same name you typed in the viewer, such as `guard-1`.
   - **Pairing code**: the six digits.
6. Tap **Continue**. Type a name for the camera, tap **Continue** again, choose its room and tap **Save**. Rooms are created in part 3, so *No room* is fine for now.
7. Allow **camera**, **microphone** and **notifications** when Android asks, and unlock the app once more.

The **Camera** page opens, with the live picture and a motion meter. The phone also appears under **Phones** on the same page.

> [!TIP]
> Give each phone its own guard name (`guard-1`, `guard-2`, and so on), so you can tell the cameras apart in the viewer.

---

## 🏠 Part 3: Rooms and cameras

Each camera gets a **label**, a **room**, and a **general view**. The general view is the camera shown first in its room on the **Cameras** page.

### 3.1 Create the rooms

1. Open **Settings**, then **Cameras**, and tap **Add room**.
2. Type the room name, such as `Kitchen`, and tap **Add room**.
3. Repeat for each room.

### 3.2 Set up each camera

1. On the same page, tap the camera under **Phones**.
2. Type a **Name** (for example `Sink`), choose its **Room**, and tick **General view of the room** if this camera should represent the room.
3. Tap **Save**.

> [!NOTE]
> Each room can have only one general view. Ticking the box on one camera clears it on the others in the same room.

The label and the room are stamped on every live picture and shown as subtitles on every recording, so choose names you will recognize later.

### 3.3 Set a storage limit

**Without a limit, the footage stays until the disk is full, and then the server takes no more.** With one, the oldest footage makes room for the new.

1. Open **Settings**, then **Storage**.
2. Set **Limit** to a size that leaves at least 20 GB of the disk free, and tap **Save**.

A camera that records all day needs about this much:

| Recording size | One day | One week |
| --- | --- | --- |
| 480p | 10 GB | 70 GB |
| 720p | 28 GB | 200 GB |
| 1080p | 45 GB | 310 GB |

To keep one recording for longer, open its event and tap **Keep**. The limit never removes it.

---

## ✅ Part 4: Test it

1. Open the viewer on a computer on your network: `http://192.168.1.50:8000/`. On an Android phone, use the Viewer app (part 5).
2. You should see the **Cameras** page, with a tile for each camera and a choice of the room above them.
3. Walk in front of a camera.
4. Give it a few seconds, then click the camera's tile. Its page shows the live picture, with **Motion**, **Footage** and **Camera** beside it, or below it on a phone.
5. On the same page, the admin can change the sensitivity and the recording size, and pause or resume recording.
6. Optional: set up **alerts**. The Viewer app gets them once a phone is paired (part 5.3). As a second way, or without the app, set up **Telegram** (part 5.5). Walk in front of the camera again and check that the alert arrives.

> [!IMPORTANT]
> If a camera shows **No picture yet**, the phone has not sent its first picture yet. Give it a minute, then check *Trouble?* below.

---

## 📲 Part 5: The Viewer app and paired devices

### 5.1 Install the Viewer app

The **OnlyGuarder Viewer** shows everything that the website shows, on Android 8 or newer. It is a different app from the Guard, and both can be on the same phone.

**On phones, the viewer opens only in this app.** A phone's browser shows just where to get it. There is no app for iPhones, so use a computer instead.

1. On the phone, open the [releases](https://github.com/mintyross/OnlyGuarder/releases) and take `OnlyGuarder-Viewer.apk` from the newest release named *OnlyGuarder Viewer*.
2. Open the file and allow the installation.
3. At home, on your own Wi-Fi, tap **Type the address**, enter the address of your server, for example `192.168.1.50:8000`, and tap **Connect**. The app remembers this server and accepts no other one.

The app looks for new versions by itself and installs them while it is closed, if the phone allows it. To update at once, tap **Look for a new version** under **App settings**, then **Install**, and confirm Android's question. The app closes during the update, and you open it again.

### 5.2 Pair a phone or a computer (optional)

A paired device has its own key, and your home knows it. **A paired device shows whether your home is there, also when you are away, and a paired phone of an admin can get alerts** (part 5.3). A paired phone can also watch from anywhere (part 5.6). You still log in as before.

You need the outside connection from part 1.8 and your second factor. **Only an admin can pair devices, and only at home**, not through Tailscale. Open the viewer with the address that your other devices use too, such as `http://192.168.1.50:8000`.

1. In the viewer, open **Settings**, **Security**, and tap **Pair a device**. For another person, open **People**, tap the account, then **Paired devices**, and tap **Pair a device** there. That person needs a second factor first.
2. **For a phone**, open the app on it and tap **Scan a code**. If it already knows your home, tap **Scan a pairing code** under **App settings**. If the viewer is already open in the app on this phone, tap **Pair this phone** instead. **For the computer you are using**, click **Pair this computer**. Chrome and Edge work.
3. The new device shows *Waiting for your home*. In the viewer, check its name and press **Add this device**.

> [!IMPORTANT]
> The code is like a key to the door until it is used. If your device shows *Code already used*, somebody else was faster: press **Refuse** and make a new code.

All admins get a notification about every new device. If you see one that nobody at home added, remove the device and change your password.

The state is under **App settings** in the app, and on the page that opened on the computer.

**If you lose a device**, open **Settings**, **Security** on another one and choose **Lost a device**. It loses its access at once. If you pair the same phone again, the viewer offers to remove its old entry. Switching off or resetting the second factor of an account removes all its paired devices.

### 5.3 Turn on alerts on a phone (optional)

The phone must be paired, belong to an **admin**, and have the Google Play services, as nearly all Android phones do.

1. Right after the pairing, the app turns on the alerts by itself. Allow the notifications when Android asks. If you said no, or the phone was paired before, open **App settings** in the app and tap **Turn on alerts**.
2. Your home sends a first test through Google. The app says *Alerts are on* only after this test has arrived.
3. Right after that, your home sends a **test alert** that you can see, and then a **test of the offline alarm** (part 5.4). Both come by themselves, once for each newly paired phone. **Settings**, **Setup** shows a tick for each one that arrived, and there you can send them again.

> [!NOTE]
> If the app says that your home does not answer, press **Update server** and update the introducer if the page asks for it (part 1.8).

Alerts are encrypted for your phone, so Google cannot read them. Google sees that a message is sent, and when.

**The phone confirms every alert it has shown.** When no phone does that within 30 seconds, the alert also goes out through Telegram, if it is set up (part 5.5), with the line *No phone has confirmed this alert*. **Set it up as the second way.**

**Your home tests every phone each morning at nine**, without a sound or a notification. If a phone has not confirmed anything by 18:00, the admins get a notification that names it. The phone also checks itself: when it has heard nothing from home for a day and a half, it tries to repair the alerts and tells you if that does not work. After **Force stop** in Android's settings, a phone gets no alerts until you open the app again.

### 5.4 The offline alarm

When the power, the internet or the server at home fails, your home cannot send anything any more. The introducer notices this and tells the phones of all admins: *Your home has gone silent*. When home is back, you hear how long it was silent and what probably happened.

It works by itself on every phone from part 5.3, once three things are up to date: the server, the introducer (part 1.8) and the Viewer app. **Open the new app once on each phone.** It then asks whether it may work in the background. Allow this, so the app can also look by itself, about every 15 minutes, whether your home is still there. While the phone sleeps, this can take longer.

1. Open **Settings**, **Alerts** in the viewer. Beside **Offline alarm** it should say *Watching*.
2. Tap **Test**, then **Send a test**. A notification should appear on each phone listed there.
3. Try the real thing once: take your phone off the Wi-Fi and switch off your router for five minutes. The alarm comes after about three to four minutes.

**After** sets how many minutes your home must be silent first. Before you switch something off on purpose, use **Pause**. All admins hear about a pause, and it ends by itself.

The alarm is sealed at home in advance, so neither the introducer nor Google can read or change it. It can be used for less than a day after your home went silent. Your home tests this way every morning too, without a sound, and tells the admins when it does not work.

### 5.5 Telegram as the second way (recommended)

Your phone can be off or without internet. Then **Telegram** brings the alert, also to a second phone or a computer. You need Telegram on your phone, and about two minutes. It is easiest in the Viewer app, because you copy a text from Telegram.

1. In the viewer, open **Settings**, **Alerts**, tap **Bot**, and then **Set up Telegram**. The window leads you through the rest.
2. Tap **Open BotFather**, the helper of Telegram for making bots. A *bot* is a small account that sends you the alerts. Send it `/newbot`.
3. BotFather asks for two names. The first one can be anything. For the second one, the page suggests a name that you can copy.
4. BotFather answers with a long message that contains a **token**. Copy the whole message, paste it into the page and tap **Next**.
5. Tap **Open your bot** and press **Start** in Telegram. A first message arrives there, and the page says **Telegram works**.

> [!IMPORTANT]
> The token is like a password for the bot. Do not show it to anybody else.

**Send a test message** checks it at any time. To use another chat or another bot, tap **Set up again**. Alerts through Telegram are text only, and Telegram can read them.

> [!NOTE]
> Older versions could also send alerts through ntfy. That has ended. If you used it and have not set up Telegram, all admins get one notification about this.

---

### 5.6 Video from outside (recommended)

Away from home, the Viewer app shows the same screens as at home. It connects your phone directly to your server, encrypted all the way. Your router needs no open port, and no footage passes through Cloudflare or another service.

You need a paired phone (part 5.2), a second factor for its account, and version 0.7.0 or newer of the Viewer app.

1. At home, open **Settings**, **Remote access** in the viewer. Switch **Video from outside** on, tap **Turn on**, and type your password and a code.
2. Turn off the Wi-Fi of your phone and open the Viewer app. After a few seconds, it shows the login.
3. Log in with your password and a code. This login is separate from the one at home. The code is asked for again every 30 days. If you switched the fingerprint on at home, your finger is enough.

**From outside you can watch, but not delete or switch off anything.** The settings are only for looking. You can still change your password, keep footage, switch between *Home* and *Away*, and remove a lost phone.

> [!NOTE]
> Some networks do not allow a direct connection. The app then says so. Try another Wi-Fi or mobile data.

**The live view is a smooth video**, as smooth as the preview rate of the camera allows. The rate can be changed only at home: open the camera's page and move the slider **FPS**, up to 15. Without that, a new camera sends only one picture every two seconds. After ten minutes the app asks *Are you still watching?* and stops until you answer. This saves mobile data and the battery of the camera phone.

Everything you watch uses your mobile data, about 20 MB for each minute of video in 720p, and about 5 MB for each minute of live video. All admins hear about every new login from outside that needed a code, and when somebody turns this on or off. It can be turned on only at home.

## 🔁 Updating later

The easiest way is the **Update server** button in the viewer, under **Settings**, then **Server**. It loads the newest **released** version from GitHub, checks it, runs its tests, installs it and restarts the service. If the new version does not start, the old one is restored automatically. A folder of its own, `/var/lib/onlyguarder-update`, holds the log and what was loaded. If the introducer must change too, the same page goes on with it and asks you for one approval at Cloudflare (part 1.8). The page shows the installed version, the result of the last update and, under **Log**, the update log.

Under **Install**, on the same page, you can choose *Newest changes* instead of *Released versions*. They are not tried out yet, so choose them only if you want to help with testing. Back at *Released versions*, the server waits until a release is newer than what it runs.

**If the button does not work,** download and unpack the newest package as in part 1.3, and run the install script again. It copies the new server, viewer and introducer, updates the Python packages and restarts the service. Your footage and settings stay in `/var/lib/onlyguarder`.

For the phones, install the newest APK over the old one. Your pairing stays in place.

---

## 🛠️ Trouble?

<details>
<summary><b>The viewer does not open</b></summary>

- Check that the server is on and that the address and port are right, for example `http://192.168.1.50:8000/`.
- Check that your device is on the same Wi-Fi network as the server.
- On the server, check that the service is running:

  ```bash
  sudo systemctl status onlyguarder
  ```

</details>

<details>
<summary><b>The phone says "Server unreachable"</b></summary>

- The server must be on and reachable from the phone's network. Test by opening the viewer address in the phone's browser. If you see *Use the app on this phone*, the phone reaches the server.
- If the phone says "Server refused the change (HTTP …)", the server is older than the app. Run the install script again on the server, as described in *Updating later*.

</details>

<details>
<summary><b>The pairing code does not work</b></summary>

Pairing codes expire after 10 minutes, and each one works once. Create a new code in **Settings**, then **Cameras**, and try again.

If the phone says **Too many wrong codes**, create a new code in the viewer and use that one.

</details>

<details>
<summary><b>The Viewer app cannot scan or pair</b></summary>

- The Guard uses the camera while it records. On a phone with both apps, log in to the viewer inside the app and tap **Pair this phone**, which needs no camera.
- *Pair devices at home* means that the viewer is open through Tailscale or another network. Connect to your own Wi-Fi and open the viewer with the home address of the server.
- *This code is too old or was replaced* means that ten minutes are over or that the window was closed. Make a new code.
- *This code belongs to another home* protects you from a wrong server. To change the home, first tap **Forget this home** under **App settings**.

</details>

<details>
<summary><b>The Viewer app does not connect from outside</b></summary>

- *This network does not allow a direct connection*: try another Wi-Fi or mobile data. If it happens often, a different network is the only help for now.
- *Your home did not answer*: try again after a moment. If it stays like this, the server is older than the app. Update it at home.
- *Your home has been silent since …*: the power, the internet or the server at home has failed.
- *From outside, your account needs a second factor*: set it up at home, under **Security**.
- *The clock of this phone does not match the one at home*: let Android set the time by itself.

</details>

<details>
<summary><b>The phone stops recording in the background</b></summary>

Turn off battery optimization for OnlyGuarder, and allow it to start automatically after a reboot. On Xiaomi, Poco and some other phones, look for **Autostart** and **Battery saver** settings.

</details>

<details>
<summary><b>The phone does not record after a restart</b></summary>

Open the Guard app once. It then records again. To let the app do this itself, allow the settings that the app lists under **Device**, *After a restart*. Without **Display over other apps**, most phones show the notification *OnlyGuarder is not recording*, and a tap on it is enough. Without **Autostart**, a Xiaomi, Redmi or Poco phone does not start the app at all and shows nothing. If the phone has a PIN, the app can start only after you unlock the phone once.

</details>

<details>
<summary><b>The server was switched off or lost power</b></summary>

Power the computer on by hand. The service starts at boot, and the phones resume uploading when the server is back. Nothing is lost while the server is off, but footage waits on the phone until the server answers.

</details>

<details>
<summary><b>The disk or a phone is full</b></summary>

- *The disk is full* in the notifications means that the server takes no new footage, and the phones keep theirs. Open **Settings**, then **Storage**, and set a lower limit, or tap **Clean up**. The phones then send what they kept.
- *This phone is full* in the Guard means that nothing is recorded until there is room again. Usually the server was away for long. If it is back and the number at *Waiting to be sent* falls, wait. Otherwise delete other files from the phone.

</details>

<details>
<summary><b>I forgot the admin password</b></summary>

If another admin account exists, that admin can set a new password in **Settings**, then **People**. Otherwise, use the home server:

1. Log in on the server and run:

   ```bash
   sudo bash /opt/onlyguarder/server/recover.sh
   ```

2. Type the number of the admin account. The command prints a code. It works once, for 15 minutes.
3. Open the viewer at home and choose **I can't log in** below the login form.
4. Enter the admin name, the code from the server and a new password.
5. Set up your authenticator app again. The old one and the old recovery codes no longer work.

All other devices that used this account have to log in again with the new password.

</details>

<details>
<summary><b>I lost the phone with my authenticator app</b></summary>

Log in on another device with your password. When the code is asked for, choose **Use a recovery code** and type one of the codes you saved. The viewer then offers to set up a new authenticator. Next, open **Settings**, then **Security**, tap the lost phone under **Signed in**, and then **Remove**. This signs it out at once. If the lost phone was unlocked, change your password there too.

Without recovery codes, ask an admin to open **Settings**, then **People**, tap your account and choose **Reset second factor**. If you are the only admin, follow the steps under *I forgot the admin password*.

</details>

<details>
<summary><b>The code from my authenticator app is always wrong</b></summary>

The codes depend on the time. The error message shows the time of the server's clock. If it is wrong by more than half a minute, correct the clock of the server, or of the phone if that one is wrong. Recovery codes work even when a clock is wrong.

</details>

---

<div align="center">

*Take your time. Every step is one you can undo.*

[⬆ Back to the README](../README.md)

</div>
