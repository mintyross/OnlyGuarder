package dev.onlyguarder.viewer

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PersistableBundle
import android.os.SystemClock
import android.print.PrintAttributes
import android.print.PrintManager
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.webkit.URLUtil
import android.webkit.WebChromeClient
import android.webkit.WebStorage
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/** The only window of the app: the viewer page, the app's own panels above it, and a line for messages below it. */
class MainActivity : Activity(), PageHost {
    private val store by lazy { HomeStore(this) }
    private val server by lazy {
        val outside = Outside(::pairedPhone, HomeLine.ForOutside(applicationContext), { LinePage(applicationContext, it) })
        HomeServer(store, HomeLine.appName, outside, ::homeWaitMs).apply {
            onSearchOutside = { runOnUiThread { connecting?.text = "Your home does not answer in this network. Connecting from outside…" } }
            onOtherWay = { isOutside -> runOnUiThread { changeWay(isOutside) } }
        }
    }
    private val pairedHome: PairedHome by lazy { PairedHome(applicationContext, store) { runOnUiThread { statusLine?.text = pairedHome.status } } }
    private val workers = Executors.newFixedThreadPool(6)
    private lateinit var frame: FrameLayout
    private lateinit var page: ViewerPage
    private lateinit var panel: ScrollView
    private lateinit var line: LinearLayout
    private var problem: HomeProblem? = null
    private var fullScreen: View? = null
    private var closeFullScreen: WebChromeClient.CustomViewCallback? = null
    private var waitingDownload: String? = null
    private var installAfterPermission = false
    private var runningDownloads = 0
    // Shows the state of the pairing while a panel with it is open
    private var statusLine: TextView? = null
    // Says what is tried while the viewer opens
    private var connecting: TextView? = null
    private val main = Handler(Looper.getMainLooper())
    private var leftAt: Long? = null
    private var isPairing = false
    private var isChangingAlerts = false
    // The words of the alert that was tapped, for a place where the viewer cannot be reached
    private var tappedAlert: String? = null
    // The text and the bar in the line for messages, while a step takes time
    private var progress: Pair<TextView, ProgressBar>? = null

