# Guard Android UI plan

Status: Compose implementation added and Android debug build passes; physical-phone verification is still pending.

## Product goal

The Guard is a camera appliance first and a setup app second. Its open screen should answer three questions quickly: is this phone guarding, can it reach the server, and is motion detection working? Primary actions should be easy to hit while the phone is mounted, while configuration stays understandable and deliberate.

This plan covers `guard/`, the Android app. The browser viewer has a separate redesign plan in `docs/UI_SCOPE.md`.

## Current starting point

`MainActivity` builds the pairing, naming, room and live screens in Kotlin. The live screen already has a camera preview, service state, motion meter, sensitivity and recording-size choices, live audio, pause, stop and change-pairing actions. It adapts between portrait and landscape and is compatible with Android 7.0 (API 24).

The duplicate title is a confirmed bug. The manifest sets the application label to `OnlyGuarder` and leaves the activity on the platform default theme, which supplies the legacy window title. Remove that activity title with an explicit no-action-bar theme and leave exactly one Compose screen title. Reproduce the result on a phone to confirm the rendered fix. Keep the application label `OnlyGuarder` for launcher and system surfaces.

## Design principles

1. **State before settings.** Show the camera's recording state and server connection at the top. Use a word and an icon/color together; never rely on color alone.
2. **Safe, obvious actions.** Make pause/resume the main control. Put stop and re-pair under a clearly named device/settings area and explain consequences before destructive or disruptive actions.
3. **Progressive setup.** Pairing is a short, resumable flow with one task per step, visible progress, clear validation and a useful recovery path.
4. **No silent disagreement.** Show pending, saved, rejected and offline states. Do not imply a setting took effect until the service/server confirms it.
5. **Mounted-phone ergonomics.** Large touch targets, readable status at a glance, usable portrait and landscape layouts, and controls that remain reachable when the keyboard or system bars take space.
6. **Privacy by default.** Avoid putting the server address, pairing code, device token or other credentials in status text, logs, screenshots or analytics.

## Proposed information architecture

Use three simple destinations with a compact top app bar and visible back behavior:

| Destination | Purpose | Main contents |
| --- | --- | --- |
| **Guard** | At-a-glance operation and immediate controls | State, server state, preview, motion meter, pause/resume, recent health summary |
| **Camera setup** | Camera-specific configuration | Name, room, sensitivity, recording size, rotation/preview checks |
| **Device** | Phone and connection management | Pairing, service start/stop, battery state, app version/update, concise device status |

For a first release, these can remain one activity with screens or sections rather than introducing a complex navigation framework. The live Guard destination should stay the default after pairing. Setup destinations must have a clear route back without accidentally stopping recording.

## Screen plan

### Guard home

Header: `Guard` plus the camera name (or `Unnamed camera`). Remove the duplicate legacy title. Below it, show a prominent state card with icon, state label and plain-language detail. Show last server contact only after adding a timestamp status field to `GuardService`; the current status exposes reachability but not when contact last succeeded. State variants:

- **Recording · Connected**: normal healthy state.
- **Recording · Server unreachable**: local recording state remains explicit; show last contact and retrying status.
- **Paused by you**: prominent Resume action and explanation that uploads/recording are paused as applicable.
- **Paused by battery policy**: explain that recording pauses below 20% while not charging, resumes when charging or when battery reaches 20%, and uploads continue while recording is paused. Do not direct the user to battery settings as the fix.
- **Phone moving**: say motion scoring is temporarily paused while the phone is moved.
- **Stopped**: clear Start recording action.
- **Starting / reconnecting / saving**: show progress and prevent duplicate submissions.

Place the preview below the state, with a neutral unavailable placeholder if camera preview is not attached. Keep a clear `Preview is local` label so a user does not infer that this is a remote live stream. The motion meter should show current score and threshold with human-readable labels; explain that it is a detector signal, not a count of people.

Make Pause/Resume the visually strongest action. Keep audio clearly labeled and default off. Avoid a one-tap stop action on the home surface; the Device screen can offer Stop service with a confirmation that explains whether it will stay stopped after reboot.

### Pairing and recovery

