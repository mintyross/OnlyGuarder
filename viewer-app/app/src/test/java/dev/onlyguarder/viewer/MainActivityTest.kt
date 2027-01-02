package dev.onlyguarder.viewer

import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
import android.widget.EditText
import android.widget.TextView
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.ConscryptMode
import org.robolectric.shadows.ShadowAlertDialog
import java.time.Duration

/** The window around the viewer page: which page of its own the app shows, and in which theme. */
@RunWith(RobolectricTestRunner::class)
// Otherwise the tests of the encryption that follow in this process would use another one
@ConscryptMode(ConscryptMode.Mode.OFF)
@Config(sdk = [34], qualifiers = "notnight")
class MainActivityTest {
    private val app: Context get() = RuntimeEnvironment.getApplication()

    @After
    fun forgetTheUpdate() {
        Updates.step = null
    }

    private fun start(): MainActivity = Robolectric.buildActivity(MainActivity::class.java).setup().get().also { idle() }

    private fun idle() = shadowOf(Looper.getMainLooper()).idle()

    private fun all(view: View): List<View> =
        if (view.visibility != View.VISIBLE) emptyList() else listOf(view) + if (view is ViewGroup) (0 until view.childCount).flatMap { all(view.getChildAt(it)) } else emptyList()

    private fun MainActivity.parts() = all(findViewById(android.R.id.content))

    private fun MainActivity.words() = parts().filterIsInstance<TextView>().map { it.text.toString() }

    private fun MainActivity.press(label: String) {
        val found = parts().first { (it as? TextView)?.text?.toString() == label || it.contentDescription == label }
        generateSequence(found) { it.parent as? View }.first { it.hasOnClickListeners() }.performClick()
        idle()
    }

    private fun MainActivity.barColor() = "%06x".format(window.statusBarColor and 0xFFFFFF)

    private fun MainActivity.hasDarkSigns() = window.insetsController!!.systemBarsAppearance and APPEARANCE_LIGHT_STATUS_BARS != 0

    /** A home that nobody can reach, so the app stays with its own pages. */
    private fun knowAHome() = HomeStore(app).run {
        addresses = listOf("http://127.0.0.1:9")
        key = "a key"
    }

    @Test
    fun theThemeOfThePageIsThatOfTheApp() {
        val activity = start()
        assertEquals("ecefec", activity.barColor())
        assertTrue(activity.hasDarkSigns())
        activity.press("Type the address")
        activity.parts().filterIsInstance<EditText>().single().setText("192.168.1.60")

        activity.lookOfPage("dark", hasBar = false)
        assertEquals("0f1110", activity.barColor())
        assertEquals(false, activity.hasDarkSigns())
        assertEquals("192.168.1.60", activity.parts().filterIsInstance<EditText>().single().text.toString())
        // The next start does not wait for the page
        assertEquals("0f1110", start().barColor())

        activity.lookOfPage("system", hasBar = false)
        assertEquals("ecefec", activity.barColor())
    }

    @Test
    @Config(qualifiers = "night")
    fun withoutAChoiceTheAppFollowsThePhone() {
        val activity = start()
        assertEquals("0f1110", activity.barColor())
        activity.lookOfPage("light", hasBar = false)
        assertEquals("ecefec", activity.barColor())
        assertTrue(activity.hasDarkSigns())
    }

    /** Before Android 11, the signs in the bars are switched in another way. */
    @Test
    @Config(sdk = [29])
    @Suppress("DEPRECATION")
    fun anOlderAndroidHasReadableSignsToo() {
        val activity = start()
        val dark = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        fun flags() = activity.window.decorView.systemUiVisibility
        assertEquals(dark, flags() and dark)
        Look.showBars(activity.window, false)
        assertTrue(flags() and View.SYSTEM_UI_FLAG_FULLSCREEN != 0)
        Look.showBars(activity.window, true)
        assertEquals(dark, flags())
        activity.lookOfPage("dark", hasBar = false)
        assertEquals(0, flags() and dark)
    }

    @Test
    fun theBarOfAndroidJoinsTheBarOfThePage() {
        knowAHome()
        val activity = start()
        activity.pageShown()
        activity.lookOfPage("dark", hasBar = true)
        assertEquals("171a19", activity.barColor())
        activity.lookOfPage("dark", hasBar = false)
        assertEquals("0f1110", activity.barColor())
        activity.openSettings()
        assertEquals("171a19", activity.barColor())
        activity.press("Back")
        assertEquals("0f1110", activity.barColor())
    }

