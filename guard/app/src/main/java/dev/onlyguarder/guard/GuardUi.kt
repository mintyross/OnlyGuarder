package dev.onlyguarder.guard

import android.view.TextureView
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import java.util.Locale

/** The places of the menu. The activity decides which one is open. */
enum class GuardUiScreen { GUARD, SETUP, DEVICE }

/** What the phone does now. */
enum class GuardUiStatus {
    RECORDING,
    PAUSED_BY_OWNER,
    PAUSED_IN_VIEWER,
    PAUSED_BY_BATTERY,
    CAMERA_BLOCKED,
    PHONE_FULL,
    STOPPED,
    STARTING,
}

/** Whether the server at home answers. */
enum class GuardUiServer { UNKNOWN, CONNECTED, SILENT }

enum class GuardUiUpdateStatus { IDLE, CHECKING, CURRENT, AVAILABLE, FAILED }

/** The screen before all others. The activity checks the password and decides when it is asked for. */
enum class GuardUiLockMode { NONE, LOCKED, SET_PASSWORD }

/** A window over the screen. */
sealed interface GuardUiWindow {
    object StopService : GuardUiWindow
    object ForgotPassword : GuardUiWindow
    data class Update(val version: String, val notes: String) : GuardUiWindow
    data class UpdateProblem(val text: String) : GuardUiWindow
}

data class GuardUiRoom(val id: Int?, val name: String)

/**
 * Everything that the screens show. They keep nothing themselves, except how far they are scrolled.
 * It never holds the token of the phone.
 */
data class GuardUiState(
    val screen: GuardUiScreen = GuardUiScreen.GUARD,
    val dark: Boolean = true,
    val theme: GuardTheme = GuardTheme.SYSTEM,
    val status: GuardUiStatus = GuardUiStatus.STOPPED,
    val moving: Boolean = false,
    val server: GuardUiServer = GuardUiServer.UNKNOWN,
    val lastContact: String = "",
    val waitingToSend: Int = 0,
    val cameraName: String = "",
    val roomName: String = "",
    val motionScore: Double = 0.0,
    val sensitivity: MotionSensitivity = MotionSensitivity.DEFAULT,
    val resolution: VideoResolution = VideoResolution.DEFAULT,
    /** What the phone records, or null while it does not */
    val actualResolution: VideoResolution? = null,
    val audioEnabled: Boolean = false,
    val serviceRunning: Boolean = false,
    val previewFrameWidth: Int = 16,
    val previewFrameHeight: Int = 9,
    val paired: Boolean = false,
    val removed: Boolean = false,
    val pairingStep: Int = 1,
    val serverUrl: String = "",
    val guardId: String = "",
    val pairingCode: String = "",
    val pairingName: String = "",
    /** Null when they could not be read */
    val rooms: List<GuardUiRoom>? = null,
    val pairingRoom: Int? = null,
    /** Whether footage would be deleted, because another address or id makes this phone another camera */
    val dropsFootage: Boolean = false,
    val formError: String = "",
    val formBusy: Boolean = false,
    val appVersion: String = "",
    val androidVersion: String = "",
    val battery: String = "",
    val cameraAllowed: Boolean = true,
    val microphoneAllowed: Boolean = true,
    /** Null on phones that need no setting to record again after a restart */
    val missingForRestart: List<RestartSetting>? = null,
    val updateStatus: GuardUiUpdateStatus = GuardUiUpdateStatus.IDLE,
    val updateVersion: String = "",
    val updateNotes: String = "",
    val lockMode: GuardUiLockMode = GuardUiLockMode.NONE,
    val lockValue: String = "",
    val lockConfirmValue: String = "",
    val lockError: String = "",
    val lockBusy: Boolean = false,
    /** Whether a fingerprint opens the lock too, or null when this phone cannot do it */
    val fingerprint: Boolean? = null,
    val window: GuardUiWindow? = null,
    val message: String = "",
    val messageIsAlert: Boolean = false,
)

