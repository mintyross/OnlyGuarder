package dev.onlyguarder.guard

import android.Manifest
import android.content.Context
import android.view.WindowManager
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTextReplacement
import androidx.core.view.WindowCompat
import androidx.lifecycle.Lifecycle
import androidx.test.core.app.ActivityScenario
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

/** Uses the whole app like a person would, against a small server on this computer. Only the camera is missing. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [29], qualifiers = "w393dp-h1700dp")
class MainActivityTest {
    @get:Rule val rule = createEmptyComposeRule()

    private val app = RuntimeEnvironment.getApplication()

    @Test fun androidCopiesNothingOfTheAppAnywhere() {
        // Its key to the server and the waiting footage would else go into a backup at Google
        assertEquals(0, app.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_ALLOW_BACKUP)
    }

    private var refusesSensitivity = false
    private val server = FakeServer { request ->
        when {
            request.path == "/pairing/complete" ->
                if ("654321" in String(request.body)) 200 to """{"device_token": "secret"}""" else 401 to "{}"
            request.path.endsWith("/setup") && request.method == "GET" ->
                200 to """{"label": "Old name", "room_id": 1, "rooms": [{"id": 1, "name": "Kitchen"}, {"id": 2, "name": "Hall"}]}"""
            request.path.endsWith("/sensitivity") && refusesSensitivity -> 500 to "{}"
            else -> 200 to "{}"
        }
    }
    private var opened: ActivityScenario<MainActivity>? = null

    @Before
    fun begin() {
        // No test asks GitHub
        app.getSharedPreferences("guard_update", Context.MODE_PRIVATE).edit().putLong("last_check", System.currentTimeMillis()).commit()
        shadowOf(app).grantPermissions(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS)
    }

    @After
    fun end() {
        opened?.close()
        server.close()
    }

    private fun open() {
        opened = ActivityScenario.launch(MainActivity::class.java)
    }

    private fun <T> read(value: (MainActivity) -> T): T {
        var found: T? = null
        opened!!.onActivity { found = value(it) }
        return found!!
    }

    /** Waits for what other threads do and hand back to the screen. */
    private fun until(condition: () -> Boolean) = rule.waitUntil(20_000) { rule.waitForIdle(); condition() }

    private fun sees(text: String) = until { rule.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }

    private fun press(text: String) {
        sees(text)
        rule.onNode(hasText(text) and hasClickAction()).performClick()
    }

    private fun type(field: String, text: String) = rule.onNodeWithContentDescription(field).performTextReplacement(text)

    private fun isSecret() = read { it.window.attributes.flags and WindowManager.LayoutParams.FLAG_SECURE != 0 }

    @Test
    fun aNewPhoneIsProtectedAndPaired() {
        open()
        sees("Protect this app")
        type("New password", "short")
        press("Set password")
        sees("The password must be at least 8 characters.")
        type("New password", "long-enough")
        type("Again", "something-else")
        press("Set password")
        sees("The two passwords are not the same.")
        type("Again", "long-enough")
        press("Set password")

        sees("Pair this phone")
        press("Continue")
        sees("Enter the server and the guard id.")
        // Without http://, as it stands in the guide of many routers
        type("Server", server.config.serverUrl.removePrefix("http://"))
        type("Guard id", "guard-1")
        type("Pairing code", "12ab3")
        press("Continue")
        sees("Enter the six digits of the pairing code.")
        type("Pairing code", "111111")
        press("Continue")
        until { server.requests.any { it.path == "/pairing/complete" } }
        until { rule.onAllNodesWithText("Continue").fetchSemanticsNodes().isNotEmpty() && !GuardConfig.load(app).isComplete }
        type("Pairing code", "654321")
        press("Continue")

        sees("2 of 3")
        until { rule.onAllNodesWithText("Old name").fetchSemanticsNodes().isNotEmpty() }
        type("Camera name", "Kitchen window")
        press("Continue")
        press("Hall")
        press("Save")
        sees("Starting")
        assertEquals(GuardConfig(server.config.serverUrl, "guard-1", "secret"), GuardConfig.load(app))
        val saved = server.requests.last { it.path.endsWith("/setup") && it.method == "PUT" }
        assertEquals("""{"label":"Kitchen window","room_id":2}""", String(saved.body))
        assertEquals(GuardService::class.java.name, shadowOf(app).nextStartedService.component?.className)
    }

    private fun openPaired() {
        GuardConfig.save(app, server.config)
        GuardPasswordStore.setPassword(app, "long-enough")
        open()
    }

    @Test
    fun theLockOpensOnlyWithThePassword() {
        openPaired()
        assertEquals(true, isSecret())
        type("Password", "wrong-one")
        press("Unlock")
        sees("Wrong password.")
        rule.onNodeWithContentDescription("Password").performTextInput("long-enough")
        press("Unlock")
        sees("Old name")
        assertEquals(false, isSecret())
        // Leaving the app locks it, and a question that was open is gone
        rule.onNodeWithContentDescription("Device").performClick()
        opened!!.moveToState(Lifecycle.State.CREATED)
        opened!!.moveToState(Lifecycle.State.RESUMED)
        sees("Locked")
        assertEquals(true, isSecret())
    }

    private fun unlock() {
        type("Password", "long-enough")
        press("Unlock")
        sees("Old name")
    }

    @Test
    fun aRefusedChangeIsNotKept() {
        openPaired()
        unlock()
        press("High")
        until { GuardConfig.load(app).motionSensitivity == MotionSensitivity.HIGH }
        refusesSensitivity = true
        press("Low")
        sees("Not saved. The server refused it (HTTP 500) and may need an update.")
        assertEquals(MotionSensitivity.HIGH, GuardConfig.load(app).motionSensitivity)
        press("720p")
        assertEquals(VideoResolution.HD, GuardConfig.loadResolution(app))
    }

    @Test
    fun anotherCameraWarnsAboutFootage() {
        openPaired()
        unlock()
        rule.onNodeWithContentDescription("Setup").performClick()
        val warning = "This makes the phone another camera. Footage that was not sent yet is deleted."
        sees("Pair again")
        assertEquals(0, rule.onAllNodesWithText(warning).fetchSemanticsNodes().size)
        type("Guard id", "guard-2")
        sees(warning)
        type("Guard id", "guard-1")
        until { rule.onAllNodesWithText(warning).fetchSemanticsNodes().isEmpty() }
    }

    @Test
    fun aRemovedPhoneSaysWhatHappened() {
        GuardConfig.save(app, server.config)
        GuardConfig.clearPairing(app)
        GuardPasswordStore.setPassword(app, "long-enough")
        open()
        type("Password", "long-enough")
        press("Unlock")
        sees("This phone was removed at home. Footage that was not sent waits here, and is sent after you pair it again with the same address and id.")
        rule.onNodeWithContentDescription("Camera").performClick()
        sees("Pair this phone first.")
    }

    private fun hasDarkSigns() = read { WindowCompat.getInsetsController(it.window, it.window.decorView).isAppearanceLightStatusBars }

    @Test
    fun theThemeIsKept() {
        openPaired()
        unlock()
        rule.onNodeWithContentDescription("Device").performClick()
        press("Light")
        rule.waitForIdle()
        assertEquals(true, hasDarkSigns())
        press("Dark")
        rule.waitForIdle()
        assertEquals(false, hasDarkSigns())
        assertEquals(GuardTheme.DARK, GuardTheme.load(app))
    }
}