    @Test
    fun backLeadsToThePageBefore() {
        val activity = start()
        activity.press("Type the address")
        assertTrue("Address of your server" in activity.words())
        @Suppress("DEPRECATION") activity.onBackPressed()
        assertTrue("Scan a code" in activity.words() && "Address of your server" !in activity.words())
        assertEquals(false, activity.isFinishing)
        @Suppress("DEPRECATION") activity.onBackPressed()
        assertTrue(activity.isFinishing)
    }

    /** The page decides what going back means. One that does not answer must not hold anybody in the app. */
    @Test
    fun backClosesTheAppWhenThePageDoesNotAnswer() {
        knowAHome()
        val activity = start()
        activity.pageShown()
        @Suppress("DEPRECATION") activity.onBackPressed()
        idle()
        assertEquals(false, activity.isFinishing)
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(2))
        assertTrue(activity.isFinishing)
    }

    @Test
    fun aWrongAddressIsExplained() {
        val activity = start()
        activity.press("Type the address")
        activity.press("Connect")
        assertTrue("Type the address that you open on your computer." in activity.words())
        activity.parts().filterIsInstance<EditText>().single().setText("example.com")
        activity.press("Connect")
        assertTrue(activity.words().any { it.startsWith("example.com is not a usable address.") })
    }

    @Test
    fun nothingTakesTheSettingsAwayWhileSomebodyTypes() {
        knowAHome()
        val activity = start()
        activity.pageProblem(NoAnswer())
        assertTrue("No connection" in activity.words())
        activity.press("App settings")
        activity.parts().filterIsInstance<EditText>().first().setText("192.168.1.60")
        activity.pageProblem(NoAnswer())
        activity.pageShown()
        activity.lookOfPage("dark", hasBar = false)
        assertEquals("192.168.1.60", activity.parts().filterIsInstance<EditText>().first().text.toString())
        activity.press("Back")
        assertTrue("Connecting…" in activity.words())
    }

    @Test
    fun aHomeIsForgottenOnlyAfterAQuestion() {
        knowAHome()
        val activity = start()
        activity.openSettings()
        activity.press("Forget this home")
        val question = ShadowAlertDialog.getLatestAlertDialog()
        assertEquals("Forget this home?", shadowOf(question).title)
        question.getButton(android.app.AlertDialog.BUTTON_NEGATIVE).performClick()
        idle()
        assertEquals("a key", HomeStore(app).key)
    }

    private fun androidAnswers(status: Int, reason: String = "", question: Intent? = null) {
        val answer = Intent().putExtra(Updates.ASKED, true).putExtra(PackageInstaller.EXTRA_STATUS, status)
            .putExtra(PackageInstaller.EXTRA_STATUS_MESSAGE, reason)
        InstallResult().onReceive(app, if (question == null) answer else answer.putExtra(Intent.EXTRA_INTENT, question))
        idle()
    }

    /** The questions of Android and Google can cover the app, or the person leaves it. It must never wait without a button. */
    @Test
    fun theAnswerToAnUpdateIsNotLostWhileTheAppIsCovered() {
        val window = Robolectric.buildActivity(MainActivity::class.java).setup()
        val activity = window.get()
        idle()
        androidAnswers(PackageInstaller.STATUS_PENDING_USER_ACTION, question = Intent("the question"))
        assertEquals("the question", shadowOf(activity).nextStartedActivity.action)
        window.pause().resume()
        idle()
        assertTrue("Android has not finished the update yet. It closes the app when it is done." in activity.words())
        assertTrue("Try again" in activity.words())

        window.pause().stop()
        androidAnswers(PackageInstaller.STATUS_FAILURE_ABORTED, "INSTALL_FAILED_VERIFICATION_FAILURE: not allowed")
        window.restart().start().resume()
        idle()
        assertTrue("Google Play Protect stopped the update. This can happen once with a new version. Try again." in activity.words())
        assertTrue("Try again" in activity.words())
    }

    @Test
    fun aQuestionThatComesTooLateOpensWhenTheAppIsSeenAgain() {
        val window = Robolectric.buildActivity(MainActivity::class.java).setup()
        window.pause().stop()
        androidAnswers(PackageInstaller.STATUS_PENDING_USER_ACTION, question = Intent("the question"))
        assertNull(shadowOf(window.get()).nextStartedActivity)
        window.restart().start().resume()
        idle()
        assertEquals("the question", shadowOf(window.get()).nextStartedActivity.action)
        assertNull(shadowOf(window.get()).nextStartedActivity)
    }
}