/** What can be pressed. The activity does it and answers with a new [GuardUiState]. */
data class GuardUiCallbacks(
    val onNavigate: (GuardUiScreen) -> Unit = {},
    val onPauseResume: () -> Unit = {},
    val onStopService: () -> Unit = {},
    val onOpenRestartSetting: (RestartSetting) -> Unit = {},
    val onAudioChanged: (Boolean) -> Unit = {},
    val onSensitivityChanged: (MotionSensitivity) -> Unit = {},
    val onResolutionChanged: (VideoResolution) -> Unit = {},
    val onThemeChanged: (GuardTheme) -> Unit = {},
    val onServerUrlChanged: (String) -> Unit = {},
    val onGuardIdChanged: (String) -> Unit = {},
    val onPairingCodeChanged: (String) -> Unit = {},
    val onPairingNameChanged: (String) -> Unit = {},
    val onPairingRoomChanged: (Int?) -> Unit = {},
    /** The main button of the setup, in each of its steps */
    val onPair: () -> Unit = {},
    val onSetupBack: () -> Unit = {},
    val onChangeNameAndRoom: () -> Unit = {},
    val onCheckUpdates: () -> Unit = {},
    val onInstallUpdate: () -> Unit = {},
    val onLockValueChanged: (String) -> Unit = {},
    val onLockConfirmChanged: (String) -> Unit = {},
    val onLockSubmit: () -> Unit = {},
    val onForgotPassword: () -> Unit = {},
    /** Opens the lock with a fingerprint */
    val onFingerprint: () -> Unit = {},
    val onFingerprintChanged: (Boolean) -> Unit = {},
    /** The main button of the open window */
    val onWindowConfirmed: () -> Unit = {},
    val onWindowClosed: () -> Unit = {},
    val onMessageClosed: () -> Unit = {},
)

/** The whole app. [previewView] belongs to the activity and is only shown here. */
@Composable
fun GuardUi(state: GuardUiState, callbacks: GuardUiCallbacks = GuardUiCallbacks(), previewView: TextureView? = null) {
    val colors = if (state.dark) Palette.DARK else Palette.LIGHT
    // Only what Material itself still draws, such as the touch of a finger
    val scheme = if (state.dark) darkColorScheme(primary = colors.accent, surface = colors.surface, onSurface = colors.text)
    else lightColorScheme(primary = colors.accent, surface = colors.surface, onSurface = colors.text)
    MaterialTheme(colorScheme = scheme) {
        CompositionLocalProvider(LocalPalette provides colors) {
            Box(Modifier.fillMaxSize().background(colors.bg)) {
                // Nothing of the app exists behind the lock, neither for a finger nor for a screen reader
                if (state.lockMode == GuardUiLockMode.NONE) Places(state, callbacks, previewView) else Lock(state, callbacks)
                OpenWindow(state, callbacks)
            }
        }
    }
}

@Composable
private fun isWide(): Boolean = LocalConfiguration.current.run { screenWidthDp >= 900 || (screenWidthDp >= 640 && screenWidthDp > screenHeightDp) }

/** Wider with large letters, so that the names fit. */
@Composable
private fun railWidth(): Dp = maxOf(Sizes.rail, with(LocalDensity.current) { Sizes.small.toDp() } * 4.4f)