Use a 3-step flow with a progress indicator: **Connect** (server address, guard ID, and six-digit pairing code), **Identify camera** (name), **Place camera** (room), then a review/finish screen. Pairing requires the guard ID. Validate the server address before pairing; label LAN HTTP clearly while it is supported. Preserve safe, non-secret draft fields across rotation and process recreation, but clear the pairing code after success, cancellation, or expiry. Never display or persist a code in a diagnostic report.

Error copy should include the next action: server unreachable (check address and Wi-Fi), code rejected/expired (create a new code), camera already paired (use the intended server or remove the old pairing), or name/room save unavailable (retry later; recording can still start if that is the current supported behavior). An explicit `Change pairing` flow should explain that changing the server can disconnect this phone from its current camera.

### Camera setup

Group settings by intent rather than presenting a long control list:

- **Identity:** camera name and room, with current saved values.
- **Detection:** sensitivity presets with short descriptions; show save state and server/service outcome.
- **Recording:** quality/resolution choices, actual negotiated resolution, and a simple storage/bandwidth hint if measurable without guessing.
- **Preview and orientation:** a preview check and orientation status; do not add manual controls unless automatic orientation proves insufficient.

Keep current settings visible while a save is pending. If offline, say whether a change is queued, held locally, or rejected; never invent offline queue behavior that the service does not support.

### Device and diagnostics

Show app version, Android version, battery level/charging state, service state, camera/microphone permission state, and last successful server contact once the new `GuardService` timestamp field exists. Keep this as a visual status summary; in-app logs and log export are outside this redesign.

The current update check is invoked only from `MainActivity.onCreate`, and a stored timestamp limits it to at most once every six hours. Network, parse and non-success HTTP failures are silent; the UI only shows a dialog when a newer release is found. Keep that behavior accurately represented in the current-state UI. The planned manual **Check for updates** button should initiate a fresh check and report current, update available (version and release notes before download), or failed (with Retry). Keep update installation consent in Android's normal flow. Battery guidance must describe the actual 20%/charging policy rather than suggesting Android battery settings.

## Interaction, accessibility and platform behavior

- Use a consistent type scale, spacing and semantic colors, with a dark palette suitable for a camera that may stay open in a dim room. Add a light theme only if it can be maintained consistently.
- Touch controls should meet Android accessibility sizing guidance (aim for at least 48 dp). Add content descriptions to icons and meaningful labels to meters and status changes.
- Support screen readers, large font/display scaling, keyboard navigation, and switch access. Do not convey detector state only through animation.
- Respect system navigation/edge insets and keep controls scrollable in compact portrait and landscape. Keep the preview's aspect ratio and avoid cropping the only useful picture.
- Provide haptic feedback only for meaningful transitions and make it nonessential. Avoid looping animation; respect system animation scale.
- Use inline field errors and a persistent status region for network results. Do not use transient toast-only feedback for important failures.
- Preserve navigation and safe drafts through rotation/process recreation. Do not automatically start/stop the Guard service merely because the UI screen changed.
- Add a password lock that covers the whole app screen and hides the camera preview while locked. Locking the UI must not stop recording or uploads. Store only a salted password hash; never store the password itself. The first redesign includes this lock, while lock timing, initial password setup and forgotten-password recovery remain open decisions.

## Security and privacy requirements

The UI must not be used as a substitute for server authorization. Pairing codes are short-lived and should be treated as secrets: numeric keyboard, no autofill/history, clear on success, and no clipboard action. Mask any device credential if a future screen needs to show credential status; there is no reason to expose the raw token.

Moving the device token from ordinary `SharedPreferences` to Android Keystore-backed encrypted storage is a later security task, not a prerequisite or part of this visual redesign. Keep the current server-removal behavior in mind when that separate credential-storage work is planned.

The current app allows cleartext because the home server currently supports LAN HTTP. The UI should identify that connection mode and avoid calling it secure. A later transport phase should add HTTPS and certificate validation/pinning appropriate to owner-managed home servers, with a clear migration/pairing story. Do not silently disable certificate checks or place tokens in URLs. Keep token-bearing requests out of logs and diagnostic exports.

Permission prompts should happen in context with a plain explanation. Camera and microphone permissions are distinct: live audio should remain off unless the user enables it, and denying microphone access should not block camera recording unless recording genuinely requires it. This behavior needs verification against the service implementation before changing the current combined permission flow.

## Technology direction

