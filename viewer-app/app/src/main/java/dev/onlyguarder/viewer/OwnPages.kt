package dev.onlyguarder.viewer

import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** The pages that the app draws itself. All others come from the home server. */
sealed class OwnPage {
    /** The app looks for the home, first in this network and then from outside. */
    data class Connecting(val isOutside: Boolean = false) : OwnPage()

    /** [alert] holds the title and the text of a tapped alert, which would otherwise be lost here. */
    data class NoHome(val title: String, val text: String, val seenOutside: String? = null, val alert: String? = null) : OwnPage()

    object Welcome : OwnPage()

    data class Address(val typed: String = "") : OwnPage()

    data class Settings(
        val addresses: List<String>,
        val isPaired: Boolean,
        val pairing: String,
        val alerts: AlertState,
        val version: String,
    ) : OwnPage()
}

sealed class AlertState {
    object Off : AlertState()

    /** Android shows none of the notifications of the app. */
    object Blocked : AlertState()

    data class On(val lastMessage: String, val looksWhileAsleep: Boolean) : AlertState()
}

/** What can be done on these pages */
interface OwnPageActions {
    fun tryAgain()
    fun scan()
    fun typeAddress()
    fun openSettings()
    fun closeOwnPage()
    fun learn(typed: List<String>)
    fun turnOnAlerts()
    fun turnOffAlerts()
    fun allowNotifications()
    fun allowBackground()
    fun lookForVersion()
    fun askToForget()
}

/** Draws one page. It only shows what it is given, so a test can draw every state. */
class OwnPageView(private val parts: Parts, page: OwnPage, private val actions: OwnPageActions) : LinearLayout(parts.look) {
    private val fields = mutableListOf<EditText>()
    private var searching: TextView? = null
    private var pairing: TextView? = null
    private var fault: TextView? = null
    private var send: Button? = null

    /** Only a page with a bar touches the bar of Android with it. */
    val hasBar: Boolean = page is OwnPage.Settings
    val typed: List<String> get() = fields.map { it.text.toString().trim() }

    init {
        orientation = VERTICAL
        setBackgroundColor(parts.look.getColor(R.color.bg))
        // Nothing below it can be touched
        isClickable = true
        when (page) {
            is OwnPage.Connecting -> door { drawConnecting(page) }
            is OwnPage.NoHome -> door { drawNoHome(page) }
            is OwnPage.Welcome -> door { drawWelcome() }
            is OwnPage.Address -> door { drawAddress(page) }
            is OwnPage.Settings -> drawSettings(page)
        }
    }

    /** The content comes in softly. The colour below it stays, so nothing of the viewer shines through. */
    fun enter() {
        for (index in 0 until childCount) getChildAt(index).run {
            alpha = 0f
            animate().alpha(1f).setDuration(200)
        }
    }

    // What changes while a page is open

    fun showSearchOutside() {
        searching?.text = FROM_OUTSIDE
    }

    fun showPairing(text: String) {
        pairing?.text = text
    }

    fun showBusy(isBusy: Boolean) {
        send?.run {
            isEnabled = !isBusy
            alpha = if (isBusy) .5f else 1f
        }
        if (isBusy) showFault(null)
    }

    fun showFault(text: String?) {
        fault?.text = text.orEmpty()
        fault?.visibility = if (text == null) View.GONE else View.VISIBLE
        if (text != null) fault?.let { it.post { it.requestRectangleOnScreen(android.graphics.Rect(0, 0, it.width, it.height)) } }
    }

    // The pages before the viewer