    // Lifecycle

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        page = ViewerPage(this, server, workers, this)
        panel = ScrollView(this).apply {
            setBackgroundColor(getColor(R.color.background))
            isFillViewport = true
            isClickable = true
        }
        line = LinearLayout(this).apply {
            setBackgroundColor(getColor(R.color.surface))
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(6), dp(8), dp(6))
            minimumHeight = dp(48)
            visibility = View.GONE
        }
        val above = FrameLayout(this).apply { addView(page); addView(panel) }
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(above, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            addView(line, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }
        frame = FrameLayout(this).apply { fitsSystemWindows = true; addView(column) }
        setContentView(frame)
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(networks)
        Updates.planDailyCheck(this)
        if (savedInstanceState == null) noteTappedAlert(intent)
        if (store.addresses.isEmpty() || store.key == null) showHomePanel() else openViewer(savedInstanceState?.getString("part"))
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        noteTappedAlert(intent)
        if (tappedAlert != null && problem != null) openViewer(page.openPart)
    }

    /** Other apps can open this window too, so only the number of the alert is taken from them, not its words. */
    private fun noteTappedAlert(intent: Intent) {
        tappedAlert = intent.getStringExtra(Alerts.ALERT_ID)?.let(AlertStore(this)::textOf)
    }

    override fun onStart() {
        super.onStart()
        main.removeCallbacks(closeOutside)
        // Android may have stopped the app in the meantime, and the phone may be home again
        val away = leftAt?.let { SystemClock.elapsedRealtime() - it } ?: 0
        if (away > RETURN_MS && runningDownloads == 0) server.forgetWay()
        leftAt = null
        page.onResume()
        pairedHome.start()
        checkAlerts()
        Updates.appIsOpen = true
        Updates.onProblem = { text -> runOnUiThread { say(text, stays = true, action = "Try again") { install() } } }
        val installNow = installAfterPermission && packageManager.canRequestPackageInstalls()
        installAfterPermission = false
        if (installNow) install() else checkForUpdate(asked = false)
    }

    override fun onStop() {
        Updates.appIsOpen = false
        Updates.onProblem = null
        page.onPause()
        pairedHome.stop()
        leftAt = SystemClock.elapsedRealtime()
        main.postDelayed(closeOutside, LEFT_MS)
        if (runningDownloads == 0 && !isChangingConfigurations) workers.execute {
            if (Updates.readyVersion(applicationContext) != null) Updates.planInstallation(applicationContext)
        }
        super.onStop()
    }

    override fun onSaveInstanceState(state: Bundle) {
        super.onSaveInstanceState(state)
        state.putString("part", page.openPart)
    }

    override fun onDestroy() {
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(networks)
        pairedHome.cancelPairing()
        main.removeCallbacks(closeOutside)
        closeOutside.run()
        workers.shutdown()
        page.destroy()
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        when {
            fullScreen != null -> closeFullScreen?.onCustomViewHidden()
            panel.visibility == View.VISIBLE && page.openPart != null && problem == null -> hidePanel()
            panel.visibility == View.VISIBLE -> finish()
            page.canGoBack() && page.openPart != "/dashboard" -> page.goBack()
            else -> finish()
        }
    }

    /** Another network can have another device at the same address, so the server must prove itself again. */
    private val networks = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            HomeLine.networkChanged()
            server.networkChanged()
            runOnUiThread { if (problem is NoAnswer || problem is OutsideProblem) openViewer(page.openPart) }
        }

        override fun onLost(network: Network) = server.networkChanged()
    }

    // The way to the home server

    private fun pairedPhone(): PairedPhone? {
        val key = store.pairedKey?.let(PhoneKey::load) ?: return null
        return PairedPhone(key, store.pairedId ?: return null, store.key ?: return null)
    }

    /** How long home may take to answer before the search from outside begins. Mobile data alone never leads into the home. */
    private fun homeWaitMs(): Int {
        val networks = getSystemService(ConnectivityManager::class.java)
        val current = networks.getNetworkCapabilities(networks.activeNetwork) ?: return 500
        val isMobileOnly = current.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) && !current.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
        return if (isMobileOnly) 500 else 2_000
    }

    /** The line from outside costs the phone and home something, so it ends soon after the app was left. */
    private val closeOutside = object : Runnable {
        override fun run() {
            if (runningDownloads == 0) server.forgetWay() else main.postDelayed(this, LEFT_MS)
        }
    }

    /** Both ways have their own login, so the page begins again in the same place. */
    private fun changeWay(isOutside: Boolean) {
        // A page that is just loading already comes this way
        if (isDestroyed || connecting != null) return
        if (problem is NoAnswer || problem is OutsideProblem) return openViewer(page.openPart)
        if (problem != null) return
        say(if (isOutside) "You are now connected from outside." else "You are connected in your home network again.")
        page.beginAgain()
    }

    // The viewer page

    private fun openViewer(part: String? = null) {
        problem = null
        server.tryAgain()
        showPanel { connecting = text("Connecting to your home…", muted = true) }
        page.open(part)
    }

    override fun pageShown() {
        tappedAlert = null
        if (problem == null && store.key != null) hidePanel()
    }

    override fun pageProblem(problem: HomeProblem) {
        if (store.key == null) return
        this.problem = problem
        showPanel {
            tappedAlert?.let { alert ->
                title(alert.substringBefore('\n'))
                text(alert.substringAfter('\n'))
            }
            title(if (problem is WrongServer) "This is not your home" else "No connection")
            if (problem is OutsideProblem) text("Your home does not answer in this network, and the connection from outside did not work.")
            text(problem.message.orEmpty())
            if (pairedHome.isPaired && problem is NoAnswer) statusLine = text(pairedHome.status)
            button("Try again") { openViewer(page.openPart) }
            button("Change the address", quiet = true) { showHomePanel() }
        }
    }

    /** While home starts again after an update, the viewer waits by itself, so it stays open. */
    override fun outsideProblem(problem: OutsideProblem) {
        if (panel.visibility != View.VISIBLE && (problem.isLasting || server.pageIsOutside == true)) pageProblem(problem)
    }

    override fun pageCrashed() = recreate()

    override fun openedSetupPage() = say("Open this page on a computer: ${server.currentAddress()}/admin")

    override fun openOutside(uri: Uri) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri))
        } catch (_: ActivityNotFoundException) {
            say("No authenticator app is installed on this phone.")
        }
    }

    override fun openCloudflare(page: String) = openAddress(Cloudflare.address(page))

    override fun openTelegram(bot: String, code: String) = openAddress(Telegram.address(bot, code))

    private fun openAddress(address: String?) {
        if (address == null) return
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(address)).addCategory(Intent.CATEGORY_BROWSABLE))
        } catch (_: ActivityNotFoundException) {
            say("No browser is installed on this phone. Open this page on another device: $address", stays = true)
        }
    }

    override fun copy(text: String) {
        val clip = ClipData.newPlainText("OnlyGuarder", text)
        // Keeps codes out of the preview that Android shows after copying
        if (Build.VERSION.SDK_INT >= 33) clip.description.extras = PersistableBundle().apply { putBoolean(ClipDescription.EXTRA_IS_SENSITIVE, true) }
        getSystemService(ClipboardManager::class.java).setPrimaryClip(clip)
    }

    override fun print() {
        getSystemService(PrintManager::class.java).print("OnlyGuarder", page.createPrintDocumentAdapter("OnlyGuarder"), PrintAttributes.Builder().build())
    }

    override fun openFullScreen(view: View, close: WebChromeClient.CustomViewCallback) {
        fullScreen = view
        closeFullScreen = close
        frame.addView(view, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        showSystemBars(false)
    }

    override fun closeFullScreen() {
        fullScreen?.let { frame.removeView(it) }
        fullScreen = null
        closeFullScreen = null
        showSystemBars(true)
    }

    private fun showSystemBars(show: Boolean) {
        if (Build.VERSION.SDK_INT >= 30) {
            val bars = window.insetsController ?: return
            bars.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            if (show) bars.show(WindowInsets.Type.systemBars()) else bars.hide(WindowInsets.Type.systemBars())
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = if (show) 0 else
                View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
        }
    }

    // Downloads

    override fun download(path: String) {
        if (Build.VERSION.SDK_INT < 29 && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            waitingDownload = path
            requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), 1)
            return
        }
        runningDownloads++
        say("Preparing the download…", stays = true)
        workers.execute {
            val message = try {
                "Saved in Downloads: ${load(path)}"
            } catch (error: Exception) {
                "The download did not work: ${error.message}"
            }
            runOnUiThread {
                runningDownloads--
                say(message)
            }
        }
    }

    private fun load(path: String): String {
        val answer = server.request("GET", path)
        answer.body.use { source ->
            if (answer.status != 200) {
                val detail = runCatching { JSONObject(answer.text()).getString("detail") }.getOrNull()
                throw IllegalStateException(detail ?: "answer ${answer.status}")
            }
            val type = answer.header("Content-Type")?.substringBefore(';')?.trim() ?: "application/octet-stream"
            val name = URLUtil.guessFileName(path, answer.header("Content-Disposition"), type)
            val size = answer.header("Content-Length")?.toLongOrNull()
            var shownAt = 0L
            Downloads.save(applicationContext, name, type, source, size) { done ->
                val now = SystemClock.elapsedRealtime()
                if (now - shownAt > 500) {
                    shownAt = now
                    val part = if (size != null && size > 0) "${done * 100 / size} %" else "${done / 1_000_000} MB"
                    runOnUiThread { if (runningDownloads > 0) say("Downloading $name: $part", stays = true) }
                }
            }
            return name
        }
    }

    override fun onRequestPermissionsResult(code: Int, permissions: Array<String>, results: IntArray) {
        if (code == ALERTS) {
            turnOnAlerts(mayAsk = false)
            return
        }
        val path = waitingDownload ?: return
        waitingDownload = null
        if (results.firstOrNull() == PackageManager.PERMISSION_GRANTED) download(path)
        else say("Without this permission, the app cannot save files in Downloads.")
    }

    // Updates

    private fun checkForUpdate(asked: Boolean) {
        val app = applicationContext
        if (asked) showProgress("Looking for a new version…")
        workers.execute {
            val result = runCatching {
                if (!asked && Updates.checkedRecently(app)) return@runCatching Updates.readyVersion(app)
                var shown = -1
                Updates.find(app) { version, percent ->
                    if (asked && percent != shown) runOnUiThread { showProgress("Loading version $version: $percent %", percent) }
                    shown = percent
                }
            }
            val needsTap = Updates.needsTap(app)
            runOnUiThread {
                val version = result.getOrNull()
                when {
                    isDestroyed -> Unit
                    version != null && (asked || needsTap) -> say("Version $version is ready.", stays = true, action = "Install") { install() }
                    asked && result.isFailure -> say("The check did not work: ${result.exceptionOrNull()?.message}")
                    asked -> say("This is the newest version.")
                }
            }
        }
    }

    private fun install() {
        if (!packageManager.canRequestPackageInstalls()) {
            installAfterPermission = true
            startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName")))
            return
        }
        showProgress("Preparing the update. Confirm it when Android asks. The app then closes, and you open it again.")
        val app = applicationContext
        workers.execute {
            runCatching { Updates.install(app, asked = true) }.onFailure { runOnUiThread { say("The update was not installed: ${it.message}") } }
        }
    }

    // Pairing

    private fun scan() {
        @Suppress("DEPRECATION")
        startActivityForResult(Intent(this, ScanActivity::class.java), SCAN)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(request: Int, result: Int, data: Intent?) {
        if (request == SCAN && result == RESULT_OK) data?.getStringExtra(ScanActivity.LINK)?.let(::pair)
        if (request == BACKGROUND && AlertStore(this).isOn) Silence.plan(this)
        if (request == BACKGROUND && panel.visibility == View.VISIBLE && problem == null && statusLine != null) showHomePanel()
    }

    /** The viewer stays usable during this, because Add may have to be pressed on this same phone. */
    override fun pair(link: String) {
        if (isPairing) return
        isPairing = true
        val knewHome = store.key != null
        say("Connecting to your home…", stays = true)
        workers.execute {
            val result = runCatching {
                pairedHome.pair(link) {
                    runOnUiThread {
                        say("Waiting for your home. Press Add this device in the viewer.", stays = true, action = "Cancel") { pairedHome.cancelPairing() }
                    }
                }
            }
            val problem = result.exceptionOrNull()
            runOnUiThread {
                isPairing = false
                if (isDestroyed) return@runOnUiThread
                if (problem != null) {
                    say(problem.message ?: "The pairing did not work.")
                } else {
                    if (Updates.appIsOpen) pairedHome.start()
                    // A code can also be the first contact with the home
                    if (!knewHome && store.addresses.isNotEmpty()) openViewer() else if (panel.visibility == View.VISIBLE) showHomePanel()
                    afterPairing(result.getOrThrow())
                }
            }
        }
    }

    // Alerts

    /** Only Android's own questions are left for the person. [wantsAlerts] is null when home is from before this. */
    private fun afterPairing(wantsAlerts: Boolean?) {
        store.offeredAlerts = true
        when {
            wantsAlerts == false -> say("This phone is paired with your home.")
            wantsAlerts == true && Updates.appIsOpen -> turnOnAlerts()
            else -> offerAlerts("This phone is paired with your home.")
        }
    }

    private fun offerAlerts(words: String) {
        store.offeredAlerts = true
        say(words, stays = true, action = "Turn on alerts") { turnOnAlerts() }
        line.postDelayed(hideLine, 30_000)
    }

    private fun checkAlerts() {
        val app = applicationContext
        if (!AlertStore(app).isOn) {
            if (pairedHome.isPaired && !store.offeredAlerts) offerAlerts("Alerts from your home can now reach this phone.")
            return
        }
        offerBackground()
        thread(name = "alert-check", isDaemon = true) {
            runCatching { Silence.ask(app) }
            val error = runCatching { Alerts.checkNow(app) }.exceptionOrNull() ?: return@thread
            runOnUiThread { say(if (error is AlertProblem) "Alerts do not work: ${error.message}" else "The alerts could not be checked.") }
        }
    }

    private fun offerBackground(before: String = "") {
        if (store.offeredBackground || Silence.mayAskWhileAsleep(this)) return
        store.offeredBackground = true
        say("${before}The app can also look by itself whether your home is still there, even while the phone sleeps.", stays = true, action = "Allow") { allowBackground() }
        line.postDelayed(hideLine, 30_000)
    }

    /** Android asks the person itself. Only an app outside Google's shop may do this for such a purpose. */
    @SuppressLint("BatteryLife")
    private fun allowBackground() {
        val question = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName"))
        runCatching { startActivityForResult(question, BACKGROUND) }.onFailure {
            runCatching { startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)) }
        }
    }

    private fun turnOnAlerts(mayAsk: Boolean = true) {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED && mayAsk) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), ALERTS)
            return
        }
        if (!Alerts.canShow(this)) {
            say("Notifications are not allowed for this app.", stays = true, action = "Settings") { openNotificationSettings() }
            return
        }
        changeAlerts("Turning on alerts. Your home sends a first test, which can take a minute.", "Alerts are on.") { Alerts.turnOn(it) }
    }

    private fun openNotificationSettings() =
        startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))

    private fun changeAlerts(during: String, after: String, change: (Context) -> Unit) {
        if (isChangingAlerts) return
        isChangingAlerts = true
        showProgress(during)
        val app = applicationContext
        thread(name = "alert-change", isDaemon = true) {
            val error = runCatching { change(app) }.exceptionOrNull()
            runOnUiThread {
                isChangingAlerts = false
                if (isDestroyed) return@runOnUiThread
                say(if (error == null) after else (error as? AlertProblem)?.message ?: "That did not work. Try again later.")
                if (error == null && AlertStore(app).isOn) offerBackground("$after ")
                if (panel.visibility == View.VISIBLE && problem == null && statusLine != null) showHomePanel()
            }
        }
    }

    // The app's own panels

    override fun openSettings() = showHomePanel()

    private fun showHomePanel() {
        val known = store.key != null
        lateinit var first: EditText
        lateinit var second: EditText
        lateinit var status: TextView
        lateinit var save: Button
        showPanel {
            title(if (known) "App settings" else "Connect to your home")
            if (!known) {
                text("Do this at home, on your own Wi-Fi. The app then remembers your server and accepts no other one.")
                button("Scan a code") { scan() }
                text("The code is in the viewer on your computer: Settings, My security, Pair a device. Without a code, type the address:", muted = true)
            }
            first = field("Address of your home server", "192.168.1.50:8000", store.addresses.getOrNull(0))
            second = field("Second address, for example through Tailscale (optional)", "", store.addresses.getOrNull(1))
            status = text("")
            save = button(if (known) "Save" else "Connect") { learn(first, second, status, save) }
            if (known) {
                text("Pairing", muted = true)
                statusLine = text(pairedHome.status)
                button(if (pairedHome.isPaired) "Pair again with a code" else "Scan a pairing code", quiet = true) { scan() }
                if (pairedHome.isPaired) {
                    text("Alerts", muted = true)
                    text(Alerts.describe(this@MainActivity))
                    if (!AlertStore(this@MainActivity).isOn) {
                        button("Turn on alerts") { turnOnAlerts() }
                    } else {
                        if (!Alerts.canShow(this@MainActivity)) button("Allow notifications") { openNotificationSettings() }
                        if (Silence.mayAskWhileAsleep(this@MainActivity)) {
                            text("The app also looks by itself, about every 15 minutes, whether your home is still there. While the phone sleeps, this can take longer.")
                        } else {
                            text("While this phone sleeps, Android lets the app look only rarely whether your home is still there.")
                            button("Allow it in the background") { allowBackground() }
                        }
                        button("Turn off alerts", quiet = true) { changeAlerts("Turning off alerts…", "Alerts are off on this phone.") { Alerts.turnOff(it) } }
                    }
                }
                button("Close", quiet = true) { if (problem == null) hidePanel() else openViewer(page.openPart) }
                text("OnlyGuarder Viewer ${BuildConfig.VERSION_NAME}", muted = true)
                button("Look for a new version", quiet = true) { checkForUpdate(asked = true) }
                button("Forget this home", quiet = true) { askToForget() }
            }
        }
    }

    private fun learn(first: EditText, second: EditText, status: TextView, save: Button) {
        val typed = listOf(first, second).map { it.text.toString().trim() }.filter { it.isNotEmpty() }
        val addresses = typed.map { text ->
            HomeAddress.parse(text) ?: run {
                status.text = "This is not a usable address: $text. Outside your home network, only addresses with https:// are allowed."
                return
            }
        }.distinct()
        if (addresses.isEmpty()) {
            status.text = "Type the address that you open on your computer to see the cameras."
            return
        }
        save.isEnabled = false
        status.text = "Connecting…"
        workers.execute {
            val error = runCatching { server.learn(addresses) }.exceptionOrNull()
            runOnUiThread {
                save.isEnabled = true
                if (error == null) openViewer(page.openPart) else status.text = error.message
            }
        }
    }

    private fun askToForget() {
        AlertDialog.Builder(this).setTitle("Forget this home?")
            .setMessage(
                "The app forgets the address, the server and your login. Your recordings stay on the server." +
                    if (pairedHome.isPaired) " Also remove this phone in the viewer, under My security, Paired devices." else ""
            )
            .setPositiveButton("Forget") { _, _ ->
                workers.execute {
                    pairedHome.forget()
                    server.forgetHome()
                    runOnUiThread {
                        WebStorage.getInstance().deleteAllData()
                        page.loadUrl("about:blank")
                        problem = null
                        showHomePanel()
                    }
                }
            }
            .setNegativeButton("Cancel", null).show()
    }

    private fun hidePanel() {
        connecting = null
        panel.visibility = View.GONE
        panel.removeAllViews()
    }

    private fun showPanel(fill: Panel.() -> Unit) {
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(24), dp(24), dp(24), dp(24))
        }
        panel.removeAllViews()
        statusLine = null
        connecting = null
        panel.addView(column)
        panel.visibility = View.VISIBLE
        Panel(column).fill()
    }

    private inner class Panel(private val column: LinearLayout) {
        fun title(words: String) = text(words).apply {
            textSize = 24f
            typeface = Typeface.DEFAULT_BOLD
        }

        fun text(words: String, muted: Boolean = false) = TextView(this@MainActivity).apply {
            text = words
            textSize = 16f
            setTextColor(getColor(if (muted) R.color.muted else R.color.text))
            setPadding(0, dp(8), 0, dp(8))
            column.addView(this)
        }

        fun field(label: String, example: String, value: String?) = EditText(this@MainActivity).apply {
            id = View.generateViewId()
            text(label, muted = true).labelFor = id
            hint = example
            setText(value.orEmpty())
            isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            column.addView(this, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }

        fun button(words: String, quiet: Boolean = false, action: () -> Unit) =
            Button(this@MainActivity, null, if (quiet) android.R.attr.borderlessButtonStyle else android.R.attr.buttonStyle).apply {
                text = words
                isAllCaps = false
                setTextColor(getColor(if (quiet) R.color.accent else R.color.text))
                if (!quiet) backgroundTintList = getColorStateList(R.color.accent)
                setOnClickListener { action() }
                column.addView(this, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            }
    }

    // The line for messages

    private val hideLine = Runnable { line.visibility = View.GONE }

    private fun say(words: String, stays: Boolean = false, action: String? = null, run: () -> Unit = {}) {
        if (isDestroyed) return
        line.removeCallbacks(hideLine)
        line.removeAllViews()
        progress = null
        line.addView(TextView(this).apply {
            text = words
            textSize = 14f
            setTextColor(getColor(R.color.text))
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        if (action != null) line.addView(Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            text = action
            isAllCaps = false
            setTextColor(getColor(R.color.accent))
            setOnClickListener { run() }
        })
        line.visibility = View.VISIBLE
        if (!stays) line.postDelayed(hideLine, 8_000)
    }

    /** Shows a step that takes time, with a bar. Without [percent], the bar only moves. It stays until the next message. */
    private fun showProgress(words: String, percent: Int? = null) {
        if (isDestroyed) return
        val shown = progress ?: run {
            say("", stays = true)
            val text = line.getChildAt(0) as TextView
            line.removeView(text)
            val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
                progressTintList = getColorStateList(R.color.accent)
                indeterminateTintList = getColorStateList(R.color.accent)
            }
            line.addView(LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                addView(text, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
                addView(bar, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            (text to bar).also { progress = it }
        }
        shown.first.text = words
        // Not every percent is read aloud
        shown.first.accessibilityLiveRegion = if (percent == null) View.ACCESSIBILITY_LIVE_REGION_POLITE else View.ACCESSIBILITY_LIVE_REGION_NONE
        shown.second.isIndeterminate = percent == null
        shown.second.progress = percent ?: 0
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private companion object {
        const val SCAN = 2
        const val ALERTS = 3
        const val BACKGROUND = 4
        // A short look at another app costs no new connection
        const val LEFT_MS = 60_000L
        const val RETURN_MS = 20_000L
    }
}