@Composable
private fun Places(state: GuardUiState, callbacks: GuardUiCallbacks, previewView: TextureView?) {
    val colors = LocalPalette.current
    val wide = isWide()
    val rail = railWidth()
    val typing = WindowInsets.ime.getBottom(LocalDensity.current) > 0
    BackHandler(state.screen == GuardUiScreen.SETUP && state.pairingStep > 1, callbacks.onSetupBack)
    BackHandler(state.screen == GuardUiScreen.DEVICE || (state.screen == GuardUiScreen.SETUP && state.pairingStep == 1 && state.paired)) {
        callbacks.onNavigate(GuardUiScreen.GUARD)
    }
    // Above the bar of Android and the keyboard
    val edges = WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom)
    Column(Modifier.fillMaxSize().windowInsetsPadding(edges).padding(start = if (wide) rail else 0.dp)) {
        TopBar(state)
        // The height below the bar, which limits the picture
        BoxWithConstraints(Modifier.weight(1f).fillMaxWidth()) {
            val room = maxHeight
            // The bar floats over the end of the page, so the page ends above it
            val end = if (wide || typing) Sizes.gap else Sizes.menu + Sizes.menuEdge * 2
            when (state.screen) {
                GuardUiScreen.GUARD -> CameraScreen(state, callbacks, previewView, wide, room, end)
                GuardUiScreen.SETUP -> Page(end) { SetupScreen(state, callbacks) }
                GuardUiScreen.DEVICE -> Page(end) { DeviceScreen(state, callbacks) }
            }
        }
    }
    val places = listOf(
        Place("Camera", Sign.CAMERA, state.screen == GuardUiScreen.GUARD) { callbacks.onNavigate(GuardUiScreen.GUARD) },
        Place("Setup", Sign.SERVER, state.screen == GuardUiScreen.SETUP) { callbacks.onNavigate(GuardUiScreen.SETUP) },
        Place(
            "Device", Sign.PHONE, state.screen == GuardUiScreen.DEVICE,
            waits = state.updateStatus == GuardUiUpdateStatus.AVAILABLE || !state.missingForRestart.isNullOrEmpty(),
        ) { callbacks.onNavigate(GuardUiScreen.DEVICE) },
    )
    Box(Modifier.fillMaxSize().windowInsetsPadding(edges)) {
        if (wide) {
            Menu(true, places, Modifier.width(rail).fillMaxHeight().background(colors.surface).windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top)))
        } else if (!typing) {
            Box(
                Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(Brush.verticalGradient(0f to Color.Transparent, .62f to colors.bg))
                    .padding(start = 16.dp, end = 16.dp, top = 26.dp, bottom = Sizes.menuEdge),
                contentAlignment = Alignment.Center,
            ) { Menu(false, places) }
        }
        if (state.message.isNotEmpty()) {
            Toast(
                state.message, state.messageIsAlert, callbacks.onMessageClosed,
                Modifier.align(Alignment.BottomCenter).padding(bottom = if (wide || typing) 16.dp else Sizes.menu + Sizes.menuEdge + 16.dp),
            )
        }
    }
}

@Composable
private fun TopBar(state: GuardUiState) {
    val colors = LocalPalette.current
    Column(Modifier.fillMaxWidth().background(colors.surface).windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top))) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = Sizes.bar).padding(horizontal = Sizes.inset),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            val title = when (state.screen) {
                GuardUiScreen.GUARD -> stateOf(state)
                GuardUiScreen.SETUP -> "Setup" to null
                GuardUiScreen.DEVICE -> "Device" to null
            }
            title.second?.let { Box(Modifier.size(10.dp).clip(CircleShape).background(it.color())) }
            Label(title.first, Modifier.semantics { heading() }, size = Sizes.headline)
        }
        Line(colors.line)
    }
}

/** The state of the camera is the title of its page. */
private fun stateOf(state: GuardUiState): Pair<String, Tone> = when (state.status) {
    GuardUiStatus.RECORDING -> "Recording" to if (state.server == GuardUiServer.SILENT) Tone.WAITS else Tone.GOOD
    GuardUiStatus.PAUSED_BY_OWNER, GuardUiStatus.PAUSED_IN_VIEWER -> "Paused" to Tone.QUIET
    GuardUiStatus.PAUSED_BY_BATTERY -> "Battery low" to Tone.WAITS
    GuardUiStatus.CAMERA_BLOCKED, GuardUiStatus.PHONE_FULL -> "Not recording" to Tone.ALERT
    GuardUiStatus.STOPPED -> "Stopped" to Tone.QUIET
    GuardUiStatus.STARTING -> "Starting" to Tone.QUIET
}

