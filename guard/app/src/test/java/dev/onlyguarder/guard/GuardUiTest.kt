package dev.onlyguarder.guard

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performImeAction
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.performTextInput
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** Presses every button of the screens and checks what the activity hears. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w393dp-h1700dp")
class GuardUiTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()

    private val heard = mutableListOf<String>()
    private var state by mutableStateOf(GuardUiState())

    @Before
    fun open() {
        val callbacks = GuardUiCallbacks(
            onNavigate = { heard += "go $it" }, onPauseResume = { heard += "pause" }, onStopService = { heard += "service" },
            onOpenRestartSetting = { heard += "open $it" }, onAudioChanged = { heard += "audio $it" },
            onSensitivityChanged = { heard += "sensitivity $it" }, onResolutionChanged = { heard += "size $it" }, onThemeChanged = { heard += "theme $it" },
            onServerUrlChanged = { heard += "url $it"; state = state.copy(serverUrl = it) },
            onGuardIdChanged = { heard += "id $it"; state = state.copy(guardId = it) },
            onPairingCodeChanged = { heard += "code $it"; state = state.copy(pairingCode = it) },
            onPairingNameChanged = { heard += "name $it" }, onPairingRoomChanged = { heard += "room $it" }, onPair = { heard += "pair" },
            onSetupBack = { heard += "back" }, onChangeNameAndRoom = { heard += "change" }, onCheckUpdates = { heard += "check" },
            onInstallUpdate = { heard += "install" }, onLockValueChanged = { heard += "password $it" }, onLockConfirmChanged = { heard += "again $it" },
            onLockSubmit = { heard += "submit" }, onForgotPassword = { heard += "forgot" },
            onFingerprint = { heard += "finger" }, onFingerprintChanged = { heard += "finger $it" }, onWindowConfirmed = { heard += "confirmed" },
            onWindowClosed = { heard += "closed" }, onMessageClosed = { heard += "message" },
        )
        rule.setContent { GuardUi(state, callbacks) }
    }

    private fun show(name: String) {
        state = GuardStates.all.getValue(name)
        rule.waitForIdle()
        heard.clear()
    }

    // The window of the test is so high that nothing has to be scrolled to
    private fun press(text: String) = rule.onNode(hasText(text) and hasClickAction()).performClick()

    private fun hears(vararg expected: String) {
        assertEquals(expected.toList(), heard.toList())
        heard.clear()
    }

    @Test
    fun theCameraScreen() {
        show("recording")
        press("Pause recording"); hears("pause")
        press("High"); hears("sensitivity HIGH")
        press("1080p"); hears("size FULL_HD")
        press("Live audio"); hears("audio true")
        rule.onNodeWithText("Medium").assertIsSelected()
        rule.onNodeWithContentDescription("Setup").performClick(); hears("go SETUP")
        rule.onNodeWithContentDescription("Device").performClick(); hears("go DEVICE")
        show("message")
        press("Not saved. The server refused it (HTTP 500) and may need an update."); hears("message")
        show("stopped")
        press("Start recording"); hears("pause")
        rule.onNode(hasText("Live audio") and hasClickAction()).assertIsNotEnabled()
    }

    @Test
    fun theRoomStandsAtTheEdgeOfThePicture() {
        state = GuardUiState(cameraName = "Door", roomName = "Hall", status = GuardUiStatus.RECORDING)
        rule.waitForIdle()
        val room = rule.onNodeWithText("Hall").getUnclippedBoundsInRoot()
        val button = rule.onNode(hasText("Pause recording") and hasClickAction()).getUnclippedBoundsInRoot()
        assertEquals((button.right - Sizes.inset).value, room.right.value, 1f)
    }

    @Test
    fun aPauseFromElsewhereCannotBeEndedHere() {
        for (name in listOf("paused in viewer", "battery")) {
            show(name)
            rule.onNodeWithText("Resume recording").assertIsNotEnabled()
        }
        show("paused")
        press("Resume recording"); hears("pause")
    }

    @Test
    fun theSetup() {
        show("first setup")
        rule.onNodeWithContentDescription("Server").performTextInput("a"); hears("url a")
        rule.onNodeWithContentDescription("Guard id").performTextInput("b"); hears("id b")
        rule.onNodeWithContentDescription("Pairing code").performTextInput("1"); hears("code 1")
        rule.onNodeWithContentDescription("Pairing code").performImeAction(); hears("pair")
        press("Continue"); hears("pair")
        show("setup")
        press("Change name or room"); hears("change")
        show("removed")
        assertEquals(0, rule.onAllNodesWithText("Change name or room").fetchSemanticsNodes().size)
        show("name")
        rule.onNodeWithContentDescription("Camera name").performTextInput("x"); hears("name xKitchen window")
        press("Back"); hears("back")
        rule.activity.onBackPressedDispatcher.onBackPressed(); hears("back")
        show("room")
        press("Kitchen"); hears("room 1")
        press("No room"); hears("room null")
        press("Save"); hears("pair")
    }

    @Test
    fun theDeviceScreen() {
        show("device needs you")
        press("Autostart"); hears("open AUTOSTART")
        press("Install"); hears("install")
        press("Light"); hears("theme LIGHT")
        press("Start the Guard"); hears("service")
        show("update failed")
        press("Find updates"); hears("check")
        press("Stop the Guard"); hears("service")
        rule.activity.onBackPressedDispatcher.onBackPressed(); hears("go GUARD")
    }

    @Test
    fun windowsAskBeforeTheyAct() {
        show("stop?")
        // Under Robolectric a touch lands beside a window, so this presses the way a screen reader does
        rule.onNode(hasText("Stop") and hasClickAction()).performSemanticsAction(SemanticsActions.OnClick); hears("confirmed")
        rule.onNodeWithContentDescription("Close").performSemanticsAction(SemanticsActions.OnClick); hears("closed")
    }

    @Test
    fun behindTheLockIsNothing() {
        show("locked")
        // The app cannot be reached, neither by a finger nor by a screen reader
        assertEquals(0, rule.onAllNodesWithText("Pause recording").fetchSemanticsNodes().size)
        assertEquals(0, rule.onAllNodesWithContentDescription("Picture of the camera").fetchSemanticsNodes().size)
        rule.onNodeWithContentDescription("Password").performTextInput("x"); hears("password x")
        rule.onNodeWithContentDescription("Password").performImeAction(); hears("submit")
        press("Unlock"); hears("submit")
        press("I forgot the password"); hears("forgot")
        // The fingerprint is offered only where it was turned on
        for (known in listOf(null, false)) {
            state = state.copy(fingerprint = known)
            rule.waitForIdle()
            assertEquals(0, rule.onAllNodesWithText("Use your fingerprint").fetchSemanticsNodes().size)
        }
        show("locked with a fingerprint")
        press("Use your fingerprint"); hears("finger")
        show("device")
        press("Fingerprint"); hears("finger false")
        state = state.copy(fingerprint = null)
        rule.waitForIdle()
        assertEquals(0, rule.onAllNodesWithText("Fingerprint").fetchSemanticsNodes().size)
        show("locked")
        // Questions that were open before do not stand over the lock
        for (window in listOf(GuardUiWindow.StopService, GuardUiWindow.Update("v9.9.9", ""), GuardUiWindow.UpdateProblem("Broken"))) {
            state = state.copy(window = window)
            rule.waitForIdle()
            for (text in listOf("Stop", "Install", "Open GitHub")) assertEquals(text, 0, rule.onAllNodesWithText(text).fetchSemanticsNodes().size)
        }
        // It says that recording goes on only while that is true
        for (status in GuardUiStatus.values()) {
            state = GuardStates.all.getValue("locked").copy(status = status)
            rule.waitForIdle()
            val lines = rule.onAllNodesWithText("Recording goes on.").fetchSemanticsNodes().size
            assertEquals(status.name, if (status == GuardUiStatus.RECORDING) 1 else 0, lines)
        }
        show("wrong password")
        rule.onNodeWithText("Wrong password.").assertExists()
    }
}
