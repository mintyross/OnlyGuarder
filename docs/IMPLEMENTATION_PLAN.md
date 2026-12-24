# Implementation plan: playback, Guard updates, notifications, and timeline

Status: proposal based on the request on 2026-12-24. Items below are not implementation decisions until reviewed.

## Goals

Reduce routine server CPU use by keeping uploaded recordings in their original form and describing visible labels and timestamps in sidecar subtitle data. Let a capable client render those subtitles during playback. Do expensive video processing only when a user requests a downloadable, permanently stamped output, preferring GPU encoding when the installed ffmpeg build and hardware support it and falling back to CPU.

Give Guard users a clear path to discover and install APK releases published on GitHub. Fix the reported notification behavior once the screenshot or a reproducible description is available. Make the camera timeline navigable at different time scales, support faster playback, and let users select and download a bounded time range.

## Current repository facts

- `server/update.sh` updates the server and viewer from the `main` branch. It is not an Android app updater.
- Guard APKs are currently described in `docs/SETUP.md` as manually downloaded from GitHub Releases. `guard/app/build.gradle.kts` currently declares version code 1 and version name 0.1.0.
- The server currently queues watermarking of uploaded segments with ffmpeg. Event clip endpoints also produce media, and existing downloads use `Content-Disposition`.
- The viewer already has camera timeline playback, a notification bell/panel, and segment/event download actions. `docs/UI_SCOPE.md` is the current viewer specification.
- No notification screenshot was found in the repository or supplied workspace files. The exact visual or behavioral defect remains unknown.

## Proposed architecture and phases

### 0. Baseline and contract review

Review current server segment ingestion, event clip generation/download endpoints, auth and group filtering, the viewer camera player/timeline, CI/release workflows, APK signing configuration, and current notification UI/API. Record representative CPU time, output size, and a sample segment's metadata before changing the pipeline. Preserve source footage and existing authorization behavior.

Deliverables: endpoint/data-flow map; explicit compatibility contract for old segments; measurable baseline; implementation branches and acceptance checklist.

### 1. Subtitle sidecars and playback

Stop treating upload-time burned-in labels as the normal path. Generate a small sidecar from segment metadata and event/label metadata without decoding video. Use SRT as the portable stored format; expose WebVTT for HTML `<track>` playback because browser-native text tracks use WebVTT. Validate escaping, timestamps, Unicode labels, and camera/room names. Keep camera identity and time overlays readable and synchronized across segment boundaries.

Add an authenticated sidecar endpoint (or safely served sidecar file) that enforces the same camera/group access as video. The viewer should attach the subtitle track and retain a way to turn captions off. Native external players can use the SRT file alongside a downloaded source video. Do not promise ASS rendering by browsers; consider ASS only if a concrete player requirement needs styling. Existing burned-in files remain playable. Do not rewrite or reconstruct footage to migrate old recordings.

Acceptance: new uploads incur no per-frame subtitle encoding; subtitles align to segment start and end and render in the viewer; inaccessible cameras cannot retrieve video or subtitle metadata; older footage remains available; recording and playback work when ffmpeg is absent for sidecar generation.

### 2. On-demand download encoding

Separate the original recording path from optional export rendering. First determine whether a requested download needs any encode at all: serve source bytes when the requested range and format allow it, and use stream-copy/remux where compatible. For a permanently watermarked export, launch an isolated job only after the user requests it. Detect ffmpeg encoder availability and usable GPU devices at runtime; select a supported hardware encoder, report progress/failure, and fall back to CPU with a bounded concurrency/queue policy. Never make upload or ordinary playback wait for export work.

Define job lifecycle, cancellation, temporary storage cleanup, access control, and safe filenames. Keep source footage immutable. Make server admin settings or deployment configuration explicit for GPU preference and CPU limits. Do not claim GPU acceleration when the selected encoder silently falls back.

Acceptance: uploads do not trigger routine video re-encoding; an export request produces a correctly timed and watermarked file; supported GPU path is observable; unavailable GPU uses CPU fallback; concurrent requests cannot exhaust server resources; original video is preserved after export failures.

### 3. Guard GitHub release updates