private fun warningOf(state: GuardUiState): Pair<String, Tone>? = when {
    state.status == GuardUiStatus.CAMERA_BLOCKED -> "Another app uses the camera, or Android does not allow it. The Guard keeps trying." to Tone.ALERT
    state.status == GuardUiStatus.PHONE_FULL -> "This phone is full. Recording goes on when there is room again." to Tone.ALERT
    state.status == GuardUiStatus.PAUSED_BY_BATTERY -> "Recording goes on at 20% or on the charger. Footage is still sent." to Tone.WAITS
    state.status == GuardUiStatus.PAUSED_IN_VIEWER -> "Paused in the viewer. It can only be resumed there." to Tone.WAITS
    state.status == GuardUiStatus.RECORDING && state.server == GuardUiServer.SILENT -> "The server does not answer. Footage waits on this phone." to Tone.WAITS
    else -> null
}

@Composable
private fun Page(end: Dp, content: @Composable ColumnScope.() -> Unit) {
    Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), contentAlignment = Alignment.TopCenter) {
        Column(
            Modifier.enters().widthIn(max = 560.dp).fillMaxWidth().padding(start = Sizes.gap, end = Sizes.gap, top = Sizes.gap, bottom = end),
            verticalArrangement = Arrangement.spacedBy(Sizes.gap),
        ) { content() }
    }
}

@Composable
private fun CameraScreen(state: GuardUiState, callbacks: GuardUiCallbacks, previewView: TextureView?, wide: Boolean, room: Dp, end: Dp) {
    val scroll = rememberScrollState()
    // Both arrangements use this one layout with the same three children, so the preview view
    // is never taken out of the window when the phone turns and its stream stays alive
    Layout(
        content = {
            Column { warningOf(state)?.let { (text, tone) -> Warning(text, tone); Spacer(Modifier.height(Sizes.gap)) } }
            Picture(state, previewView)
            Column(Modifier.enters(), verticalArrangement = Arrangement.spacedBy(Sizes.gap)) {
                MainAction(state, callbacks)
                MotionPanel(state, callbacks)
                CameraPanel(state, callbacks)
                ServerPanel(state)
            }
        },
        modifier = Modifier.fillMaxSize().verticalScroll(scroll).padding(start = Sizes.gap, end = Sizes.gap, top = Sizes.gap, bottom = end),
    ) { measurables, constraints ->
        val gap = Sizes.gap.roundToPx()
        val width = constraints.maxWidth
        val side = if (wide) minOf(((width - gap) * .45f).toInt(), 380.dp.roundToPx()) else width
        val warning = measurables[0].measure(Constraints.fixedWidth(side))
        // On a narrow screen, the button and the menu below the picture stay in view
        val taken = if (wide) gap * 2 else gap * 2 + warning.height + (Sizes.control + end).roundToPx()
        val pictureWidth = if (wide) width - gap - side else width
        val picture = measurables[1].measure(
            Constraints(pictureWidth, pictureWidth, 0, (room.roundToPx() - taken).coerceAtLeast(170.dp.roundToPx())),
        )
        val rest = measurables[2].measure(Constraints.fixedWidth(side))
        if (wide) {
            layout(width, maxOf(warning.height + rest.height, picture.height)) {
                // The picture stays while the column beside it is scrolled
                picture.place(0, scroll.value)
                warning.place(width - side, 0)
                rest.place(width - side, warning.height)
            }
        } else {
            layout(width, warning.height + picture.height + gap + rest.height) {
                warning.place(0, 0)
                picture.place(0, warning.height)
                rest.place(0, warning.height + picture.height + gap)
            }
        }
    }
}