Use **Jetpack Compose with Material 3** for the redesign. This is a requirement, not an option. Preserve the API 24 floor (Android 7.0); verify dependency versions and Compose compiler/toolchain compatibility without raising `minSdk`. Use AndroidX lifecycle-aware state and a small ViewModel/state-holder boundary.

Migrate incrementally: first reproduce the duplicate title on the phone, find whether it comes from theme/window decor or another view, and leave exactly one title; then move one screen at a time into Compose. Keep camera preview as an Android `TextureView` hosted through interop and keep service/camera logic outside composables. Do not rewrite the recorder or service as part of the visual migration. A real Android build and phone test are required; source inspection or pure JVM tests alone are not sufficient.

Suggested separation:

- `GuardUiState`: immutable status and setting values exposed by the service/config layer.
- `GuardUiEffect`: one-off navigation, permission request, or system settings action.
- UI: renders state and emits user intents; it does not own recording/service lifecycle.
- Data/service layer: the sole authority for whether changes are persisted and applied.

Use lifecycle-aware collection and keep camera preview attachment tied to the visible lifecycle. Add tests for pure state mapping and validation where feasible; build the Android app and verify the real preview, password lock, audio, permissions and service behavior on the Poco and the older Android 7.1.2 device.

## Feature suggestions

### Include in the first redesign

- A compact health summary: recording, server reachability, last upload/contact, battery and actual resolution.
- Better offline guidance and clear connection state.
- A manual `Check for updates` button with current, update available, and check failed states.
- A whole-screen password lock that hides the preview while recording and uploads continue.
- Clear save states for settings and protection against accidental duplicate taps.

### Later scope

- Android Keystore-backed encryption for the device token, migrated from ordinary preferences.
- HTTPS pairing and certificate identity confirmation for remote or untrusted networks.

Do not add chat, AI summaries, remote flashlight/sound actions, cloud accounts, a complex multi-camera dashboard, a clip-folder browser, in-app logs, or device-administrator protection to this redesign. Those belong in the viewer or a separate scope.

## Delivery sequence

1. **Title and Compose baseline:** reproduce the duplicate title on the phone, find its source, leave exactly one title, add Compose/Material 3 while preserving API 24, and make a real Android build.
2. **Visual hierarchy:** redesign the existing live home around service state, server state, preview, motion meter and primary pause/resume action. Add a last-contact timestamp field to `GuardService` if that display is retained.
3. **Setup and settings:** build the visual pairing flow with server address, guard ID and pairing code; add progress, validation, save feedback, grouped camera setup, device status and a manual update check.
4. **Password lock:** add a whole-screen password lock that hides the preview and leaves recording/uploads running; store only a salted password hash. Lock on foreground loss, set the password on first launch, and recover a forgotten password by clearing app data and pairing again.
5. **Accessibility and polish:** screen reader pass, large text, touch targets, inset/keyboard behavior, reduced motion and error recovery.
6. **Build and phone verification:** perform a real Android build and test on current and oldest supported Android versions, including rotation, screen off/on, battery below 20%, charging/resume, denied permissions, server outage, lock/unlock, stop/resume and pairing removal.

## Acceptance checks

- No duplicate title appears; each screen has exactly one useful app header and the launcher still reads OnlyGuarder.
- A user can tell in a few seconds whether local recording is active, whether the server is reachable, and what action is available. Battery-paused state says recording resumes on charging or at 20% and uploads continue.
- Every configuration action reports whether it saved and applied; offline states do not imply success.
- Pairing never exposes the device token; pairing codes clear at the defined lifecycle points. The lock stores only a salted password hash and hides the whole app screen/preview without stopping recording or uploads.
- Stop, re-pair and other disruptive actions explain their impact before completion.
- The Compose layout builds and remains usable at API 24, with large fonts, portrait, landscape, system insets and screen readers.
- Preview lifecycle changes do not stop the background Guard service or break recording.
- A real Android build succeeds and the phone test verifies the title, preview, lock and service behavior.

## Decisions and remaining open item

- Lock whenever the app leaves the foreground.
- Require a password to be set on the first launch of the redesigned app.
- If the password is forgotten, clear app data and pair the Guard again.
- Decide the supported remote-network security story before HTTPS/pinning is implemented.
