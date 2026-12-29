package dev.onlyguarder.guard

import android.view.TextureView
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.layout
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView

/** Destinations rendered by [GuardUi]. Navigation remains owned by the hosting Activity. */
enum class GuardUiScreen { GUARD, SETUP, DEVICE }

/** Runtime status shown on the Guard destination. */
enum class GuardUiStatus {
    RECORDING_CONNECTED,
    RECORDING_UNREACHABLE,
    PAUSED_BY_OWNER,
    PAUSED_IN_VIEWER,
    PAUSED_BY_BATTERY,
    CAMERA_BLOCKED,
    MOVING,
    STOPPED,
    STARTING,
}

/** Update check state shown on the Device destination. */
enum class GuardUiUpdateStatus { IDLE, CHECKING, CURRENT, AVAILABLE, FAILED }

/** Lock overlay mode. The host owns authentication, persistence, and lock timing. */
enum class GuardUiLockMode { NONE, LOCKED, SET_PASSWORD }

/**
 * Immutable presentation model for the Guard Compose surface.
 *
 * Text values are safe-to-display UI copy. Do not pass credentials or device tokens through
 * [statusDetail], [updateDetail], or other status strings. The host owns persistence and service
 * state; this object only tells the UI what to render.
 */
data class GuardUiState(
    val screen: GuardUiScreen = GuardUiScreen.GUARD,
    val status: GuardUiStatus = GuardUiStatus.STOPPED,
    val statusDetail: String = "Ready to start.",
    val cameraName: String = "Unnamed camera",
    val roomName: String = "Room not set",
    val serverConnected: Boolean = false,
    val lastContact: String = "Not available",
    val motionScore: Double = 0.0,
    val motionThreshold: Double = 0.0,
    val sensitivity: String = "Normal",
    val sensitivityChoices: List<String> = listOf("Low", "Normal", "High"),
    val resolution: String = "Default",
    val resolutionChoices: List<String> = listOf("Low", "Default", "High"),
    val actualResolution: String = "Not available",
    val audioEnabled: Boolean = false,
    val serverUrl: String = "",
    val guardId: String = "",
    val pairingCode: String = "",
    val pairingName: String = "",
    val pairingRoom: String = "",
    val roomChoices: List<String> = emptyList(),
    val pairingStep: Int = 1,
    val setupMessage: String = "",
    val setupError: Boolean = false,
    val appVersion: String = "",
    val androidVersion: String = "",
    val batterySummary: String = "Not available",
    val permissionSummary: String = "Not available",
    val cameraPermission: String = "Not available",
    val microphonePermission: String = "Not available",
    val serviceRunning: Boolean = false,
    // Null on phones that need no setting to record again after a restart
    val missingForRestart: List<RestartSetting>? = null,
    val previewFrameWidth: Int = 16,
    val previewFrameHeight: Int = 9,
    val updateStatus: GuardUiUpdateStatus = GuardUiUpdateStatus.IDLE,
    val updateDetail: String = "",
    val lockMode: GuardUiLockMode = GuardUiLockMode.NONE,
    val lockValue: String = "",
    val lockConfirmValue: String = "",
    val lockError: String = "",
    val previewLabel: String = "Preview is local",
)

/**
 * User intents emitted by [GuardUi]. Implement these in the Activity/ViewModel and report the
 * resulting state back through [GuardUiState]. No callback starts or stops services automatically.
 */