@Composable
private fun Picture(state: GuardUiState, previewView: TextureView?) {
    val colors = LocalPalette.current
    val shape = RoundedCornerShape(Sizes.corner)
    Column(Modifier.fillMaxWidth().clip(shape).background(colors.surface).border(1.dp, colors.line, shape)) {
        Box(Modifier.weight(1f, fill = false).fillMaxWidth().background(Color.Black), contentAlignment = Alignment.Center) {
            Box(Modifier.frameShape(state.previewFrameWidth, state.previewFrameHeight), contentAlignment = Alignment.Center) {
                if (previewView != null) {
                    AndroidView(factory = { previewView }, modifier = Modifier.fillMaxSize().semantics { contentDescription = "Picture of the camera" })
                }
                // The last picture would look like a live one
                if (state.status != GuardUiStatus.RECORDING) {
                    Box(Modifier.fillMaxSize().background(Color.Black), contentAlignment = Alignment.Center) {
                        Icon(Sign.CAMERA, Palette.DARK.muted, 34.dp)
                    }
                }
            }
        }
        Line(colors.line)
        Apart(Modifier.heightIn(min = 48.dp).padding(horizontal = Sizes.inset, vertical = 6.dp)) {
            Label(state.cameraName, name = true)
            Label(state.roomName, color = colors.muted, weight = FontWeight.Normal, name = true)
        }
    }
}

/** Gives the content the frame's shape, as large as its place allows, and centres it. */
private fun Modifier.frameShape(frameWidth: Int, frameHeight: Int): Modifier =
    layout { measurable, constraints ->
        val fit = PreviewFit.fit(constraints.maxWidth, constraints.maxHeight, frameWidth, frameHeight)
        val placeable = measurable.measure(Constraints.fixed(fit.width, fit.height))
        layout(constraints.maxWidth, fit.height) { placeable.place(fit.left, 0) }
    }

@Composable
private fun MainAction(state: GuardUiState, callbacks: GuardUiCallbacks) {
    val label = when (state.status) {
        GuardUiStatus.STOPPED -> "Start recording"
        GuardUiStatus.PAUSED_BY_OWNER, GuardUiStatus.PAUSED_IN_VIEWER, GuardUiStatus.PAUSED_BY_BATTERY -> "Resume recording"
        else -> "Pause recording"
    }
    val possible = state.status !in listOf(GuardUiStatus.STARTING, GuardUiStatus.PAUSED_BY_BATTERY, GuardUiStatus.PAUSED_IN_VIEWER)
    Action(label, callbacks.onPauseResume, enabled = possible, main = state.status != GuardUiStatus.RECORDING)
}