Create a separate Android release/update design, independent from `server/update.sh`. Publish signed APKs through GitHub Releases using a repeatable GitHub Actions workflow, monotonically increasing `versionCode`, and release notes. The app checks a configured official repository's latest stable release, compares versions, and shows release details. Since Android package installation requires user approval for a sideloaded app and matching signing identity, use an explicit download/install handoff with the system package installer; do not silently install or bypass Android controls. Ask for unknown-app install permission only when needed and explain the OS prompt.

Pin the release owner/repository, define stable vs prerelease behavior, API compatibility minimums, update check frequency, offline behavior, APK checksum/signature verification, and rollback guidance. Do not embed a signing private key in source or logs. Keep manual release-page installation as a recovery route.

Acceptance: CI creates a versioned signed release artifact from an authorized tag; Guard detects a newer stable release, handles network/API errors, downloads only the expected APK, verifies integrity, and launches the platform installer; existing pairing/settings survive an in-place signed update; users can defer and retry.

### 4. Notification bug reproduction and fix

The requested screenshot is not present in the workspace. Before coding, obtain the screenshot or a short reproduction including app/page, expected behavior, actual behavior, account role, and relevant server/client logs. Then trace the issue through notification creation, visibility/group filtering, unread tracking, polling, rendering, and click navigation. Write a focused regression test at the layer that reproduces the defect and fix the root cause without changing notification semantics unrelated to the report.

Acceptance: the supplied scenario is reproduced before the fix and passes after it; admin and non-admin visibility rules and unread counts remain correct; phone and desktop layouts are checked if the screenshot indicates a layout issue.

### 5. Timeline controls and range download

Extend the existing timeline rather than replacing it. Add zoom levels (whole day through a useful close-up), preserve the selected instant while zoom changes, and keep the local-day axis, gaps, incident marks, and keyboard navigation coherent. Add visible playback speed controls with supported rates (initial proposal: 1x, 1.5x, 2x, 4x, 8x); clearly distinguish faster playback from seeking. Consider whether fast-forward means playback speed or a seek jump and keep both controls discoverable.

Allow click-drag selection with keyboard-accessible start/end controls and an explicit selected duration. Add a server endpoint that accepts camera and start/end timestamps, validates ordering and maximum duration, enforces account group access, and returns only overlapping footage. Prefer source segment downloads or stream-copy when possible; route required rendered output through the export job from phase 2. Clearly report gaps and whether the result is one archive/file or multiple segment files. Do not expose paths or accept arbitrary filesystem locations.

Acceptance: zoom and pan keep event marks and playback position aligned; gaps are represented accurately; playback rate changes do not mutate source timestamps; selected-range downloads include only overlapping footage and timestamps, reject invalid/oversized requests, and enforce group access; progress, cancellation, and partial failure are understandable.

## Dependency order

1. Baseline and contract review.
2. Subtitle sidecar/API and viewer playback integration.
3. On-demand export job infrastructure, then range-download integration.
4. Guard GitHub Release workflow and in-app update prompt.
5. Notification fix after the screenshot/reproduction arrives; this can proceed independently.
6. Timeline zoom, playback speed, and range-selection UI, with server integration after phases 2 and 3.

## Cross-cutting engineering constraints

- Follow `CLAUDE.md` and the newest handoff before implementation. Branch before implementation; do not commit or push unless requested.
- Keep the viewer as one vanilla JavaScript page with no build step or external runtime dependencies.
- Every new server read/download endpoint must enforce the existing account/group camera access checks and receive tests for access denial and normal behavior.
- Protect the server from unbounded export jobs, disk growth, and CPU/GPU contention. Keep source footage immutable and clean up temporary products.
- Treat sidecar captions as presentation metadata, not a substitute for authentic source timestamps or evidence integrity. Make subtitle tracks optional and preserve an original-video download path.
- Verify server tests and viewer syntax/browser behavior. The Android app cannot be compiled in this sandbox; report that limitation and require Android/device verification for Guard changes.
- Do not change `README.md` without the owner's confirmation.

## Open questions

- Which subtitle presentation is required in the viewer and downloaded files: camera/room label, timestamp, or both? Should users be able to disable each separately?
- Should a selected range download be a single remuxed file, a ZIP of original segments plus subtitles, or offer both?
- What should the max selectable range be, and should non-admin users have the same maximum?
- Which GPU hardware/encoder should be supported first on the target Debian server?
- What notification bug does the missing screenshot show?
- Which GitHub repository and release channel should Guard check, and is a valid Android signing key already being used for installed APKs?

