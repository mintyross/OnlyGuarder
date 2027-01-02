# The look of OnlyGuarder

Written on 2026-12-31. The viewer page follows it in the frame, the menu, the themes, the Dashboard, the page of a camera, Cameras, Events, the player, the settings and the login. The Guard, the pairing page of the introducer and the Viewer app follow it too. The reasons are in step 1 of `RELEASE_1_PLAN.md`.

## Colours

A colour has a meaning. Blue is OnlyGuarder itself: its sign, what is chosen, and the button that matters. Green runs, orange moves or waits, red is an error or deletes. Blue therefore never tells a state, and a state is never blue. The names stand at the top of `viewer/index.html`, and no part of the page writes a colour directly, except on pictures and video, which are black in both themes.

| Name | Dark | Light | Used for |
| --- | --- | --- | --- |
| `--bg` | `#0f1110` | `#ecefec` | The page |
| `--surface` | `#171a19` | `#fbfcfb` | Cards, bars and menus |
| `--secondary` | `#232826` | `#e6eae6` | Quiet buttons, and what the mouse is over |
| `--field` | `#0f1110` | `#f3f5f3` | Fields |
| `--line` | `#353b38` | `#c2cac5` | The line around a thing |
| `--soft` | `#272c2a` | `#dde2de` | The lines inside it |
| `--text` | `#f3f5f2` | `#161a18` | Text |
| `--muted` | `#a5ada8` | `#545d58` | Text beside it that matters less |
| `--accent`, `--on-accent` | `#2e6be6`, `#ffffff` | `#1d5fd8`, `#ffffff` | What is chosen, the main button and progress, with the letters on it |
| `--accent-ink`, `--wash` | `#7fabff`, `#1a2744` | `#1d5fd8`, `#dfe8fa` | Signs and lines in blue on a surface, and the soft blue behind them |
| `--live` | `#62d394` | `#15794a` | Runs, is done |
| `--motion`, `--motion-text` | `#ffb02e` | `#e07b00`, `#9a4d00` | Motion, and what waits |
| `--recorded` | `#3a5da0` | `#8fb1ea` | Footage in a timeline |
| `--alert`, `--danger` | `#ff8276`, `#a32d26` | `#b3261e` | An error, and buttons that delete |

Every text has a contrast of at least 4.5 to 1. A test measures this in both themes.

## Themes

*System*, *Light* and *Dark* are chosen in the settings and kept on the device, under `theme` in the storage of the browser. A short script in the head of the page sets the class `light` before anything is drawn.

## Sizes

| Part | Size |
| --- | --- |
| Rail, from 900 pixels | 88 wide |
| Bar on top | 64 high, and 60 on a phone |
| Menu on a phone | Floats 14 above the edge, 58 high |
| Corners | 12 for cards, 9 for controls, and round for the menu |
| Controls in the bar | `--control`, 40 high, and higher with large text |
| Space between cards | 12 |

## Movement

Nothing snaps into place. A page comes in softly, a window rises and leaves the same way, and bars grow to their value. It takes a quarter of a second at most, and nobody has to wait for it: a window that leaves is closed at once. What refreshes by itself does not move. People who switched animations off in their system see none, in the viewer and in both apps.

A press shows itself by the brightness of what is pressed, never by the blue box of the browser.

## Windows, gestures and the way back

**Only the newest window can be seen.** The ones below it, and the player, wait unseen and come back when it closes. On a phone a window and the player can be pulled down by their title.

On the timeline, two fingers zoom around the place between them, one finger moves a zoomed day, and a tap plays from there.

The back gesture asks the page first, through `onlyGuarderBack`. It closes the newest window, then the player, then the open notifications, and then leads to the page before. Only on the Dashboard and the login does it leave the app.

## Password managers

Every field for a password has the `autocomplete` that its purpose needs, and a hidden field with the name of the account beside it, so a password manager knows what to fill and what to save. Such a field stands in a real form. The secret fields of the Guard tell Android the same. The Viewer app shows the page under `viewer.onlyguarder.home.arpa`, because a password manager finds an entry only when the address ends with a known public suffix.

## The page of a camera

The picture and its controls stand on the left, a column with *Motion*, *Footage* and *Camera* on the right, and the day below both. From 900 pixels all of it fits on one screen, and only the column scrolls. On a phone the order is picture, day, column. The lists show the day that is chosen in the timeline.

A click on a row plays it in the page. The three dots open it in a window of its own, where it can be downloaded, kept or deleted.

A choice between a few values is a row of buttons, built by `createChoice`. A slider is not used, because its value cannot be hit exactly on a phone. A button that shows only a picture is built by `iconButton`, which always gives it a name and a hint. The answer to a change is a short message over the page, shown by `say`. It moves nothing and goes away by itself. What stays wrong, such as a phone that does not record, stands above the picture until it is right again.