@Composable
private fun MotionPanel(state: GuardUiState, callbacks: GuardUiCallbacks) {
    val threshold = state.sensitivity.changedFraction
    val counts = state.status == GuardUiStatus.RECORDING && !state.moving
    val score = if (counts) state.motionScore else 0.0
    val (word, tone) = when {
        state.status != GuardUiStatus.RECORDING -> "Off" to Tone.QUIET
        state.moving -> "Phone moves" to Tone.WAITS
        score >= threshold -> "Detected" to Tone.WAITS
        else -> "Quiet" to Tone.QUIET
    }
    Panel("Motion", word, tone) {
        Column(Modifier.fillMaxWidth().padding(start = Sizes.inset, end = Sizes.inset, top = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Meter(score, threshold)
            Apart {
                Label("Now ${percent(score)}", size = Sizes.small, color = LocalPalette.current.muted, weight = FontWeight.Normal)
                Label("Counts from ${percent(threshold)}", size = Sizes.small, color = LocalPalette.current.muted, weight = FontWeight.Normal)
            }
        }
        Choice("Sensitivity", MotionSensitivity.values().map { it to it.label }, state.sensitivity, callbacks.onSensitivityChanged)
    }
}

private fun percent(share: Double): String = String.format(Locale.US, "%.1f%%", share * 100)

@Composable
private fun CameraPanel(state: GuardUiState, callbacks: GuardUiCallbacks) {
    Panel("Camera") {
        Choice("Size", VideoResolution.values().map { it to it.label }, state.resolution, callbacks.onResolutionChanged)
        if (state.actualResolution != null && state.actualResolution != state.resolution) {
            Line()
            Note("This phone refused ${state.resolution.label} and records ${state.actualResolution.label}.", Tone.WAITS)
        }
        Line()
        Toggle("Live audio", state.audioEnabled, state.serviceRunning, callbacks.onAudioChanged)
    }
}

@Composable
private fun ServerPanel(state: GuardUiState) {
    val (word, tone) = when (state.server) {
        GuardUiServer.CONNECTED -> "Connected" to Tone.GOOD
        GuardUiServer.SILENT -> "No answer" to Tone.WAITS
        GuardUiServer.UNKNOWN -> "" to Tone.QUIET
    }
    Panel("Server", word, tone) {
        Fact("Last contact", state.lastContact.ifEmpty { "None yet" })
        Line()
        Fact("Waiting to be sent", if (state.waitingToSend == 1) "1 clip" else "${state.waitingToSend} clips")
    }
}

@Composable
private fun ColumnScope.SetupScreen(state: GuardUiState, callbacks: GuardUiCallbacks) {
    val step = state.pairingStep.coerceIn(1, 3)
    if (step == 1 && state.removed) {
        Warning("This phone was removed at home. Footage that was not sent waits here, and is sent after you pair it again with the same address and id.", Tone.WAITS)
    }
    if (step == 1 && state.paired) {
        Panel("This camera", "Paired", Tone.GOOD) {
            Fact("Name", state.cameraName, isName = true)
            Line()
            Fact("Room", state.roomName.ifEmpty { "None" }, isName = true)
            Line()
            Item("Change name or room", callbacks.onChangeNameAndRoom)
        }
    }
    val title = when (step) {
        1 -> if (state.paired) "Pair again" else "Pair this phone"
        2 -> "Name"
        else -> "Room"
    }
    Panel(title, if (step == 1 && state.paired) "" else "$step of 3") {
        when (step) {
            1 -> {
                if (!state.paired) Note("Create a code in the viewer: Settings, Cameras, Pair a phone.")
                Field("Server", state.serverUrl, callbacks.onServerUrlChanged, "http://192.168.1.50:8000", KeyboardType.Uri)
                Field("Guard id", state.guardId, callbacks.onGuardIdChanged, "guard-1")
                Field("Pairing code", state.pairingCode, callbacks.onPairingCodeChanged, keyboard = KeyboardType.Number, code = true, onSend = callbacks.onPair)
                if (state.dropsFootage) Note("This makes the phone another camera. Footage that was not sent yet is deleted.", Tone.WAITS)
            }
            2 -> Field("Camera name", state.pairingName, callbacks.onPairingNameChanged, "Kitchen window", onSend = callbacks.onPair)
            else -> state.rooms?.let { rooms ->
                Column(Modifier.selectableGroup()) {
                    rooms.forEachIndexed { index, room ->
                        if (index > 0) Line()
                        Pick(room.name, room.id == state.pairingRoom) { callbacks.onPairingRoomChanged(room.id) }
                    }
                }
                Line()
            } ?: Note("The rooms could not be loaded, so the camera keeps its room.")
        }
        if (state.formError.isNotEmpty()) Note(state.formError, Tone.ALERT)
        Foot { Action(if (step == 3) "Save" else "Continue", callbacks.onPair, busy = state.formBusy) }
        if (step > 1) {
            Line()
            Item("Back", callbacks.onSetupBack, sign = Sign.LEFT, arrow = false)
        }
    }
}

@Composable
private fun ColumnScope.DeviceScreen(state: GuardUiState, callbacks: GuardUiCallbacks) {
    state.missingForRestart?.let { missing ->
        Panel("After a restart", if (missing.isEmpty()) "Records again" else "Needs you", if (missing.isEmpty()) Tone.GOOD else Tone.WAITS) {
            if (missing.isEmpty()) {
                Note("OnlyGuarder opens itself when the phone restarts.")
            } else {
                Note("To open itself and record again, OnlyGuarder needs:")
                missing.forEach { Line(); Item(it.label, { callbacks.onOpenRestartSetting(it) }) }
            }
        }
    }
    UpdatePanel(state, callbacks)
    Panel("Phone") {
        // Known only while the Guard runs
        if (state.battery.isNotEmpty()) { Fact("Battery", state.battery); Line() }
        Fact("Camera", if (state.cameraAllowed) "Allowed" else "Not allowed", if (state.cameraAllowed) Tone.PLAIN else Tone.ALERT)
        Line()
        Fact("Microphone", if (state.microphoneAllowed) "Allowed" else "Not allowed", if (state.microphoneAllowed) Tone.PLAIN else Tone.ALERT)
        Line()
        Fact("Android", state.androidVersion)
    }
    state.fingerprint?.let { on ->
        Panel("Lock") { Toggle("Fingerprint", on, true, callbacks.onFingerprintChanged) }
    }
    Panel("Theme") { ThemeChoice(state.theme, callbacks.onThemeChanged) }
    Panel("Recording", if (state.serviceRunning) "Runs" else "Stopped", if (state.serviceRunning) Tone.GOOD else Tone.QUIET) {
        if (state.serviceRunning) Item("Stop the Guard", callbacks.onStopService, Tone.ALERT)
        else Item("Start the Guard", callbacks.onStopService)
    }
}

@Composable
private fun UpdatePanel(state: GuardUiState, callbacks: GuardUiCallbacks) {
    val (word, tone) = when (state.updateStatus) {
        GuardUiUpdateStatus.CURRENT -> "Up to date" to Tone.GOOD
        GuardUiUpdateStatus.AVAILABLE -> "New version" to Tone.WAITS
        else -> "" to Tone.QUIET
    }
    Panel("App", word, tone) {
        Fact("Version", state.appVersion)
        Line()
        if (state.updateStatus == GuardUiUpdateStatus.AVAILABLE) {
            Fact("New", state.updateVersion, Tone.WAITS)
            if (state.updateNotes.isNotEmpty()) { Line(); Note(state.updateNotes) }
            Foot { Action("Install", callbacks.onInstallUpdate) }
        } else {
            if (state.updateStatus == GuardUiUpdateStatus.FAILED) Note("GitHub does not answer. Check the connection.", Tone.ALERT)
            Foot { Action("Find updates", callbacks.onCheckUpdates, main = false, busy = state.updateStatus == GuardUiUpdateStatus.CHECKING) }
        }
    }
}

/** The three themes as small pictures of a page. */
@Composable
private fun ThemeChoice(chosen: GuardTheme, onChoose: (GuardTheme) -> Unit) {
    // Their names do not fit beside each other in very large letters
    if (LocalDensity.current.fontScale > 1.4f) return Choice(null, GuardTheme.values().map { it to it.label }, chosen, onChoose)
    val colors = LocalPalette.current
    val shape = RoundedCornerShape(11.dp)
    Row(Modifier.fillMaxWidth().padding(12.dp).selectableGroup(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        GuardTheme.values().forEach { theme ->
            val on = theme == chosen
            Column(
                Modifier.weight(1f).clip(shape).border(if (on) 2.dp else 1.dp, if (on) colors.accent else colors.line, shape)
                    .selectable(on, role = Role.RadioButton) { onChoose(theme) }.padding(7.dp),
                horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                val dark = Palette.DARK.bg
                val light = Palette.LIGHT.bg
                val page = when (theme) {
                    GuardTheme.SYSTEM -> Brush.linearGradient(.5f to light, .505f to dark)
                    GuardTheme.LIGHT -> Brush.linearGradient(listOf(light, light))
                    GuardTheme.DARK -> Brush.linearGradient(listOf(dark, dark))
                }
                val part = when (theme) {
                    GuardTheme.SYSTEM -> Color(0xFF7D8A84)
                    GuardTheme.LIGHT -> Color(0xFFA9B6AF)
                    GuardTheme.DARK -> Color(0xFF4A534F)
                }
                Column(
                    Modifier.fillMaxWidth().aspectRatio(120f / 74f).clip(RoundedCornerShape(6.dp)).background(page).padding(7.dp),
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    Box(Modifier.weight(2f).fillMaxWidth().clip(RoundedCornerShape(4.dp)).background(part))
                    Box(Modifier.weight(1f).fillMaxWidth().clip(RoundedCornerShape(4.dp)).background(part.copy(alpha = .6f)))
                }
                Label(theme.label, color = if (on) colors.text else colors.muted)
            }
        }
    }
}

/** The same form as the login of the viewer: the sign, and below it one box with one main button. */
@Composable
private fun Lock(state: GuardUiState, callbacks: GuardUiCallbacks) {
    val colors = LocalPalette.current
    val isNew = state.lockMode == GuardUiLockMode.SET_PASSWORD
    BoxWithConstraints(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing)) {
        val room = maxHeight
        Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), contentAlignment = Alignment.Center) {
            Column(
                Modifier.enters().heightIn(min = room).widthIn(max = 424.dp).fillMaxWidth().padding(Sizes.gap),
                verticalArrangement = Arrangement.spacedBy(20.dp, Alignment.CenterVertically),
            ) {
                Row(
                    Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp, Alignment.CenterHorizontally),
                ) {
                    Icon(Sign.SHIELD, colors.accentInk, 34.dp, colors.wash)
                    Label("OnlyGuarder", Modifier.semantics { heading() }, size = Sizes.headline, weight = FontWeight.Bold)
                }
                Panel(if (isNew) "Protect this app" else "Locked") {
                    if (isNew) Note("The app asks for this password each time it is opened.")
                    else if (state.status == GuardUiStatus.RECORDING) Note("Recording goes on.")
                    Field(
                        if (isNew) "New password" else "Password", state.lockValue, callbacks.onLockValueChanged, if (isNew) "At least 8 characters" else "",
                        secret = true, wrong = state.lockError.isNotEmpty(), onSend = if (isNew) null else callbacks.onLockSubmit,
                    )
                    if (isNew) {
                        Field("Again", state.lockConfirmValue, callbacks.onLockConfirmChanged, secret = true, wrong = state.lockError.isNotEmpty(), onSend = callbacks.onLockSubmit)
                    }
                    if (state.lockError.isNotEmpty()) Note(state.lockError, Tone.ALERT)
                    Foot(top = if (state.lockError.isEmpty()) 14.dp else 0.dp) { Action(if (isNew) "Set password" else "Unlock", callbacks.onLockSubmit, busy = state.lockBusy) }
                    if (!isNew) {
                        if (state.fingerprint == true) {
                            Line()
                            Item("Use your fingerprint", callbacks.onFingerprint, sign = Sign.FINGER, arrow = false)
                        }
                        Line()
                        Item("I forgot the password", callbacks.onForgotPassword)
                    }
                }
            }
        }
    }
}