    /** The sign and one box in the middle, like the login */
    private fun door(fill: LinearLayout.() -> Unit) {
        val brand = LinearLayout(parts.look).apply {
            gravity = Gravity.CENTER
            addView(parts.sign(R.drawable.ic_shield, 34, null))
            val name = parts.words("OnlyGuarder", Parts.HEADLINE, isStrong = true).apply { setPadding(parts.dp(12), 0, 0, 0) }
            addView(name, LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        }
        val column = parts.Column(400).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(brand, LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = parts.dp(20) })
            fill()
        }
        scrolled(column)
    }

    private fun scrolled(column: View) = addView(ScrollView(parts.look).apply {
        isFillViewport = true
        addView(column)
    }, LayoutParams(MATCH_PARENT, 0, 1f))

    private fun LinearLayout.box(title: String, state: String? = null, stateColor: Int = R.color.muted, fill: Parts.Box.() -> Unit) {
        // The sign of the door keeps its own distance
        val isFirst = (0 until childCount).none { getChildAt(it) is Parts.Box }
        addView(parts.box(title, state, stateColor).apply(fill), LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { if (!isFirst) topMargin = parts.dp(12) })
    }

    private fun LinearLayout.drawConnecting(page: OwnPage.Connecting) = box("Connecting…") {
        searching = text(if (page.isOutside) FROM_OUTSIDE else "Looking for your home.").apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
    }

    private fun LinearLayout.drawNoHome(page: OwnPage.NoHome) {
        page.alert?.let { alert -> box(alert.substringBefore('\n')) { text(alert.substringAfter('\n'), R.color.text) } }
        box(page.title) {
            text(page.text, R.color.text)
            page.seenOutside?.let { pairing = fact("From outside", it).apply { (parent as View).setPadding(parts.dp(16), 0, parts.dp(16), parts.dp(14)) } }
            foot("Try again") { actions.tryAgain() }
            row("App settings") { actions.openSettings() }
        }
    }

    private fun LinearLayout.drawWelcome() = box("Connect to your home") {
        text("Do this at home, on your own Wi-Fi. The code is in the viewer on a computer: Settings, Security, Pair a device.")
        foot("Scan a code") { actions.scan() }
        row("Type the address") { actions.typeAddress() }
    }

    private fun LinearLayout.drawAddress(page: OwnPage.Address) = box("Connect to your home") {
        text("The app remembers your server and accepts no other one.").setPadding(parts.dp(16), parts.dp(14), parts.dp(16), 0)
        fields += field("Address of your server", "192.168.1.50:8000", page.typed)
        fault = fault()
        send = foot("Connect") { actions.learn(typed) }
        row("Scan a code") { actions.scan() }
    }

    // App settings

    private fun drawSettings(page: OwnPage.Settings) {
        addView(LinearLayout(parts.look).apply {
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = parts.dp(60)
            setBackgroundColor(parts.look.getColor(R.color.surface))
            setPadding(parts.dp(6), 0, parts.dp(16), 0)
            addView(parts.signButton(R.drawable.ic_left, "Back") { actions.closeOwnPage() })
            addView(parts.words("App settings", 20f, isStrong = true).apply { setPadding(parts.dp(6), 0, 0, 0) }, LayoutParams(0, WRAP_CONTENT, 1f))
        })
        addView(View(parts.look).apply { setBackgroundColor(parts.look.getColor(R.color.line)) }, LayoutParams(MATCH_PARENT, parts.dp(1)))
        scrolled(parts.Column(560, 12).apply {
            box("This phone", if (page.isPaired) "Paired" else "Not paired", if (page.isPaired) R.color.live else R.color.muted) {
                if (page.isPaired) pairing = text(page.pairing) else text("A paired phone gets alerts and can watch from outside.")
                row(if (page.isPaired) "Pair again" else "Scan a pairing code") { actions.scan() }
            }
            if (page.isPaired) drawAlerts(page.alerts)
            box("Home") {
                fields += field("Address", "192.168.1.50:8000", page.addresses.getOrNull(0).orEmpty())
                fields += field("Second address, optional", "", page.addresses.getOrNull(1).orEmpty()).apply {
                    (parent as View).setPadding(parts.dp(16), 0, parts.dp(16), parts.dp(14))
                }
                fault = fault()
                send = foot("Save") { actions.learn(typed) }
                row("Forget this home", R.color.alert) { actions.askToForget() }
            }
            box("App") {
                fact("Version", page.version)
                row("Look for a new version") { actions.lookForVersion() }
            }
        })
    }

    private fun LinearLayout.drawAlerts(state: AlertState) = when (state) {
        is AlertState.Off -> box("Alerts", "Off") {
            text("Your home sends no alerts to this phone.")
            foot("Turn on alerts") { actions.turnOnAlerts() }
        }
        is AlertState.Blocked -> box("Alerts", "Blocked", R.color.alert) {
            text("Android shows no notifications of this app.")
            foot("Allow notifications") { actions.allowNotifications() }
            row("Turn off alerts") { actions.turnOffAlerts() }
        }
        is AlertState.On -> box("Alerts", "On", R.color.live) {
            fact("Last message", state.lastMessage)
            fact(
                "Looks for your home",
                if (state.looksWhileAsleep) "About every 15 minutes, less often while the phone sleeps" else "Only rarely while the phone sleeps",
                hasLine = true,
            )
            if (!state.looksWhileAsleep) row("Allow it in the background") { actions.allowBackground() }
            row("Turn off alerts") { actions.turnOffAlerts() }
        }
    }

    private companion object {
        const val FROM_OUTSIDE = "Not in this network. Connecting from outside."
    }
}
