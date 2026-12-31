package dev.onlyguarder.viewer

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.android.controller.ActivityController
import org.robolectric.annotation.Config
import org.robolectric.annotation.ConscryptMode
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.lang.reflect.Proxy
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/** Measures the app's own pages in every state. With VIEWER_PICTURES set to a folder, the pictures are kept there. */
@RunWith(RobolectricTestRunner::class)
// Otherwise the tests of the encryption that follow in this process would use another one
@ConscryptMode(ConscryptMode.Mode.OFF)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34])
class OwnPagesTest {
    private val done = mutableListOf<String>()
    private val actions = Proxy.newProxyInstance(javaClass.classLoader, arrayOf(OwnPageActions::class.java)) { _, method, values ->
        done += method.name + values?.joinToString(prefix = " ").orEmpty()
        null
    } as OwnPageActions
    private var opened: ActivityController<Activity>? = null

    private class State(val page: OwnPage, val change: (OwnPageView) -> Unit = {}, val message: (MessageLine) -> Unit = {})

    private val settings = OwnPage.Settings(
        listOf("http://192.168.1.50:8000", "https://home.example.ts.net:8443"), true, "Connected to your home.",
        AlertState.On("Dec 31, 2026, 12:45 PM", looksWhileAsleep = true), "0.8.0",
    )
    private val noAnswer = OwnPage.NoHome("No connection", NoAnswer().message!!)

    private val states = mapOf(
        "connecting" to State(OwnPage.Connecting()),
        "from outside" to State(OwnPage.Connecting(), { it.showSearchOutside() }),
        "no answer" to State(noAnswer),
        "silent home" to State(noAnswer.copy(seenOutside = "Your home has been silent since Dec 31, 2026, 12:45 PM.")),
        "tapped alert" to State(noAnswer.copy(alert = "Motion: Living room\nA person was seen at the window at 12:45 PM.")),
        "wrong server" to State(OwnPage.NoHome("This is not your home", WrongServer().message!!)),
        "welcome" to State(OwnPage.Welcome),
        "waiting" to State(OwnPage.Welcome, message = { it.say("Waiting for your home. Press Add this device in the viewer.", stays = true, action = "Cancel") }),
        "address" to State(OwnPage.Address()),
        "wrong address" to State(OwnPage.Address("example.com"), { it.showFault("example.com is not a usable address. Outside your home network, only addresses with https:// are allowed.") }),
        "address busy" to State(OwnPage.Address("192.168.1.50:8000"), { it.showBusy(true) }),
        "settings" to State(settings),
        "settings asleep" to State(settings.copy(alerts = AlertState.On("Dec 31, 2026, 12:45 PM", looksWhileAsleep = false)), message = {
            it.say("The app can also look by itself whether your home is still there, even while the phone sleeps.", stays = true, action = "Allow")
        }),
        "settings alerts off" to State(settings.copy(alerts = AlertState.Off), message = { it.showProgress("Loading version 1.0.0: 40 %", 40) }),
        "settings alerts blocked" to State(settings.copy(alerts = AlertState.Blocked), message = { it.say("This is the newest version.") }),
        "settings not paired" to State(settings.copy(isPaired = false, pairing = "This phone is not paired.", addresses = listOf("http://192.168.1.50:8000"))),
    )