data class GuardUiCallbacks(
    val onNavigate: (GuardUiScreen) -> Unit = {},
    val onPauseResume: () -> Unit = {},
    val onStopService: () -> Unit = {},
    val onOpenRestartSetting: (RestartSetting) -> Unit = {},
    val onAudioChanged: (Boolean) -> Unit = {},
    val onSensitivityChanged: (String) -> Unit = {},
    val onResolutionChanged: (String) -> Unit = {},
    val onServerUrlChanged: (String) -> Unit = {},
    val onGuardIdChanged: (String) -> Unit = {},
    val onPairingCodeChanged: (String) -> Unit = {},
    val onPairingNameChanged: (String) -> Unit = {},
    val onPairingRoomChanged: (String) -> Unit = {},
    val onPair: () -> Unit = {},
    val onSaveIdentity: () -> Unit = {},
    val onCheckUpdates: () -> Unit = {},
    val onLockValueChanged: (String) -> Unit = {},
    val onLockConfirmChanged: (String) -> Unit = {},
    val onLockSubmit: () -> Unit = {},
    val onUnlock: () -> Unit = {},
    val onInstallUpdate: () -> Unit = {},
)

/**
 * Reusable, stateless Material 3 presentation layer. Pass the Activity-owned TextureView as
 * [previewView]; this composable only attaches it to the visible preview slot.
 */
@Composable
fun GuardUi(
    state: GuardUiState,
    callbacks: GuardUiCallbacks = GuardUiCallbacks(),
    previewView: TextureView? = null,
    modifier: Modifier = Modifier,
) {
    val colors = remember {
        darkColorScheme(
            primary = Color(0xFF9CD6C2),
            onPrimary = Color(0xFF09241D),
            secondary = Color(0xFFB7C9FF),
            onSecondary = Color(0xFF172747),
            tertiary = Color(0xFFF3C775),
            background = Color(0xFF0D1211),
            surface = Color(0xFF141C19),
            surfaceVariant = Color(0xFF202B27),
            onSurface = Color(0xFFE5EEE9),
            onSurfaceVariant = Color(0xFFB9C9C1),
            error = Color(0xFFFFB4AB),
        )
    }
    MaterialTheme(colorScheme = colors) {
        Box(modifier.fillMaxSize()) {
            Scaffold(
                modifier = Modifier.fillMaxSize(),
                containerColor = MaterialTheme.colorScheme.background,
                bottomBar = {
                    NavigationBar(containerColor = MaterialTheme.colorScheme.surface) {
                        listOf(
                            GuardUiScreen.GUARD to "Guard",
                            GuardUiScreen.SETUP to "Camera setup",
                            GuardUiScreen.DEVICE to "Device",
                        ).forEach { (screen, label) ->
                            NavigationBarItem(
                                selected = state.screen == screen,
                                onClick = { callbacks.onNavigate(screen) },
                                icon = { Text(label.take(1), fontWeight = FontWeight.Bold) },
                                label = { Text(label) },
                                modifier = Modifier.height(64.dp),
                            )
                        }
                    }
                },
            ) { insets ->
                // The height between the status bar and the bottom navigation, which limits the preview
                BoxWithConstraints(Modifier.fillMaxSize().padding(insets)) {
                    val viewportHeight = maxHeight
                    Column(
                        Modifier
                            .fillMaxSize()
                            .windowInsetsPadding(WindowInsets.ime)
                            .verticalScroll(rememberScrollState())
                            .padding(horizontal = 20.dp, vertical = 18.dp),
                        verticalArrangement = Arrangement.spacedBy(16.dp),
                    ) {
                        Text(
                            when (state.screen) {
                                GuardUiScreen.GUARD -> "Guard"
                                GuardUiScreen.SETUP -> "Camera setup"
                                GuardUiScreen.DEVICE -> "Device"
                            },
                            style = MaterialTheme.typography.headlineMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                        when (state.screen) {
                            GuardUiScreen.GUARD -> GuardHome(state, callbacks, previewView, viewportHeight)
                            GuardUiScreen.SETUP -> SetupScreen(state, callbacks)
                            GuardUiScreen.DEVICE -> DeviceScreen(state, callbacks)
                        }
                    }
                }
            }
            if (state.lockMode != GuardUiLockMode.NONE) {
                LockSurface(state, callbacks)
            }
        }
    }
}

@Composable
private fun GuardHome(state: GuardUiState, callbacks: GuardUiCallbacks, previewView: TextureView?, viewportHeight: Dp) {
    val wide = androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp >= 720
    val status = statusCopy(state.status)
    // Room for the card around the picture and, side by side, for the camera name below the card
    val previewMaxHeight = (viewportHeight - if (wide) 104.dp else 68.dp).coerceAtLeast(96.dp)
    // Both arrangements use this one layout with the same three children, so the preview view
    // is never taken out of the window when the phone turns and its stream stays alive
    Layout(
        content = {
            Column { StateCard(state, status.first, status.second) }
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                PreviewCard(previewView, state.previewLabel, state.previewFrameWidth, state.previewFrameHeight, previewMaxHeight)
                if (wide) Text("${state.cameraName} · ${state.roomName}", style = MaterialTheme.typography.titleMedium)
            }
            Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
                MotionCard(state)
                PrimaryGuardAction(state.status, callbacks)
                GuardControls(state, callbacks)
            }
        },
        modifier = Modifier.fillMaxWidth(),
    ) { measurables, constraints ->
        val gap = 14.dp.roundToPx()
        val columnGap = 16.dp.roundToPx()
        val width = constraints.maxWidth
        // Side by side, the preview column is a little wider than the column of cards and controls
        val cardsWidth = if (wide) ((width - columnGap) / 2.2f).toInt() else width
        val previewWidth = if (wide) width - columnGap - cardsWidth else width
        val top = measurables[0].measure(Constraints.fixedWidth(cardsWidth))
        val preview = measurables[1].measure(Constraints.fixedWidth(previewWidth))
        val rest = measurables[2].measure(Constraints.fixedWidth(cardsWidth))
        if (wide) {
            layout(width, maxOf(top.height + gap + rest.height, preview.height)) {
                top.place(0, 0)
                preview.place(cardsWidth + columnGap, 0)
                rest.place(0, top.height + gap)
            }
        } else {
            layout(width, top.height + preview.height + rest.height + 2 * gap) {
                top.place(0, 0)
                preview.place(0, top.height + gap)
                rest.place(0, top.height + gap + preview.height + gap)
            }
        }
    }
}

