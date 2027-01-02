# Changelog

What is new for people who use OnlyGuarder. The server, the Guard and the Viewer app each have their own numbers. The text of a version is also shown with its [release](https://github.com/mintyross/OnlyGuarder/releases).

## Viewer app 1.1.1, not released yet

### Repaired

- **An update that does not work at once** no longer leaves the app waiting. Google Play Protect can stop a new version the first time. The app now says so and offers **Try again**, also when you left it in between.

### What you need to do

Install the update. It is still installed by the old version, so the fault can happen one last time. If the app stays at **Preparing the update**, close it, open it again and install once more.

## Server 1.1.0, 2027-01-02

### New

- **Log in with your fingerprint** in the Viewer app, at home and from outside. Turn it on under *Settings*, *Security* with *Fingerprint on this phone*. It needs version 1.1.0 of the app and Android 9 or newer. Your password still works, and sensitive changes still ask for it.
- **Events without footage are hidden.** When footage was deleted, its events leave all lists and the count of the day. On *Events*, the button with the eye shows them again, with a dark picture. Motion whose footage has not arrived always stays.

### Repaired

- **The choice between released versions and the newest changes** can be saved again on servers that were updated before 0.9.0.
- **The line with the camera and the time** no longer stacks up when several events are opened one after the other.
- **The log of an update** goes on while its window is open.

### What you need to do

Press *Update server*, before you update the apps.

## Guard 1.1.0, 2027-01-02

### New

- **Unlock the app with your fingerprint.** Turn it on under **Device**, **Lock**. Your password still works. It needs Android 9 or newer and a finger that the phone already knows.

### Repaired

- **A camera that looks for its focus** no longer counts as motion. The Guard waits until the picture is sharp again, for two seconds at most. Recording goes on all the time.

### What you need to do

Install the update. The pairing stays.

## Viewer app 1.1.0, 2027-01-02

### New

- **Log in with your fingerprint**, once the server has version 1.1.0. Turn it on at home under **Settings**, **Security**. When somebody adds a finger to the phone, the app asks for the password again.

### Repaired

- **Password managers find the login again.** The app showed its pages under an address that Bitwarden could save but never find.

### What you need to do

Install the update. Log in once more by hand and let the password manager save or update the entry. The theme may have to be chosen again.

## Server 1.0.0, 2027-01-01

**The first full version.** It holds everything of the trial version 0.9.0 below, and what the trial at home found.

### Repaired

- **The notifications all look the same.** Each has a sign and a colour for its kind, the name of the camera and the time.
- **A home with one camera** has a dashboard that fits it. The picture stands beside the day and the latest motion, and nothing is stretched over the whole screen.

### What you need to do

Press *Update server*. If you come from a version before 0.9.0, read the part of 0.9.0 too.

## Guard 1.0.0, 2027-01-01

**The first full version.** Nothing has changed since the trial version 0.9.0. If you come from an older version, the part of 0.9.0 says what is new.

### What you need to do

Install the update that the app offers under *Device*. The pairing stays.

## Viewer app 1.0.0, 2027-01-01

**The first full version.** The app itself has not changed since the trial version 0.9.0. What is new on the dashboard and in the notifications comes from the server, so update the server to 1.0.0.

### What you need to do

Install the update that the app offers under *App settings*. The pairing stays.

## Server 0.9.0, 2026-12-31

The trial version before 1.0. The whole viewer has a new look, and updates come as tested packages.

### New

- **A new look** for every page, light and dark, for computers and phones. Fewer words, clearer colours.
- **Updates by version.** *Update server* installs released versions, checks them first and goes back by itself when a new one does not start.
- **The first account is made in the browser.** The older admin panel is no longer needed.
- **On phones,** pinch the timeline to see minutes or the whole day, and use the back gesture to go one page back.
- **Password managers** can fill in the login and the code.

### Repaired

- A recording is confirmed only when it is completely on the disk. Before, a power cut in the wrong second could lose it.
- A full disk no longer causes errors. The server says so, and the camera phones keep their recordings.
- A storage limit of 0 deleted all footage. It now counts as no limit.
- With months of footage, a day opens in a moment instead of ten seconds.
- The browser is told to run nothing but the viewer itself, which makes several kinds of attacks harder.

### What you need to do

Press *Update server*. If the page then asks for it, approve the update of the introducer at Cloudflare. If you never set a storage limit, choose one under *Settings*, *Storage*.

## Guard 0.9.0, 2026-12-31

The trial version before 1.0.

### New

- **A new look,** the same as in the viewer, light and dark.
- **A phone without room says so.** It stops recording, tells the viewer, and goes on when there is room again. Before, recordings failed without a word.

### Repaired

- Android could copy the key of the phone and waiting footage into a backup at Google. This is off now.

### What you need to do

Install the update that the app offers under *Device*. The pairing stays.

## Viewer app 0.9.0, 2026-12-31

The trial version before 1.0. For the new look, update the server to 0.9.0 first.

### New

- **A new look** for the app's own pages, a new icon, and the theme that you choose in the viewer.
- **The back gesture** goes to the page before and no longer closes the app.
- **Password managers** can fill in the login.

### What you need to do

Install the update that the app offers under *App settings*. The pairing stays.

## Before 1.0

Guard 0.1.12, Viewer app 0.7.0 and older versions were trials in one home. Their history is in the [commits](https://github.com/mintyross/OnlyGuarder/commits/main).