    private fun open(state: State, width: Int, height: Int, letters: Float = 1f, theme: Theme = Theme.DARK): View {
        RuntimeEnvironment.setQualifiers("w${width}dp-h${height}dp-${if (width > height) "land" else "port"}-xhdpi")
        RuntimeEnvironment.setFontScale(letters)
        close()
        val activity = Robolectric.buildActivity(Activity::class.java).also { opened = it }.setup().get()
        val parts = Parts(Look.of(activity, theme))
        // Robolectric keeps the first size of the letters for a whole test, so every size needs a test of its own
        assertEquals(letters, parts.look.resources.configuration.fontScale)
        val line = MessageLine(activity, parts) {}
        val page = OwnPageView(parts, state.page, actions)
        activity.setContentView(LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            addView(page, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            addView(line, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        })
        state.change(page)
        state.message(line)
        shadowOf(Looper.getMainLooper()).idle()
        return activity.findViewById(android.R.id.content)
    }

    @After
    fun close() {
        opened?.pause()?.stop()?.destroy()
        opened = null
    }

    private fun parts(of: View): List<View> =
        if (of.visibility != View.VISIBLE) emptyList() else listOf(of) + if (of is ViewGroup) (0 until of.childCount).flatMap { parts(of.getChildAt(it)) } else emptyList()

    private fun faults(name: String, root: View): List<String> = parts(root).flatMap { part ->
        val out = mutableListOf<String>()
        val parent = part.parent as View
        val density = part.resources.displayMetrics.density
        if (part !== root && (part.left < 0 || part.right > parent.width)) out += "is cut at its side"
        if (part !== root && parent !is android.widget.ScrollView && (part.top < 0 || part.bottom > parent.height)) out += "is cut at its height"
        if (part is TextView && part.text.isNotEmpty()) {
            if (min(part.width, part.height) < 8 * density) out += "cannot be seen"
            val lines = part.layout
            if (lines == null) out += "was never measured" else if (part !is EditText) {
                val place = part.width - part.compoundPaddingLeft - part.compoundPaddingRight
                // Without the space at the end of a line, which nobody sees
                if ((0 until lines.lineCount).any { lines.getLineMax(it) > place + 1.5f }) out += "is wider than its place"
                if (lines.height > part.height - part.compoundPaddingTop - part.compoundPaddingBottom) out += "is higher than its place"
                // A word that is too long is broken in its middle
                val text = part.text.toString()
                if ((0 until lines.lineCount - 1).any { lines.getLineEnd(it).let { end -> text[end - 1].isLetter() && text[end].isLetter() } }) out += "has a broken word"
            }
        }
        if (part.hasOnClickListeners() && min(part.width, part.height) < 44 * density) out += "is too small for a finger"
        out.map { "$name: \"${(part as? TextView)?.text?.take(40) ?: part.contentDescription ?: part.javaClass.simpleName}\" $it" }
    }

    private fun fits(width: Int, height: Int, letters: Float) {
        val found = states.flatMap { (name, state) -> faults(name, open(state, width, height, letters)) }
        assertEquals(emptyList<String>(), found)
    }

    @Test fun fitsASmallPhone() = fits(320, 568, 1f)
    @Test fun fitsASmallPhoneWithLargeLetters() = fits(320, 568, 1.3f)
    @Test fun fitsASmallPhoneWithDoubledLetters() = fits(320, 568, 2f)
    @Test fun fitsAPhone() = fits(393, 780, 1f)
    @Test fun fitsAPhoneWithLargeLetters() = fits(393, 780, 1.3f)
    @Test fun fitsAPhoneWithDoubledLetters() = fits(393, 780, 2f)
    @Test fun fitsASmallPhoneOnItsSide() = fits(568, 320, 1f)
    @Test fun fitsASmallPhoneOnItsSideWithLargeLetters() = fits(568, 320, 1.3f)
    @Test fun fitsASmallPhoneOnItsSideWithDoubledLetters() = fits(568, 320, 2f)
    @Test fun fitsAPhoneOnItsSide() = fits(780, 393, 1f)
    @Test fun fitsAPhoneOnItsSideWithLargeLetters() = fits(780, 393, 1.3f)
    @Test fun fitsAPhoneOnItsSideWithDoubledLetters() = fits(780, 393, 2f)
    @Test fun fitsATablet() = fits(800, 1280, 1f)
    @Test fun fitsATabletWithLargeLetters() = fits(800, 1280, 1.3f)
    @Test fun fitsATabletWithDoubledLetters() = fits(800, 1280, 2f)

    @Test fun everyTextCanBeReadInTheDark() = canBeRead(Theme.DARK)
    @Test fun everyTextCanBeReadInTheLight() = canBeRead(Theme.LIGHT)

    private fun canBeRead(theme: Theme) {
        val found = states.flatMap { (name, state) ->
            // Tall, so that nothing has to be scrolled to
            val root = open(state, 393, 2000, theme = theme)
            val picture = draw(root)
            parts(root).filterIsInstance<TextView>().filter { it.isEnabled && (it.text.isNotEmpty() || it.hint != null) }.mapNotNull { text ->
                val place = IntArray(2).also(text::getLocationInWindow)
                val start = IntArray(2).also(root::getLocationInWindow)
                val left = place[0] - start[0]
                val top = place[1] - start[1]
                val ink = if (text.text.isEmpty()) text.currentHintTextColor else text.currentTextColor
                val contrast = contrast(ink, mostOften(picture, left, top, left + text.width, top + text.height))
                if (contrast < 4.5) "$name: \"${text.text}\" has %.1f".format(contrast) else null
            }
        }
        assertEquals(emptyList<String>(), found)
    }

    private fun draw(view: View): Bitmap = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888).also { view.draw(Canvas(it)) }

