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
import android.content.res.Configuration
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
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.URLUtil
import android.webkit.WebChromeClient
import android.webkit.WebStorage
import android.widget.FrameLayout
import android.widget.LinearLayout
import org.json.JSONObject
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/** The only window of the app: the viewer page, the app's own pages above it, and a line for messages below it. */
class MainActivity : Activity(), PageHost, OwnPageActions {
    private val store by lazy { HomeStore(this) }
    private val server by lazy {
        val outside = Outside(::pairedPhone, HomeLine.ForOutside(applicationContext), { LinePage(applicationContext, it) })
        HomeServer(store, HomeLine.appName, outside, ::homeWaitMs).apply {
            onSearchOutside = { runOnUiThread { searchesOutside() } }
            onOtherWay = { isOutside -> runOnUiThread { changeWay(isOutside) } }
        }
    }
    private val pairedHome: PairedHome by lazy { PairedHome(applicationContext, store) { runOnUiThread { ownView?.showPairing(pairedHome.status) } } }
    private val workers = Executors.newFixedThreadPool(6)
    private lateinit var frame: FrameLayout
    private lateinit var page: ViewerPage
    private lateinit var above: FrameLayout
    private lateinit var line: MessageLine
    private lateinit var theme: Theme
    private lateinit var parts: Parts
    // The page of the app itself that is open, and how it is drawn
    private var own: OwnPage? = null
    private var ownView: OwnPageView? = null
    // Whether the viewer shows its bar on top, which it does only after the login
    private var pageHasBar = false
    private var problem: HomeProblem? = null
    private var fullScreen: View? = null
    private var closeFullScreen: WebChromeClient.CustomViewCallback? = null
    private var waitingDownload: String? = null
    private var installAfterPermission = false
    private var runningDownloads = 0
    private val main = Handler(Looper.getMainLooper())
    private var leftAt: Long? = null
    private var isPairing = false
    private var isChangingAlerts = false
    // The words of the alert that was tapped, for a place where the viewer cannot be reached
    private var tappedAlert: String? = null

    // Lifecycle

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        theme = Theme.load(this)
        parts = Parts(Look.of(this, theme))
        page = ViewerPage(this, server, workers, this)
        line = MessageLine(this, parts) { paintBars() }
        above = FrameLayout(this).apply { addView(page) }
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(above, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            addView(line, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }
        frame = FrameLayout(this).apply { fitsSystemWindows = true; addView(column) }
        setContentView(frame)
        repaint()
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(networks)
        Updates.planDailyCheck(this)
        if (savedInstanceState == null) noteTappedAlert(intent)
        if (store.addresses.isEmpty() || store.key == null) show(OwnPage.Welcome) else openViewer(savedInstanceState?.getString("part"))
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
        Updates.onStep = { runOnUiThread { showUpdate() } }
        val installNow = installAfterPermission && packageManager.canRequestPackageInstalls()
        installAfterPermission = false
        if (installNow) install() else checkForUpdate(asked = false)
    }

    override fun onResume() {
        super.onResume()
        showUpdate()
    }

