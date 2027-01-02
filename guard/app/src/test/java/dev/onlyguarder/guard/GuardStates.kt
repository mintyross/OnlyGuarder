package dev.onlyguarder.guard

/** Every state that the screens can be in, with long names, for the tests of the look. */
object GuardStates {
    private val camera = GuardUiState(
        status = GuardUiStatus.RECORDING, server = GuardUiServer.CONNECTED, lastContact = "31.12.26, 11:59 PM", waitingToSend = 128,
        cameraName = "Kitchen window towards the garden and the shed", roomName = "Kitchen and dining room",
        motionScore = .006, actualResolution = VideoResolution.SD, serviceRunning = true, previewFrameWidth = 480, previewFrameHeight = 640,
        paired = true, serverUrl = "http://192.168.1.50:8000", guardId = "guard-1", appVersion = "0.1.12", androidVersion = "14",
        battery = "100%, charging", missingForRestart = emptyList(),
    )
    private val setup = camera.copy(screen = GuardUiScreen.SETUP)
    private val device = camera.copy(screen = GuardUiScreen.DEVICE)
    private val rooms = listOf(GuardUiRoom(null, "No room"), GuardUiRoom(1, "Kitchen"), GuardUiRoom(2, "Room of the children on the second floor"))

    val all: Map<String, GuardUiState> = linkedMapOf(
        "recording" to camera,
        "motion" to camera.copy(motionScore = .03, audioEnabled = true, sensitivity = MotionSensitivity.MAXIMUM),
        "moving" to camera.copy(moving = true),
        "no answer" to camera.copy(server = GuardUiServer.SILENT),
        "refused size" to camera.copy(resolution = VideoResolution.FULL_HD),
        "wide picture" to camera.copy(previewFrameWidth = 1920, previewFrameHeight = 1080),
        "starting" to camera.copy(status = GuardUiStatus.STARTING, server = GuardUiServer.UNKNOWN, lastContact = ""),
        "paused" to camera.copy(status = GuardUiStatus.PAUSED_BY_OWNER),
        "paused in viewer" to camera.copy(status = GuardUiStatus.PAUSED_IN_VIEWER),
        "battery" to camera.copy(status = GuardUiStatus.PAUSED_BY_BATTERY, battery = "12%"),
        "blocked" to camera.copy(status = GuardUiStatus.CAMERA_BLOCKED),
        "phone is full" to camera.copy(status = GuardUiStatus.PHONE_FULL, server = GuardUiServer.SILENT, waitingToSend = 4210),
        "stopped" to camera.copy(status = GuardUiStatus.STOPPED, serviceRunning = false, roomName = "", cameraName = "guard-1", waitingToSend = 0),
        "message" to camera.copy(message = "Not saved. The server refused it (HTTP 500) and may need an update.", messageIsAlert = true),
        "quiet message" to camera.copy(message = "Pair this phone first."),
        "stop?" to device.copy(window = GuardUiWindow.StopService),
        "update window" to camera.copy(window = GuardUiWindow.Update("v0.1.13", "\u2022 The Guard has a new look\n\u2022 It has a light theme")),
        "update problem" to camera.copy(window = GuardUiWindow.UpdateProblem("The downloaded file is not a newer Guard app, so it was deleted. Nothing was installed.")),
        "first setup" to setup.copy(paired = false, serverUrl = "", guardId = "", missingForRestart = null),
        "setup" to setup.copy(pairingCode = "123456"),
        "another camera" to setup.copy(guardId = "guard-2", dropsFootage = true, formError = "Enter the six digits of the pairing code."),
        "removed" to setup.copy(paired = false, removed = true, formBusy = true),
        "name" to setup.copy(pairingStep = 2, pairingName = "Kitchen window"),
        "name without answer" to setup.copy(pairingStep = 2, formError = "The server does not answer, so the saved name stays."),
        "room" to setup.copy(pairingStep = 3, rooms = rooms, pairingRoom = 2),
        "room without answer" to setup.copy(pairingStep = 3),
        "device" to device.copy(updateStatus = GuardUiUpdateStatus.CURRENT, theme = GuardTheme.DARK, fingerprint = true),
        "device needs you" to device.copy(
            missingForRestart = RestartSetting.values().toList(), updateStatus = GuardUiUpdateStatus.AVAILABLE, updateVersion = "v0.1.13",
            updateNotes = "\u2022 The Guard has a new look", serviceRunning = false, cameraAllowed = false, microphoneAllowed = false,
        ),
        "update failed" to device.copy(updateStatus = GuardUiUpdateStatus.FAILED, missingForRestart = null, battery = ""),
        "checking" to device.copy(updateStatus = GuardUiUpdateStatus.CHECKING),
        "locked" to camera.copy(lockMode = GuardUiLockMode.LOCKED),
        "locked with a fingerprint" to camera.copy(lockMode = GuardUiLockMode.LOCKED, fingerprint = true, lockError = "The fingerprints of this phone have changed. Use the password, and turn this on again under Device."),
        "locked and stopped" to camera.copy(lockMode = GuardUiLockMode.LOCKED, status = GuardUiStatus.STOPPED),
        "wrong password" to camera.copy(lockMode = GuardUiLockMode.LOCKED, lockError = "Wrong password."),
        "forgot" to camera.copy(lockMode = GuardUiLockMode.LOCKED, window = GuardUiWindow.ForgotPassword),
        "new password" to camera.copy(lockMode = GuardUiLockMode.SET_PASSWORD),
        "new password refused" to camera.copy(
            lockMode = GuardUiLockMode.SET_PASSWORD, lockValue = "long-enough", lockConfirmValue = "something", lockError = "The two passwords are not the same.",
        ),
    )
}