private fun statusCopy(status: GuardUiStatus): Pair<String, String> = when (status) {
    GuardUiStatus.RECORDING_CONNECTED -> "Recording · Connected" to "Recording locally and reaching the server."
    GuardUiStatus.RECORDING_UNREACHABLE -> "Recording · Server unreachable" to "Local recording continues while the app retries the server."
    GuardUiStatus.PAUSED_BY_OWNER -> "Paused by you" to "Capture is paused until you resume. Queued uploads continue."
    GuardUiStatus.PAUSED_IN_VIEWER -> "Paused in the viewer" to "An admin paused this camera. Resume it in the viewer. Queued uploads continue."
    GuardUiStatus.CAMERA_BLOCKED -> "Camera not available" to "Nothing is recorded now. Another app uses the camera, or Android does not allow it. The Guard keeps trying."
    GuardUiStatus.PAUSED_BY_BATTERY -> "Paused by battery policy" to "Recording resumes when charging or at 20% battery. Uploads continue while recording is paused."
    GuardUiStatus.MOVING -> "Phone moving" to "Motion scoring is paused temporarily while the phone is moved."
    GuardUiStatus.STOPPED -> "Stopped" to "Recording is stopped. Start when the camera is in place."
    GuardUiStatus.STARTING -> "Starting / reconnecting" to "Please wait while the Guard updates its state."
}