## Cameras and Events

Both pages begin with their filters, which are lists of equal size with a drawn sign, built by `createFilter`. The first choice of each, such as *All rooms*, leaves nothing out. What is chosen stands in the address, so a page can be linked to and stays the same after a reload.

The tiles of the cameras are those of the Dashboard, built by `createWall`. They stand room by room, with the general view first. *Removed* is a choice among the rooms. A general view that is offline shows the picture of another camera in its room and says so.

A single camera on the Dashboard stands beside its day and the latest motion from 900 pixels on. It takes at most half of the page. A line of the day is as high with one camera as with many.

A notification is one row, built by `notifRow`: the sign of its kind from `NOTIF_KINDS`, the title, the time, and one text below. For a camera the title is its name and the text says what happened. A new kind of the server gets a sign there, and until then the bell.

An event is one row or one tile, built by `momentRow` on every page. It shows a picture, the camera, the length, the time and the score as a bar. Events stand under their day, 60 at a time.

The player is one window for the whole page. It comes from below on a phone. The main button leads to the timeline, and only the button that deletes is red. What it has to say stands in one line between the video and the buttons.

## Before the login

There is no bar and no menu, only the sign of OnlyGuarder and one box in the middle, built by `showDoor`. The first account, the login, the code, the way back for a lost login, a server that does not answer and the page for the browser of a phone all have this form. A box has one main button. Other ways are rows below it. What went wrong stands between the fields and the button, and the field to correct is chosen again.

The pairing page at Cloudflare, `introducer/page`, has the same form in three small files of its own, because it may load nothing else. It follows the theme of the computer. `test_pairing_page.py` compares its colours and its sign with the viewer. The name OnlyGuarder appears only with a code or on a paired computer, so a stranger who finds the address reads only *This device is not paired*.

## The settings

Nine sections stand beside the page, and on a phone they are a list of their own. A section is one or two columns of boxes, built by `settingsBox`. A box has a title, and at most one state beside it, such as *Watching*.

A box holds rows, built by `settingsItem`. A row has a mark, a name and one thing at its end. With an arrow it opens a window, and without one it only tells something. Actions such as *Add room* are the last row. What deletes is red and stands last in its window.

A window is built by `settingsDialog`. It has a title, one main button, and more actions as rows below it. It holds the keyboard, closes with Escape and gives the focus back. Another page takes it along, except for the recovery codes, which are shown only once. `openLive` makes a window that follows the server while it is open.

A number has a button on each side, built by `settingsStepper`, and can also be typed. Changes of a page are saved together, by one bar at the bottom, which takes the place of the menu on a phone. A wrong value is explained below its field and nothing is saved.

From outside, only what has the class `works-outside` can be pressed. The rest still tells its state, without the arrow.

## The Guard

The Guard has the same look, drawn with Compose. `Look.kt` holds its colours, sizes and signs, and `Parts.kt` its boxes, rows, buttons, fields and windows. `GuardColorsTest` compares the colours and signs with `viewer/index.html`, so a change there must be made in both.

It has three pages, *Camera*, *Setup* and *Device*, and the title of the first is the state of the recording. Its menu floats like the one of the viewer. On its side, or on a tablet, it becomes a rail, and the picture stays still beside the rest. Controls are 48 high, because they are always pressed with a finger. With very large letters, two texts of a row stand below each other, and so do the parts of a choice.

The lock is the door of the Guard, in the form of the login. Behind it nothing of the app exists on the screen, not even for a screen reader, and no window can stand over it. It says that recording goes on only while that is true.

The icon is the white sign on the blue of the light theme. The one of the Viewer app has a play sign in the place of the lens, so the two can be told apart on one phone.

## The Viewer app

The page tells the app its theme and whether its bar on top is there, with `OnlyGuarderApp.look`. The bars of Android then have the colour of what they touch, and the app keeps the theme for its next start. With *System*, both follow the phone.

The app has only two forms of its own pages, in `OwnPages.kt`: the door, like the login, and *App settings*, with a bar and boxes like the settings of the viewer. `Parts.kt` builds their parts, and the colours are in `res/values` and `res/values-night`. `LookTest` compares them with the viewer, and `OwnPagesTest` measures every state.

What the app has to say stands in a line below the page and not over it, because the page may need an answer in the same moment, such as *Add this device*. What Android itself draws in the page, such as an open list, follows the theme of the phone.

## Rules

A label stands on one line and never leaves its box. A name that is too long is cut, with the full name under the mouse, and a state such as *offline* is never cut. The title of the Dashboard is the state of the home. It says *All quiet* only when every camera is online and records.

Pictures are cut to fill their place, but never by more than a third. Otherwise they are shown whole.

A page changes only what is different. It is not built anew while somebody looks at it.