@Composable
private fun OpenWindow(state: GuardUiState, callbacks: GuardUiCallbacks) {
    val window = state.window ?: return
    // Behind the lock, only the help for a lost password may open
    if (state.lockMode != GuardUiLockMode.NONE && window !is GuardUiWindow.ForgotPassword) return
    val wide = isWide()
    when (window) {
        GuardUiWindow.StopService -> Sheet("Stop the Guard?", wide, callbacks.onWindowClosed) {
            Note("Nothing is recorded or sent until you start it again, also after a restart of the phone.")
            Foot(top = 0.dp) { Action("Stop", callbacks.onWindowConfirmed, danger = true) }
        }
        GuardUiWindow.ForgotPassword -> Sheet("Lost password", wide, callbacks.onWindowClosed) {
            Note("Nobody can read it. Clear the data of OnlyGuarder in the settings of Android, and pair this phone again.")
            Note("Footage that was not sent yet is lost with it.", Tone.WAITS)
        }
        is GuardUiWindow.Update -> Sheet("New version", wide, callbacks.onWindowClosed) {
            Fact("Version", window.version)
            if (window.notes.isNotEmpty()) { Line(); Note(window.notes) }
            Foot { Action("Install", callbacks.onWindowConfirmed) }
        }
        is GuardUiWindow.UpdateProblem -> Sheet("The update failed", wide, callbacks.onWindowClosed) {
            Note(window.text)
            Foot(top = 0.dp) { Action("Open GitHub", callbacks.onWindowConfirmed) }
        }
    }
}