@Composable
private fun StateCard(state: GuardUiState, title: String, detail: String) {
    val healthy = state.status == GuardUiStatus.RECORDING_CONNECTED
    val warning = state.status == GuardUiStatus.RECORDING_UNREACHABLE || state.status == GuardUiStatus.PAUSED_BY_BATTERY ||
        state.status == GuardUiStatus.CAMERA_BLOCKED
    val marker = when {
        healthy -> Color(0xFF9CD6C2)
        warning -> Color(0xFFF3C775)
        else -> MaterialTheme.colorScheme.secondary
    }
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
        Row(Modifier.fillMaxWidth().padding(18.dp), verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            Surface(shape = CircleShape, color = marker, modifier = Modifier.size(16.dp).semantics { contentDescription = title }) {}
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Text(title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                Text(detail, style = MaterialTheme.typography.bodyLarge)
                if (state.statusDetail.isNotBlank()) Text(state.statusDetail, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("Server: ${if (state.serverConnected) "Connected" else "Unreachable"} · Last contact: ${state.lastContact}", style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun PreviewCard(previewView: TextureView?, label: String, frameWidth: Int, frameHeight: Int, maxHeight: Dp) {
    Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF060908)), shape = RoundedCornerShape(20.dp)) {
        Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Box(Modifier.frameShape(frameWidth, frameHeight, maxHeight), contentAlignment = Alignment.Center) {
                if (previewView != null) {
                    AndroidView(
                        factory = { previewView },
                        modifier = Modifier.fillMaxSize().semantics { contentDescription = "Local camera preview" },
                    )
                } else {
                    Text("Camera preview unavailable", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            Text(label, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** Gives the content the frame's shape, as large as the width and the height limit allow, and centres it. */
private fun Modifier.frameShape(frameWidth: Int, frameHeight: Int, maxHeight: Dp): Modifier =
    layout { measurable, constraints ->
        val fit = PreviewFit.fit(constraints.maxWidth, maxHeight.roundToPx(), frameWidth, frameHeight)
        val placeable = measurable.measure(Constraints.fixed(fit.width, fit.height))
        layout(constraints.maxWidth, fit.height) { placeable.place(fit.left, 0) }
    }

@Composable
private fun MotionCard(state: GuardUiState) {
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("Motion detector", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Text("Score ${"%.1f".format(java.util.Locale.US, state.motionScore)} · threshold ${"%.1f".format(java.util.Locale.US, state.motionThreshold)}", style = MaterialTheme.typography.bodyLarge)
            Text("Detector signal, not a count of people.", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun PrimaryGuardAction(status: GuardUiStatus, callbacks: GuardUiCallbacks) {
    val stopped = status == GuardUiStatus.STOPPED
    val batteryPaused = status == GuardUiStatus.PAUSED_BY_BATTERY
    val viewerPaused = status == GuardUiStatus.PAUSED_IN_VIEWER
    Button(
        onClick = callbacks.onPauseResume,
        enabled = status != GuardUiStatus.STARTING && !batteryPaused && !viewerPaused,
        modifier = Modifier.fillMaxWidth().height(56.dp),
        shape = RoundedCornerShape(16.dp),
    ) { Text(when {
        batteryPaused -> "Waiting for charge or 20%"
        viewerPaused -> "Resume in the viewer"
        stopped -> "Start recording"
        status == GuardUiStatus.PAUSED_BY_OWNER -> "Resume recording"
        else -> "Pause recording"
    }) }
}

@Composable
private fun GuardControls(state: GuardUiState, callbacks: GuardUiCallbacks) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Camera settings", style = MaterialTheme.typography.titleMedium)
        Text("Sensitivity", style = MaterialTheme.typography.labelLarge)
        ChoiceGroup(state.sensitivityChoices, state.sensitivity, callbacks.onSensitivityChanged)
        Text("Recording size", style = MaterialTheme.typography.labelLarge)
        ChoiceGroup(state.resolutionChoices, state.resolution, callbacks.onResolutionChanged)
        FilledTonalButton(onClick = { callbacks.onAudioChanged(!state.audioEnabled) }, modifier = Modifier.fillMaxWidth().height(52.dp)) {
            Text(if (state.audioEnabled) "Live audio: On" else "Live audio: Off")
        }
    }
}

@Composable
private fun ChoiceGroup(options: List<String>, selected: String, onSelected: (String) -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
        options.forEach { option ->
            if (option == selected) {
                FilledTonalButton(onClick = { onSelected(option) }, modifier = Modifier.weight(1f).height(50.dp)) { Text(option) }
            } else {
                OutlinedButton(onClick = { onSelected(option) }, modifier = Modifier.weight(1f).height(50.dp)) { Text(option) }
            }
        }
    }
}

@Composable
private fun SetupScreen(state: GuardUiState, callbacks: GuardUiCallbacks) {
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Pair your camera", style = MaterialTheme.typography.titleLarge)
            Text("Step ${state.pairingStep.coerceIn(1, 3)} of 3 · Connect, identify, place", color = MaterialTheme.colorScheme.onSurfaceVariant)
            InputField("Server address", state.serverUrl, callbacks.onServerUrlChanged, keyboard = KeyboardType.Uri)
            InputField("Guard ID", state.guardId, callbacks.onGuardIdChanged)
            InputField("Six-digit pairing code", state.pairingCode, callbacks.onPairingCodeChanged, keyboard = KeyboardType.Number)
            if (state.pairingStep >= 2) InputField("Camera name", state.pairingName, callbacks.onPairingNameChanged)
            if (state.pairingStep >= 3) {
                Text("Room", style = MaterialTheme.typography.labelLarge)
                if (state.roomChoices.isNotEmpty()) {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        state.roomChoices.forEach { room ->
                            if (room == state.pairingRoom) {
                                FilledTonalButton(onClick = { callbacks.onPairingRoomChanged(room) }, modifier = Modifier.fillMaxWidth().height(50.dp)) { Text(room) }
                            } else {
                                OutlinedButton(onClick = { callbacks.onPairingRoomChanged(room) }, modifier = Modifier.fillMaxWidth().height(50.dp)) { Text(room) }
                            }
                        }
                    }
                } else {
                    Text("The room list is unavailable. The camera will keep its current room.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            Text("LAN HTTP may be used on your trusted home network.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (state.setupMessage.isNotBlank()) {
                Text(state.setupMessage, color = if (state.setupError) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
            }
            Button(onClick = if (state.pairingStep < 3) callbacks.onPair else callbacks.onSaveIdentity, modifier = Modifier.fillMaxWidth().height(54.dp)) {
                Text(if (state.pairingStep < 3) "Continue" else "Save and finish")
            }
        }
    }
}

@Composable
private fun InputField(label: String, value: String, onChange: (String) -> Unit, keyboard: KeyboardType = KeyboardType.Text) {
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        label = { Text(label) },
        modifier = Modifier.fillMaxWidth(),
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = keyboard),
    )
}

@Composable
private fun DeviceScreen(state: GuardUiState, callbacks: GuardUiCallbacks) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        InfoCard("Device status", listOf("App version" to state.appVersion, "Android" to state.androidVersion, "Battery" to state.batterySummary, "Actual resolution" to state.actualResolution, "Last server contact" to state.lastContact), listOf("Camera" to state.cameraPermission, "Microphone" to state.microphonePermission))
        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
            Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Updates", style = MaterialTheme.typography.titleLarge)
                Text(updateCopy(state), style = MaterialTheme.typography.bodyLarge)
                if (state.updateDetail.isNotBlank()) Text(state.updateDetail, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = callbacks.onCheckUpdates, enabled = state.updateStatus != GuardUiUpdateStatus.CHECKING, modifier = Modifier.fillMaxWidth().height(52.dp)) {
                    Text(if (state.updateStatus == GuardUiUpdateStatus.CHECKING) "Checking…" else "Check for updates")
                }
                if (state.updateStatus == GuardUiUpdateStatus.AVAILABLE) {
                    FilledTonalButton(onClick = callbacks.onInstallUpdate, modifier = Modifier.fillMaxWidth().height(52.dp)) {
                        Text("Download and install")
                    }
                }
            }
        }
        if (state.missingForRestart != null) {
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
                Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("After a restart", style = MaterialTheme.typography.titleLarge)
                    if (state.missingForRestart.isEmpty()) {
                        Text("When the phone restarts, OnlyGuarder opens itself and records again.")
                    } else {
                        Text("When the phone restarts, it records only after OnlyGuarder was opened. To let the app open itself, allow these settings for it:")
                        state.missingForRestart.forEach { setting ->
                            Button(onClick = { callbacks.onOpenRestartSetting(setting) }, modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
                                Text(setting.label, textAlign = TextAlign.Center)
                            }
                        }
                    }
                }
            }
        }
        OutlinedButton(onClick = callbacks.onStopService, modifier = Modifier.fillMaxWidth().height(52.dp)) { Text(if (state.serviceRunning) "Stop service" else "Start service") }
        Text(if (state.serviceRunning) "Stopping ends recording and may leave the camera stopped after reboot." else "Starting resumes recording and uploads." , style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

private fun updateCopy(state: GuardUiState): String = when (state.updateStatus) {
    GuardUiUpdateStatus.IDLE -> "Check whether a newer version is available."
    GuardUiUpdateStatus.CHECKING -> "Checking for updates…"
    GuardUiUpdateStatus.CURRENT -> "This app is up to date."
    GuardUiUpdateStatus.AVAILABLE -> "An update is available. Review its version and release notes before downloading."
    GuardUiUpdateStatus.FAILED -> "Update check failed. Check the connection and retry."
}

@Composable
private fun InfoCard(title: String, rows: List<Pair<String, String>>, bullets: List<Pair<String, String>> = emptyList()) {
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title, style = MaterialTheme.typography.titleLarge)
            rows.forEach { (label, value) ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(value.ifBlank { "Not available" }, modifier = Modifier.weight(1f).padding(start = 16.dp), textAlign = TextAlign.End, fontWeight = FontWeight.Medium)
                }
            }
            if (bullets.isNotEmpty()) {
                Text("Permissions", color = MaterialTheme.colorScheme.onSurfaceVariant)
                bullets.forEach { (label, value) ->
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        Text("• $label: $value", modifier = Modifier.weight(1f), textAlign = TextAlign.End, fontWeight = FontWeight.Medium)
                    }
                }
            }
        }
    }
}