    override fun onStop() {
        Updates.appIsOpen = false
        Updates.onStep = null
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
            own is OwnPage.Settings -> closeOwnPage()
            own is OwnPage.Address -> show(OwnPage.Welcome)
            own != null -> finish()
            else -> page.back { finish() }
        }
    }

    /** Another network can have another device at the same address, so the server must prove itself again. */
    private val networks = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            HomeLine.networkChanged()
            server.networkChanged()
            runOnUiThread { openViewerAgain() }
        }

        override fun onLost(network: Network) = server.networkChanged()
    }

    // The look

    override fun onConfigurationChanged(changed: Configuration) {
        super.onConfigurationChanged(changed)
        repaint()
    }

    override fun lookOfPage(theme: String, hasBar: Boolean) {
        val chosen = Theme.ofName(theme)
        val isNew = chosen != this.theme
        this.theme = chosen
        pageHasBar = hasBar
        if (!isNew) return paintBars()
        Theme.save(this, chosen)
        repaint()
    }

    /** Draws in the chosen theme what the app itself shows. What was typed stays. */
    private fun repaint() {
        val look = Look.of(this, theme)
        if (Look.isDark(look) != Look.isDark(parts.look) || frame.background == null) {
            parts = Parts(look)
            frame.setBackgroundColor(look.getColor(R.color.bg))
            line.repaint(parts)
            val typed = ownView?.typed.orEmpty()
            when (val open = own) {
                is OwnPage.Address -> show(OwnPage.Address(typed.first()))
                is OwnPage.Settings -> show(open.copy(addresses = typed, pairing = pairedHome.status))
                null -> Unit
                else -> show(open)
            }
        }
        paintBars()
    }

    private fun paintBars() {
        val hasBar = ownView?.hasBar ?: pageHasBar
        Look.paintBars(window, parts.look, if (hasBar) R.color.surface else R.color.bg, if (line.visibility == View.VISIBLE) R.color.surface else R.color.bg)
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
        if (isDestroyed || own is OwnPage.Connecting) return
        if (problem != null) return openViewerAgain()
        say(if (isOutside) "You are now connected from outside." else "You are connected in your home network again.")
        page.beginAgain()
    }

    /** Does not take away the App settings while somebody types there. */
    private fun openViewerAgain() {
        if ((problem is NoAnswer || problem is OutsideProblem) && own !is OwnPage.Settings) openViewer(page.openPart)
    }

    // The viewer page

    private fun openViewer(part: String? = null) {
        problem = null
        server.tryAgain()
        show(OwnPage.Connecting())
        page.open(part)
    }

    private fun searchesOutside() {
        if (own !is OwnPage.Connecting) return
        own = OwnPage.Connecting(isOutside = true)
        ownView?.showSearchOutside()
    }

    override fun pageShown() {
        tappedAlert = null
        if (problem == null && store.key != null && own !is OwnPage.Settings) hideOwnPage()
    }

    override fun pageProblem(problem: HomeProblem) {
        if (store.key == null) return
        this.problem = problem
        // Somebody is just changing the address
        if (own is OwnPage.Settings) return
        val before = if (problem is OutsideProblem) "Your home does not answer in this network. From outside: " else ""
        show(
            OwnPage.NoHome(
                title = if (problem is WrongServer) "This is not your home" else "No connection",
                text = before + problem.message.orEmpty(),
                seenOutside = if (pairedHome.isPaired && problem is NoAnswer) pairedHome.status else null,
                alert = tappedAlert,
            )
        )
    }

    /** While home starts again after an update, the viewer waits by itself, so it stays open. */
    override fun outsideProblem(problem: OutsideProblem) {
        if (own == null && (problem.isLasting || server.pageIsOutside == true)) pageProblem(problem)
    }

    override fun pageCrashed() = recreate()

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

    override fun askForFingerprint(name: String, challenge: String, answer: (JSONObject) -> Unit) {
        val heard = { said: JSONObject -> if (!isDestroyed) answer(said) }
        val home = store.key
        if (Build.VERSION.SDK_INT < 28 || home == null) heard(JSONObject()) else Fingerprint.ask(this, name, home, challenge, heard)
    }

    override fun openFullScreen(view: View, close: WebChromeClient.CustomViewCallback) {
        fullScreen = view
        closeFullScreen = close
        frame.addView(view, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        Look.showBars(window, false)
    }

    override fun closeFullScreen() {
        fullScreen?.let { frame.removeView(it) }
        fullScreen = null
        closeFullScreen = null
        Look.showBars(window, true)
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
        if (asked) line.showProgress("Looking for a new version…")
        workers.execute {
            val result = runCatching {
                if (!asked && Updates.checkedRecently(app)) return@runCatching Updates.readyVersion(app)
                var shown = -1
                Updates.find(app) { version, percent ->
                    if (asked && percent != shown) runOnUiThread { line.showProgress("Loading version $version: $percent %", percent) }
                    shown = percent
                }
            }
            val needsTap = Updates.needsTap(app)
            runOnUiThread {
                val version = result.getOrNull()
                when {
                    isDestroyed -> Unit
                    // The update that somebody tapped has its own words
                    !asked && Updates.step != null -> Unit
                    version != null && (asked || needsTap) -> say("Version $version is ready.", stays = true, action = "Install") { install() }
                    asked && result.isFailure -> say("The check did not work: ${result.exceptionOrNull()?.message}")
                    asked -> say("This is the newest version.")
                }
            }
        }
    }

    /** Goes on with an update that was tapped, also after the app was covered or left. */
    private fun showUpdate() {
        if (isDestroyed) return
        val question = Updates.takeQuestion()
        val step = Updates.step
        when {
            question != null -> startActivity(question)
            step is Updates.Step.Failed -> say(step.words, stays = true, action = "Try again") { install() }
            step is Updates.Step.WithAndroid ->
                say("Android has not finished the update yet. It closes the app when it is done.", stays = true, action = "Try again") { install() }
        }
    }

    private fun install() {
        if (!packageManager.canRequestPackageInstalls()) {
            installAfterPermission = true
            startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName")))
            return
        }
        line.showProgress("Preparing the update. Confirm it when Android asks. The app then closes, and you open it again.")
        val app = applicationContext
        workers.execute {
            runCatching { Updates.install(app, asked = true) }.onFailure { runOnUiThread { say("The update was not installed: ${it.message}") } }
        }
    }

    // Pairing

    override fun scan() {
        @Suppress("DEPRECATION")
        startActivityForResult(Intent(this, ScanActivity::class.java), SCAN)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(request: Int, result: Int, data: Intent?) {
        if (request == SCAN && result == RESULT_OK) data?.getStringExtra(ScanActivity.LINK)?.let(::pair)
        if (request == BACKGROUND && AlertStore(this).isOn) Silence.plan(this)
        if (request == BACKGROUND) refreshSettings()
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
                    if (!knewHome && store.addresses.isNotEmpty()) openViewer() else if (own is OwnPage.Welcome || own is OwnPage.Address) openSettings() else refreshSettings()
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
        line.hideAfter(30_000)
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
        line.hideAfter(30_000)
    }

    /** Android asks the person itself. Only an app outside Google's shop may do this for such a purpose. */
    @SuppressLint("BatteryLife")
    override fun allowBackground() {
        val question = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName"))
        runCatching { startActivityForResult(question, BACKGROUND) }.onFailure {
            runCatching { startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)) }
        }
    }

    override fun turnOnAlerts() = turnOnAlerts(mayAsk = true)

    private fun turnOnAlerts(mayAsk: Boolean) {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED && mayAsk) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), ALERTS)
            return
        }
        if (!Alerts.canShow(this)) {
            say("Notifications are not allowed for this app.", stays = true, action = "Settings") { allowNotifications() }
            return
        }
        changeAlerts("Turning on alerts. Your home sends a first test, which can take a minute.", "Alerts are on.") { Alerts.turnOn(it) }
    }

    override fun turnOffAlerts() = changeAlerts("Turning off alerts…", "Alerts are off on this phone.") { Alerts.turnOff(it) }

    override fun allowNotifications() =
        startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))

    private fun changeAlerts(during: String, after: String, change: (Context) -> Unit) {
        if (isChangingAlerts) return
        isChangingAlerts = true
        line.showProgress(during)
        val app = applicationContext
        thread(name = "alert-change", isDaemon = true) {
            val error = runCatching { change(app) }.exceptionOrNull()
            runOnUiThread {
                isChangingAlerts = false
                if (isDestroyed) return@runOnUiThread
                say(if (error == null) after else (error as? AlertProblem)?.message ?: "That did not work. Try again later.")
                if (error == null && AlertStore(app).isOn) offerBackground("$after ")
                refreshSettings()
            }
        }
    }

    // The app's own pages

    private fun show(next: OwnPage) {
        val isNew = own?.javaClass != next.javaClass
        ownView?.let(above::removeView)
        own = next
        ownView = OwnPageView(parts, next, this).also { above.addView(it, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT)) }
        // The news of an open page do not make it blink
        if (isNew) ownView?.enter()
        // The page below cannot be seen, so a screen reader must not find it either
        page.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
        paintBars()
    }

    private fun hideOwnPage() {
        ownView?.let(above::removeView)
        own = null
        ownView = null
        page.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_AUTO
        paintBars()
    }

    override fun openSettings() = show(settingsNow(store.addresses))

    private fun settingsNow(addresses: List<String>) = OwnPage.Settings(
        addresses, pairedHome.isPaired, pairedHome.status, Alerts.state(this), BuildConfig.VERSION_NAME,
    )

    /** What was typed stays, because the news can come from something else. */
    private fun refreshSettings() {
        if (own is OwnPage.Settings) show(settingsNow(ownView?.typed.orEmpty()))
    }

    override fun closeOwnPage() = if (problem == null && page.url != null) hideOwnPage() else openViewer(page.openPart)

    override fun tryAgain() = openViewer(page.openPart)

    override fun typeAddress() = show(OwnPage.Address())

    override fun lookForVersion() = checkForUpdate(asked = true)

    override fun learn(typed: List<String>) {
        val filled = typed.filter { it.isNotEmpty() }
        val addresses = filled.map { text ->
            HomeAddress.parse(text) ?: run {
                ownView?.showFault("$text is not a usable address. Outside your home network, only addresses with https:// are allowed.")
                return
            }
        }.distinct()
        if (addresses.isEmpty()) {
            ownView?.showFault("Type the address that you open on your computer.")
            return
        }
        ownView?.showBusy(true)
        workers.execute {
            val error = runCatching { server.learn(addresses) }.exceptionOrNull()
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                ownView?.showBusy(false)
                if (error == null) openViewer(page.openPart) else ownView?.showFault(error.message)
            }
        }
    }

    override fun askToForget() = ask(
        "The app forgets the address, the server and your login. Your recordings stay on the server." +
            if (pairedHome.isPaired) " Also remove this phone in the viewer: Security, Paired devices." else "",
        title = "Forget this home?", yes = "Forget", deletes = true,
    ) { isSure ->
        if (isSure) workers.execute {
            pairedHome.forget()
            server.forgetHome()
            Fingerprint.forget()
            runOnUiThread {
                WebStorage.getInstance().deleteAllData()
                page.loadUrl("about:blank")
                problem = null
                lookOfPage("system", hasBar = false)
                show(OwnPage.Welcome)
            }
        }
    }

    override fun ask(question: String, answer: (Boolean) -> Unit) = ask(question, title = null, yes = "OK", deletes = false, answer)

    private fun ask(question: String, title: String?, yes: String, deletes: Boolean, answer: (Boolean) -> Unit) {
        val dialog = AlertDialog.Builder(parts.look).setTitle(title).setMessage(question)
            .setPositiveButton(yes) { _, _ -> answer(true) }
            .setNegativeButton("Cancel") { _, _ -> answer(false) }
            .setOnCancelListener { answer(false) }.show()
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setTextColor(parts.look.getColor(if (deletes) R.color.alert else R.color.text))
        for (button in listOf(AlertDialog.BUTTON_POSITIVE, AlertDialog.BUTTON_NEGATIVE)) dialog.getButton(button).isAllCaps = false
    }

    private fun say(words: String, stays: Boolean = false, action: String? = null, run: () -> Unit = {}) {
        if (!isDestroyed) line.say(words, stays, action, run)
    }

    private companion object {
        const val SCAN = 2
        const val ALERTS = 3
        const val BACKGROUND = 4
        // A short look at another app costs no new connection
        const val LEFT_MS = 60_000L
        const val RETURN_MS = 20_000L
    }
}