    private fun mostOften(picture: Bitmap, left: Int, top: Int, right: Int, bottom: Int): Int {
        val counts = HashMap<Int, Int>()
        for (y in max(top, 0) until min(bottom, picture.height)) for (x in max(left, 0) until min(right, picture.width)) counts.merge(picture.getPixel(x, y), 1, Int::plus)
        return counts.maxBy { it.value }.key
    }

    private fun contrast(one: Int, other: Int): Double {
        fun light(color: Int): Double {
            fun part(shift: Int): Double {
                val share = (color shr shift and 255) / 255.0
                return if (share <= .04045) share / 12.92 else ((share + .055) / 1.055).pow(2.4)
            }
            return .2126 * part(16) + .7152 * part(8) + .0722 * part(0)
        }
        val (dark, bright) = listOf(light(one), light(other)).sorted()
        return (bright + .05) / (dark + .05)
    }

    private fun press(root: View, label: String) {
        val text = parts(root).first { (it as? TextView)?.text?.toString() == label || it.contentDescription == label }
        generateSequence(text) { it.parent as? View }.first { it.hasOnClickListeners() }.performClick()
    }

    @Test
    fun everyButtonDoesItsWork() {
        val wanted = mapOf(
            "no answer" to mapOf("Try again" to "tryAgain", "App settings" to "openSettings"),
            "welcome" to mapOf("Scan a code" to "scan", "Type the address" to "typeAddress"),
            "address" to mapOf("Connect" to "learn []", "Scan a code" to "scan"),
            "settings" to mapOf(
                "Back" to "closeOwnPage", "Pair again" to "scan", "Turn off alerts" to "turnOffAlerts", "Forget this home" to "askToForget",
                "Save" to "learn [http://192.168.1.50:8000, https://home.example.ts.net:8443]", "Look for a new version" to "lookForVersion",
            ),
            "settings asleep" to mapOf("Allow it in the background" to "allowBackground"),
            "settings alerts off" to mapOf("Turn on alerts" to "turnOnAlerts"),
            "settings alerts blocked" to mapOf("Allow notifications" to "allowNotifications", "Turn off alerts" to "turnOffAlerts"),
        )
        for ((name, buttons) in wanted) {
            val root = open(states.getValue(name), 393, 780)
            for ((label, action) in buttons) {
                done.clear()
                press(root, label)
                assertEquals("$name, $label", listOf(action), done.toList())
            }
        }
    }

    @Test
    fun aMessageKeepsHalfOfASmallScreenFree() {
        val root = open(states.getValue("settings asleep"), 568, 320, 2f)
        val line = parts(root).filterIsInstance<MessageLine>().single()
        assertTrue("${line.height} of ${root.height}", line.height <= root.height / 2 + 1)
        assertTrue(line.canScrollVertically(1))
        assertTrue(parts(line).any { it is Button })
    }

    @Test
    fun picturesAreKept() {
        val folder = File(System.getenv("VIEWER_PICTURES") ?: return).apply { mkdirs() }
        for (theme in listOf(Theme.DARK, Theme.LIGHT)) for ((name, state) in states) {
            val root = open(state, 393, if ("settings" in name) 1000 else 780, theme = theme)
            File(folder, "${name.replace(' ', '-')}-${theme.name.lowercase()}.png").outputStream().use { draw(root).compress(Bitmap.CompressFormat.PNG, 100, it) }
        }
    }
}