@Composable
private fun LockSurface(state: GuardUiState, callbacks: GuardUiCallbacks) {
    Surface(color = MaterialTheme.colorScheme.background, modifier = Modifier.fillMaxSize()) {
        Column(
            Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.ime).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Text(if (state.lockMode == GuardUiLockMode.SET_PASSWORD) "Set app password" else "Guard locked", style = MaterialTheme.typography.headlineMedium)
            Spacer(Modifier.height(8.dp))
            Text("Recording and uploads continue while the screen is locked.", color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(18.dp))
            OutlinedTextField(
                value = state.lockValue,
                onValueChange = callbacks.onLockValueChanged,
                label = { Text(if (state.lockMode == GuardUiLockMode.SET_PASSWORD) "Create password" else "Password") },
                visualTransformation = PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            if (state.lockMode == GuardUiLockMode.SET_PASSWORD) {
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(
                    value = state.lockConfirmValue,
                    onValueChange = callbacks.onLockConfirmChanged,
                    label = { Text("Confirm password") },
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            } else {
                Spacer(Modifier.height(8.dp))
                Text("If you forget the password, clear app data and pair this Guard again.", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (state.lockError.isNotBlank()) Text(state.lockError, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp))
            Spacer(Modifier.height(16.dp))
            Button(onClick = if (state.lockMode == GuardUiLockMode.SET_PASSWORD) callbacks.onLockSubmit else callbacks.onUnlock, modifier = Modifier.fillMaxWidth().height(56.dp)) {
                Text(if (state.lockMode == GuardUiLockMode.SET_PASSWORD) "Set password" else "Unlock")
            }
        }
    }
}
