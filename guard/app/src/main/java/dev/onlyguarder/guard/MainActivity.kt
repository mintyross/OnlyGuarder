package dev.onlyguarder.guard

import android.Manifest
import android.app.DownloadManager
import android.app.KeyguardManager
import android.content.ActivityNotFoundException
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.content.ServiceConnection
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.SurfaceTexture
import android.graphics.drawable.ColorDrawable
import android.hardware.display.DisplayManager
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.view.Surface
import android.view.TextureView
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.toArgb
import androidx.core.view.WindowCompat
import org.json.JSONException
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** Hosts the Compose Guard UI and binds its visible preview to the recording service. */
class MainActivity : ComponentActivity() {
    private val handler = Handler(Looper.getMainLooper())
    private val permissionLauncher = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { grants ->
        val allGranted = requiredPermissions().all { permission ->
            grants[permission] == true || checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED
        }
        if (allGranted) startRecording() else say("OnlyGuarder needs the camera and the microphone.", isAlert = true)
    }
    private val updatePrefs by lazy { getSharedPreferences("guard_update", MODE_PRIVATE) }
    private val downloadComplete = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val id = intent.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1L)
            // Android blocks an installer opened from the background, so onResume opens it then
            if (id == updatePrefs.getLong("download_id", -2L) && !lifecyclePaused) installFinishedDownload()
        }
    }

    // Live screen state. The binder exists only while the service runs and the app is open
    private var binder: GuardService.GuardBinder? = null
    private var bound = false
    private var visible = false
    private var lastStatus: GuardStatus? = null
    private var previewSurface: Surface? = null
    private var previewResolution = VideoResolution.DEFAULT
    private var activeScreen = SCREEN_SETUP
    private var composeReady = false
    private var lifecyclePaused = false
    private var theme = GuardTheme.SYSTEM
    private var dressedInDark: Boolean? = null
    private var openWindow: GuardUiWindow? = null
    private var message = ""
    private var messageIsAlert = false
    private var uiState by mutableStateOf(GuardUiState())
    private var updateStatus = GuardUiUpdateStatus.IDLE
    private var availableRelease: GuardRelease? = null
    private var blockedSinceMs = 0L
    // Shown as chosen until the server has stored it
    private var wantedSensitivity: MotionSensitivity? = null

    private lateinit var previewView: TextureView

    // The lock
    private var uiLockMode = GuardUiLockMode.NONE
    private var lockInput = ""
    private var lockConfirmInput = ""
    private var lockError = ""
    private var lockBusy = false
    // Whether a fingerprint opens the lock too, or null when this phone cannot do it
    private var fingerprint: Boolean? = null
    private var fingerprintQuestion: CancellationSignal? = null
    private var asksForFinger = false

    // The three steps of the setup
    private var serverUrl = ""
    private var guardId = ""
    private var pairingCode = ""
    private var nameInput = ""
    private var formError = ""
    private var formBusy = false
    private var wasRemoved = false
    // The name and room saved on the server, or null when they could not be read
    private var loadedSetup: GuardSetup? = null
    private var chosenRoomId: Int? = null

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, service: IBinder?) {
            binder = service as? GuardService.GuardBinder
            pushPreview()
            updateStatus()
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            binder = null
            updateStatus()
        }
    }

    private val refresh = object : Runnable {
        override fun run() {
            updateStatus()
            handler.postDelayed(this, REFRESH_MS)
        }
    }

    private val previewListener = object : TextureView.SurfaceTextureListener {
        override fun onSurfaceTextureAvailable(texture: SurfaceTexture, width: Int, height: Int) {
            attachPreview(texture)
        }

        // TextureView sets the buffer to the view size on every resize. The recording size is put back,
        // so the next camera session does not pick another shape. The running stream is not rebuilt.
        override fun onSurfaceTextureSizeChanged(texture: SurfaceTexture, width: Int, height: Int) {
            setPreviewBuffer(texture)
            applyPreviewTransform()
        }

        override fun onSurfaceTextureDestroyed(texture: SurfaceTexture): Boolean {
            binder?.setPreview(null)
            previewSurface?.release()
            previewSurface = null
            return true
        }

        override fun onSurfaceTextureUpdated(texture: SurfaceTexture) = Unit
    }

    // Turning the phone from one landscape side to the other changes no size and no configuration,
    // so only the display reports it
    private val displayListener = object : DisplayManager.DisplayListener {
        override fun onDisplayAdded(displayId: Int) = Unit
        override fun onDisplayRemoved(displayId: Int) = Unit
        override fun onDisplayChanged(displayId: Int) = refreshPreviewShape()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        showAfterRestart(intent)
        val filter = android.content.IntentFilter(DownloadManager.ACTION_DOWNLOAD_COMPLETE)
        // The broadcast comes from the download provider, another app, so a receiver that is not exported misses it.
        // The receiver acts only on the saved download id, after the download manager confirms the download.
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(downloadComplete, filter, RECEIVER_EXPORTED)
        else registerReceiver(downloadComplete, filter)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        theme = GuardTheme.load(this)
        previewView = TextureView(this).apply { surfaceTextureListener = previewListener }
        uiLockMode = if (GuardPasswordStore.hasPassword(this)) GuardUiLockMode.LOCKED else GuardUiLockMode.SET_PASSWORD
        if (uiLockMode == GuardUiLockMode.LOCKED) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        if (savedInstanceState != null) {
            restoreDraftState(savedInstanceState)
        } else if (GuardConfig.load(this).isComplete) {
            showLive()
        } else {
            showSetup()
        }
        checkForGuardUpdate(manual = false)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        showAfterRestart(intent)
    }

    /**
     * After a restart, the phone may show its lock screen. Android gives the camera only to an app that is visible,
     * so the app shows itself above it until the screen turns off. It shows no more than its own password screen there.
     */
    private fun showAfterRestart(intent: Intent?) {
        if (Build.VERSION.SDK_INT < 27 || !RecordingRestart.isRestart(intent)) return
        setShowWhenLocked(true)
        setTurnScreenOn(true)
    }

    /** Starts the service again when it should run but does not, and gives a service from the background its camera. */
    private fun resumeGuard() {
        if (activeScreen != SCREEN_LIVE && activeScreen != SCREEN_DEVICE) return
        if (!GuardConfig.load(this).isComplete || !GuardConfig.isServiceEnabled(this) || !mayRecord()) return
        GuardService.start(this)
    }

    private fun mayRecord(): Boolean = listOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO)
        .all { checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    override fun onResume() {
        super.onResume()
        lifecyclePaused = false
        fingerprint = GuardFingerprint.state(this)
        renderCompose()
        // Once each time the app comes to the front. The lock screen of the phone uses the finger for itself
        if (asksForFinger && !getSystemService(KeyguardManager::class.java).isKeyguardLocked) unlockWithFinger()
        asksForFinger = false
        resumeGuard()
        if (Build.VERSION.SDK_INT >= 26 && packageManager.canRequestPackageInstalls()) {
            updatePrefs.getString("pending_url", null)?.let { url ->
                updatePrefs.edit().remove("pending_url").apply()
                downloadGuardApk(url)
            }
        }
        installFinishedDownload()
    }

    /** Opens the installer once for a finished update download. Does nothing while it is still running. */
    private fun installFinishedDownload() {
        val savedId = updatePrefs.getLong("download_id", -1L)
        if (savedId < 0L) return
        val manager = getSystemService(DOWNLOAD_SERVICE) as DownloadManager
        manager.query(DownloadManager.Query().setFilterById(savedId)).use { cursor ->
            if (cursor.moveToFirst() && cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS)) == DownloadManager.STATUS_SUCCESSFUL) {
                updatePrefs.edit().remove("download_id").apply()
                val file = cursor.getString(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_LOCAL_URI))
                if (isGuardUpdate(file)) {
                    openDownloadedApk(savedId)
                } else {
                    manager.remove(savedId)
                    showUpdateProblem("The downloaded file is not a newer Guard app, so it was deleted. Nothing was installed.")
                }
            }
        }
    }

    /** Reads the app and version inside the file. Android itself checks the signature during the installation. */
    private fun isGuardUpdate(fileUri: String?): Boolean {
        val path = fileUri?.let { Uri.parse(it).path } ?: return false
        val file = packageManager.getPackageArchiveInfo(path, 0)
        val installed = packageManager.getPackageInfo(packageName, 0)
        return ReleaseUpdate.isUpdate(file?.packageName, file?.let(::versionOf), packageName, versionOf(installed))
    }

    @Suppress("DEPRECATION")
    private fun versionOf(info: PackageInfo): Long =
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else info.versionCode.toLong()

    override fun onDestroy() {
        runCatching { unregisterReceiver(downloadComplete) }
        super.onDestroy()
    }

    private fun checkForGuardUpdate(manual: Boolean) {
        val now = System.currentTimeMillis()
        if (!manual && now - updatePrefs.getLong("last_check", 0L) < 6 * 60 * 60 * 1000L) return
        updatePrefs.edit().putLong("last_check", now).apply()
        if (manual) {
            updateStatus = GuardUiUpdateStatus.CHECKING
            renderCompose()
        }
        Thread {
            val release = try {
                val connection = URL(ReleaseUpdate.RELEASES_URL).openConnection() as HttpURLConnection
                connection.connectTimeout = 8000
                connection.readTimeout = 8000
                connection.setRequestProperty("Accept", "application/vnd.github+json")
                connection.setRequestProperty("User-Agent", "OnlyGuarder-Android")
                if (connection.responseCode !in 200..299) null
                else ReleaseUpdate.parseNewest(connection.inputStream.bufferedReader().use { it.readText() })
            } catch (_: Exception) { null }
            val current = runCatching { versionOf(packageManager.getPackageInfo(packageName, 0)) }.getOrNull()
            runOnUiThread {
                when {
                    release == null || current == null -> {
                        updateStatus = if (manual) GuardUiUpdateStatus.FAILED else GuardUiUpdateStatus.IDLE
                        availableRelease = null
                    }
                    release.versionCode > current -> {
                        updateStatus = GuardUiUpdateStatus.AVAILABLE
                        availableRelease = release
                        if (!manual && openWindow == null) openWindow = GuardUiWindow.Update(release.tag, ReleaseUpdate.plainNotes(release.notes))
                    }
                    else -> {
                        updateStatus = if (manual) GuardUiUpdateStatus.CURRENT else GuardUiUpdateStatus.IDLE
                        availableRelease = null
                    }
                }
                renderCompose()
            }
        }.start()
    }

    private fun beginGuardUpdate(url: String) {
        if (Build.VERSION.SDK_INT >= 26 && !packageManager.canRequestPackageInstalls()) {
            updatePrefs.edit().putString("pending_url", url).apply()
            startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName")))
            return
        }
        downloadGuardApk(url)
    }

    private fun downloadGuardApk(url: String) {
        val request = DownloadManager.Request(Uri.parse(url))
            .setTitle("OnlyGuarder Guard update")
            .setDescription("Downloading the signed Guard APK")
            .setMimeType("application/vnd.android.package-archive")
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalFilesDir(this, android.os.Environment.DIRECTORY_DOWNLOADS, "onlyguarder-update.apk")
        val id = (getSystemService(DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
        updatePrefs.edit().putLong("download_id", id).apply()
    }

    private fun openDownloadedApk(id: Long) {
        val uri = (getSystemService(DOWNLOAD_SERVICE) as DownloadManager).getUriForDownloadedFile(id)
        if (uri == null) return
        val install = Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        try { startActivity(install) } catch (_: Exception) {
            showUpdateProblem("Android could not open the downloaded update. Install it from the GitHub Releases page.")
        }
    }

    private fun showUpdateProblem(text: String) {
        openWindow = GuardUiWindow.UpdateProblem(text)
        renderCompose()
    }

    private fun openReleases() {
        try { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/mintyross/OnlyGuarder/releases"))) } catch (_: ActivityNotFoundException) {
            say("This phone has no browser.", isAlert = true)
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(STATE_SCREEN, activeScreen)
        outState.putString(STATE_SERVER_URL, serverUrl)
        outState.putString(STATE_GUARD_ID, guardId)
        outState.putString(STATE_NAME_INPUT, nameInput)
        chosenRoomId?.let { outState.putInt(STATE_ROOM_ID, it) }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        // Also follows the phone from day to night
        refreshPreviewShape()
    }

    /** Matches the preview box and picture to the current turn of the display. */
    private fun refreshPreviewShape() {
        if (!composeReady) return
        previewView.post { applyPreviewTransform() }
        renderCompose()
    }

    override fun onStart() {
        super.onStart()
        visible = true
        if (uiLockMode == GuardUiLockMode.LOCKED) asksForFinger = true
        (getSystemService(Context.DISPLAY_SERVICE) as DisplayManager).registerDisplayListener(displayListener, handler)
        // The display can turn while the app is in the background
        refreshPreviewShape()
        if (GuardConfig.load(this).isComplete) bindGuard(create = false)
        // Waking from screen off keeps the existing SurfaceTexture without firing onSurfaceTextureAvailable again
        if (activeScreen == SCREEN_LIVE && uiLockMode == GuardUiLockMode.NONE && previewSurface == null && previewView.isAvailable) {
            previewView.surfaceTexture?.let { attachPreview(it) }
        }
        handler.post(refresh)
    }

    override fun onPause() {
        lifecyclePaused = true
        if (composeReady && GuardPasswordStore.hasPassword(this) && uiLockMode == GuardUiLockMode.NONE) {
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            uiLockMode = GuardUiLockMode.LOCKED
            // Whoever comes back at once finds the app locked, but Android never stopped it
            asksForFinger = true
            lockInput = ""
            lockConfirmInput = ""
            lockError = ""
            // A question that is still open must not wait for whoever unlocks the phone next
            if (openWindow == GuardUiWindow.StopService) openWindow = null
            binder?.setPreview(null)
            previewSurface?.release()
            previewSurface = null
            renderCompose()
        } else if (uiLockMode == GuardUiLockMode.SET_PASSWORD) {
            lockInput = ""
            lockConfirmInput = ""
            renderCompose()
        }
        super.onPause()
    }

    override fun onStop() {
        visible = false
        fingerprintQuestion?.cancel()
        if (Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(false)
            setTurnScreenOn(false)
        }
        handler.removeCallbacks(refresh)
        (getSystemService(Context.DISPLAY_SERVICE) as DisplayManager).unregisterDisplayListener(displayListener)
        // The camera preview is only shown while the app is open
        binder?.setPreview(null)
        previewSurface?.release()
        previewSurface = null
        unbindGuard()
        super.onStop()
    }

    // ---- Screens ----

    private fun showSetup(populateFromConfig: Boolean = true) {
        val config = GuardConfig.load(this)
        if (populateFromConfig) {
            serverUrl = config.serverUrl
            guardId = config.guardId
        }
        wasRemoved = !config.isComplete && (GuardConfig.takeRemovedNotice(this) || wasRemoved)
        formError = ""
        activeScreen = SCREEN_SETUP
        renderCompose()
    }

    private fun showLive() {
        activeScreen = SCREEN_LIVE
        updatePreviewResolution(GuardConfig.loadResolution(this))
        if (visible) {
            bindGuard(create = false)
            if (uiLockMode == GuardUiLockMode.NONE && previewSurface == null && previewView.isAvailable) {
                previewView.surfaceTexture?.let { attachPreview(it) }
            }
        }
        renderCompose()
        if (GuardConfig.load(this).isComplete) loadSetup { renderCompose() }
    }

    private fun restoreDraftState(saved: Bundle) {
        val screen = saved.getString(STATE_SCREEN)
        serverUrl = saved.getString(STATE_SERVER_URL, "")
        guardId = saved.getString(STATE_GUARD_ID, "")
        nameInput = saved.getString(STATE_NAME_INPUT, "")
        chosenRoomId = if (saved.containsKey(STATE_ROOM_ID)) saved.getInt(STATE_ROOM_ID) else null
        when (screen) {
            SCREEN_LIVE -> if (GuardConfig.load(this).isComplete) showLive() else showSetup(populateFromConfig = false)
            SCREEN_NAME -> {
                activeScreen = SCREEN_NAME
                renderCompose()
            }
            SCREEN_ROOM -> {
                activeScreen = SCREEN_ROOM
                renderCompose()
            }
            SCREEN_DEVICE -> {
                activeScreen = SCREEN_DEVICE
                renderCompose()
            }
            else -> showSetup(populateFromConfig = false)
        }
    }

    /** What was typed as the address, in the form that is saved. Without a scheme it is an address at home. */
    private fun typedAddress(): String {
        val typed = serverUrl.trim().trimEnd('/')
        return if (typed.isEmpty() || "://" in typed) typed else "http://$typed"
    }

    private fun onPairPressed() {
        val url = typedAddress()
        val id = guardId.trim()
        val code = pairingCode.trim()
        if (url.isBlank() || id.isBlank()) {
            showFormError("Enter the server and the guard id.")
            return
        }

        // With no new code, the saved pairing is reused when it belongs to the same server and guard
        val saved = GuardConfig.load(this)
        val canReuse = code.isEmpty() && saved.deviceToken.isNotBlank() &&
            saved.serverUrl == url && saved.guardId == id
        if (canReuse) {
            showNameStep()
            return
        }

        if (!Regex("\\d{6}").matches(code)) {
            showFormError("Enter the six digits of the pairing code.")
            return
        }
        pair(url, id, code)
    }

    private fun showFormError(text: String) {
        formError = text
        renderCompose()
    }

    /** Exchanges the code on a background thread, because the network may not be used on the main thread. */
    private fun pair(url: String, id: String, code: String) {
        formBusy = true
        showFormError("")
        Thread {
            var token: String? = null
            var error: String? = null
            try {
                token = Pairing.complete(url, id, code)
            } catch (e: Pairing.Rejected) {
                error = e.message
            } catch (e: IOException) {
                error = "The server does not answer. Check the address and the Wi-Fi."
            } catch (e: JSONException) {
                error = "The server sent an unexpected reply."
            }
            val paired = token
            runOnUiThread {
                formBusy = false
                pairingCode = ""
                if (paired != null) {
                    // Keeps the sensitivity the server last sent, so re-pairing does not reset it
                    val keep = GuardConfig.load(this).motionSensitivity
                    GuardConfig.save(this, GuardConfig(url, id, paired, keep))
                    wasRemoved = false
                    showNameStep()
                } else {
                    showFormError(error ?: "Pairing failed.")
                }
            }
        }.start()
    }

    // ---- Setup steps 2 and 3 ----

    private fun showNameStep() {
        loadedSetup = null
        nameInput = ""
        formError = ""
        formBusy = true
        activeScreen = SCREEN_NAME
        renderCompose()
        loadSetup {
            formBusy = false
            loadedSetup?.let { nameInput = it.label }
            if (loadedSetup == null) formError = "The server does not answer, so the saved name stays."
            renderCompose()
        }
    }

    private fun onNameNext() {
        formError = ""
        if (loadedSetup != null) {
            showRoomStep()
            return
        }
        formBusy = true
        renderCompose()
        loadSetup {
            formBusy = false
            showRoomStep()
        }
    }

    private fun showRoomStep() {
        chosenRoomId = loadedSetup?.roomId
        activeScreen = SCREEN_ROOM
        renderCompose()
    }

    private fun onSetupBack() {
        if (activeScreen == SCREEN_ROOM) {
            activeScreen = SCREEN_NAME
            formError = ""
            renderCompose()
        } else {
            showSetup()
        }
    }

    /** Saves the name and room, then starts recording. A failure is shown, but the phone still starts. */
    private fun onSaveSetupPressed() {
        val config = GuardConfig.load(this)
        val label = nameInput.trim().ifEmpty { null }
        val roomsKnown = loadedSetup != null
        val room = chosenRoomId
        formBusy = true
        renderCompose()
        Thread {
            val saved = try {
                ServerClient(config).sendSetup(label, roomsKnown, room)
            } catch (e: IOException) {
                false
            }
            runOnUiThread {
                formBusy = false
                showLive()
                ensurePermissionsThenStart()
                if (!saved) say("The name and room were not saved. Try again in Setup.", isAlert = true)
            }
        }.start()
    }

    /** Reads the saved name and room on a background thread. The callback runs on the main thread either way. */
    private fun loadSetup(then: () -> Unit) {
        val config = GuardConfig.load(this)
        Thread {
            val setup = try {
                ServerClient(config).fetchSetup()
            } catch (e: IOException) {
                null
            } catch (e: JSONException) {
                null
            }
            runOnUiThread {
                // Without an answer, what is known stays
                loadedSetup = setup ?: loadedSetup
                then()
            }
        }.start()
    }

    // ---- Live actions ----

    private fun onSensitivityPressed(level: MotionSensitivity) {
        val config = GuardConfig.load(this)
        if (!config.isComplete || level == config.motionSensitivity || wantedSensitivity != null) return
        wantedSensitivity = level
        renderCompose()
        // The phone applies the change only after the server has stored it, so the two never disagree
        Thread {
            // -1 means the server could not be reached at all
            val code = try {
                ServerClient(config).sendSensitivity(level)
            } catch (e: IOException) {
                -1
            }
            runOnUiThread {
                wantedSensitivity = null
                when (code) {
                    in 200..299 -> GuardConfig.save(this, config.copy(motionSensitivity = level))
                    -1 -> say("Not saved. The server does not answer.", isAlert = true)
                    else -> say("Not saved. The server refused it (HTTP $code) and may need an update.", isAlert = true)
                }
                renderCompose()
            }
        }.start()
    }

    private fun onAudioToggled(on: Boolean) {
        val guard = binder ?: return
        if (!guard.setLiveAudio(on)) say("Another app uses the microphone.", isAlert = true)
        updateStatus()
    }

    private fun onPrimaryGuardAction() {
        val guard = binder
        val status = lastStatus
        if (guard == null || status == null) ensurePermissionsThenStart()
        else guard.setPausedByOwner(!status.pausedByOwner)
    }

    private fun stopGuard() {
        val guard = binder ?: return
        guard.stopGuard()
        unbindGuard()
        updateStatus()
    }

    private fun onStopServicePressed() {
        if (binder == null || !GuardConfig.isServiceEnabled(this)) {
            ensurePermissionsThenStart()
            return
        }
        openWindow = GuardUiWindow.StopService
        renderCompose()
    }

    private fun onWindowConfirmed() {
        val window = openWindow
        openWindow = null
        renderCompose()
        when (window) {
            GuardUiWindow.StopService -> stopGuard()
            is GuardUiWindow.Update -> availableRelease?.let { beginGuardUpdate(it.apkUrl) }
            is GuardUiWindow.UpdateProblem -> openReleases()
            GuardUiWindow.ForgotPassword, null -> Unit
        }
    }

    private fun renderCompose() {
        if (!::previewView.isInitialized) return
        uiState = buildUiState()
        dressWindow(uiState.dark)
        if (composeReady) return
        composeReady = true
        setContent {
            GuardUi(uiState, callbacks, previewView)
        }
    }

    /** Gives the window behind the app and the signs in the bars of Android the colours of the theme. */
    private fun dressWindow(dark: Boolean) {
        if (dressedInDark == dark) return
        dressedInDark = dark
        val colors = if (dark) Palette.DARK else Palette.LIGHT
        window.setBackgroundDrawable(ColorDrawable(colors.bg.toArgb()))
        // The app draws behind the bars. Android 7 can only draw light signs at the bottom
        window.statusBarColor = Color.TRANSPARENT
        window.navigationBarColor = if (Build.VERSION.SDK_INT >= 26) Color.TRANSPARENT else Palette.DARK.bg.toArgb()
        if (Build.VERSION.SDK_INT >= 29) window.isNavigationBarContrastEnforced = false
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !dark
            isAppearanceLightNavigationBars = !dark
        }
    }

    private fun statusOf(current: GuardStatus?, config: GuardConfig): GuardUiStatus {
        val blocked = current != null && !current.pausedByOwner && !current.pausedInViewer && current.cameraBlocked
        if (!blocked) blockedSinceMs = 0L
        else if (blockedSinceMs == 0L) blockedSinceMs = SystemClock.elapsedRealtime()
        return when {
            current == null -> if (config.isComplete && GuardConfig.isServiceEnabled(this) && mayRecord()) GuardUiStatus.STARTING else GuardUiStatus.STOPPED
            current.pausedByOwner -> GuardUiStatus.PAUSED_BY_OWNER
            current.pausedInViewer -> GuardUiStatus.PAUSED_IN_VIEWER
            current.phoneFull -> GuardUiStatus.PHONE_FULL
            // A camera that has only just been opened gives nothing either
            blocked -> if (SystemClock.elapsedRealtime() - blockedSinceMs < CAMERA_OPENS_MS) GuardUiStatus.STARTING else GuardUiStatus.CAMERA_BLOCKED
            current.recording -> GuardUiStatus.RECORDING
            !PowerPolicy.shouldRecord(current.batteryPercent, current.charging) -> GuardUiStatus.PAUSED_BY_BATTERY
            else -> GuardUiStatus.STARTING
        }
    }

    private fun lastContactText(atMs: Long): String {
        val date = java.util.Date(atMs)
        return if (android.text.format.DateUtils.isToday(atMs)) android.text.format.DateFormat.getTimeFormat(this).format(date)
        else java.text.DateFormat.getDateTimeInstance(java.text.DateFormat.SHORT, java.text.DateFormat.SHORT).format(date)
    }

    /** Whether the typed address and id would make this phone another camera, which deletes what was not sent. */
    private fun wouldDropFootage(config: GuardConfig): Boolean {
        val typed = GuardConfig(typedAddress(), guardId.trim(), "")
        if (typed.serverUrl.isEmpty() || typed.guardId.isEmpty()) return false
        val isAnother = config.isComplete && (config.serverUrl != typed.serverUrl || config.guardId != typed.guardId)
        return isAnother || GuardConfig.hasForeignRecordings(this, typed)
    }

    private fun buildUiState(): GuardUiState {
        val config = GuardConfig.load(this)
        val current = lastStatus ?: binder?.status()
        val setup = loadedSetup
        val night = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        val previewFrame = PreviewFit.uprightFrame(
            previewResolution.width, previewResolution.height, sensorOrientation, displayRotation() * 90,
        )
        return GuardUiState(
            screen = when (activeScreen) {
                SCREEN_DEVICE -> GuardUiScreen.DEVICE
                SCREEN_LIVE -> GuardUiScreen.GUARD
                else -> GuardUiScreen.SETUP
            },
            dark = theme.isDark(night),
            theme = theme,
            status = statusOf(current, config),
            moving = current?.moving == true,
            server = when (current?.serverReachable) {
                true -> GuardUiServer.CONNECTED
                false -> GuardUiServer.SILENT
                null -> GuardUiServer.UNKNOWN
            },
            lastContact = current?.lastServerContactAtMs?.let(::lastContactText).orEmpty(),
            waitingToSend = current?.queued ?: 0,
            cameraName = setup?.label?.takeIf { it.isNotBlank() } ?: config.guardId,
            roomName = setup?.rooms?.firstOrNull { it.first == setup.roomId }?.second.orEmpty(),
            motionScore = current?.motionScore ?: 0.0,
            sensitivity = wantedSensitivity ?: config.motionSensitivity,
            resolution = GuardConfig.loadResolution(this),
            actualResolution = current?.takeIf { it.recording }?.resolution,
            audioEnabled = current?.liveAudio == true,
            serviceRunning = binder != null && GuardConfig.isServiceEnabled(this),
            previewFrameWidth = previewFrame.width,
            previewFrameHeight = previewFrame.height,
            paired = config.isComplete,
            removed = wasRemoved,
            pairingStep = when (activeScreen) {
                SCREEN_NAME -> 2
                SCREEN_ROOM -> 3
                else -> 1
            },
            serverUrl = serverUrl,
            guardId = guardId,
            pairingCode = pairingCode,
            pairingName = nameInput,
            rooms = setup?.let { known -> listOf(GuardUiRoom(null, "No room")) + known.rooms.map { GuardUiRoom(it.first, it.second) } },
            pairingRoom = chosenRoomId,
            dropsFootage = activeScreen == SCREEN_SETUP && wouldDropFootage(config),
            formError = formError,
            formBusy = formBusy,
            appVersion = runCatching { packageManager.getPackageInfo(packageName, 0).versionName }.getOrNull().orEmpty(),
            androidVersion = Build.VERSION.RELEASE,
            battery = current?.let { "${it.batteryPercent}%${if (it.charging) ", charging" else ""}" }.orEmpty(),
            cameraAllowed = checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED,
            microphoneAllowed = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED,
            missingForRestart = RestartSettings.missing(this),
            updateStatus = updateStatus,
            updateVersion = availableRelease?.tag.orEmpty(),
            updateNotes = availableRelease?.let { ReleaseUpdate.plainNotes(it.notes) }.orEmpty(),
            lockMode = uiLockMode,
            lockValue = lockInput,
            lockConfirmValue = lockConfirmInput,
            lockError = lockError,
            lockBusy = lockBusy,
            fingerprint = fingerprint,
            window = openWindow,
            message = message,
            messageIsAlert = messageIsAlert,
        )
    }

    private val callbacks = GuardUiCallbacks(
        onNavigate = { screen ->
            when (screen) {
                GuardUiScreen.GUARD -> if (GuardConfig.load(this).isComplete) showLive() else say("Pair this phone first.")
                GuardUiScreen.SETUP -> showSetup()
                GuardUiScreen.DEVICE -> {
                    activeScreen = SCREEN_DEVICE
                    renderCompose()
                }
            }
        },
        onPauseResume = { onPrimaryGuardAction() },
        onStopService = { onStopServicePressed() },
        onOpenRestartSetting = { RestartSettings.open(this, it) },
        onAudioChanged = { onAudioToggled(it) },
        onSensitivityChanged = { onSensitivityPressed(it) },
        onResolutionChanged = { onResolutionPressed(it) },
        onThemeChanged = { theme = it; GuardTheme.save(this, it); renderCompose() },
        onServerUrlChanged = { serverUrl = it; renderCompose() },
        onGuardIdChanged = { guardId = it; renderCompose() },
        onPairingCodeChanged = { typed -> pairingCode = typed.filter { it in '0'..'9' }.take(6); renderCompose() },
        onPairingNameChanged = { nameInput = it; renderCompose() },
        onPairingRoomChanged = { chosenRoomId = it; renderCompose() },
        onPair = {
            if (!formBusy) when (activeScreen) {
                SCREEN_SETUP -> onPairPressed()
                SCREEN_NAME -> onNameNext()
                else -> onSaveSetupPressed()
            }
        },
        onSetupBack = { onSetupBack() },
        onChangeNameAndRoom = { showNameStep() },
        onCheckUpdates = { checkForGuardUpdate(manual = true) },
        onInstallUpdate = { availableRelease?.let { beginGuardUpdate(it.apkUrl) } },
        onLockValueChanged = { lockInput = it; lockError = ""; renderCompose() },
        onLockConfirmChanged = { lockConfirmInput = it; lockError = ""; renderCompose() },
        onLockSubmit = {
            if (!lockBusy) if (uiLockMode == GuardUiLockMode.SET_PASSWORD) submitLockPassword() else verifyLockPassword()
        },
        onForgotPassword = { openWindow = GuardUiWindow.ForgotPassword; renderCompose() },
        onFingerprint = { unlockWithFinger() },
        onFingerprintChanged = { onFingerprintToggled(it) },
        onWindowConfirmed = { onWindowConfirmed() },
        onWindowClosed = { openWindow = null; renderCompose() },
        onMessageClosed = { say("") },
    )

    private fun showLockError(text: String) {
        lockError = text
        lockBusy = false
        renderCompose()
    }

    private fun submitLockPassword() {
        val password = lockInput
        if (password.length < 8) return showLockError("The password must be at least 8 characters.")
        if (password != lockConfirmInput) return showLockError("The two passwords are not the same.")
        lockBusy = true
        renderCompose()
        Thread {
            val result = runCatching { GuardPasswordStore.setPassword(this, password) }
            runOnUiThread {
                if (result.isSuccess) {
                    lockInput = ""
                    lockConfirmInput = ""
                    lockError = ""
                    lockBusy = false
                    uiLockMode = if (lifecyclePaused) GuardUiLockMode.LOCKED else GuardUiLockMode.NONE
                    if (uiLockMode == GuardUiLockMode.LOCKED) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
                    else window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                    renderCompose()
                    if (visible && activeScreen == SCREEN_LIVE && previewSurface == null && previewView.isAvailable) {
                        previewView.surfaceTexture?.let { attachPreview(it) }
                    }
                } else {
                    showLockError("The password could not be saved. Try again.")
                }
            }
        }.start()
    }

    private fun verifyLockPassword() {
        val password = lockInput
        lockInput = ""
        lockError = ""
        lockBusy = true
        renderCompose()
        Thread {
            // Whatever is typed on the locked screen, it must never end the app, because recording would end with it
            val valid = runCatching { GuardPasswordStore.verifyPassword(this, password) }.getOrDefault(false)
            runOnUiThread {
                if (valid) openLock() else showLockError("Wrong password.")
            }
        }.start()
    }

    private fun openLock() {
        if (!lifecyclePaused) {
            uiLockMode = GuardUiLockMode.NONE
            window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
        lockInput = ""
        lockError = ""
        lockBusy = false
        renderCompose()
        if (visible && activeScreen == SCREEN_LIVE && previewSurface == null && previewView.isAvailable) {
            previewView.surfaceTexture?.let { attachPreview(it) }
        }
    }

    private fun unlockWithFinger() {
        if (fingerprint != true || uiLockMode != GuardUiLockMode.LOCKED) return
        askForFinger(turnsOn = false) { problem ->
            // The question may have been answered after the app was left and locked again
            if (problem == null) { if (uiLockMode == GuardUiLockMode.LOCKED) openLock() }
            else if (problem.isNotEmpty() && uiLockMode == GuardUiLockMode.LOCKED) showLockError(problem)
        }
    }

    private fun onFingerprintToggled(on: Boolean) {
        if (!on) {
            GuardFingerprint.turnOff()
            fingerprint = GuardFingerprint.state(this)
            renderCompose()
            return
        }
        askForFinger(turnsOn = true) { problem -> if (!problem.isNullOrEmpty()) say(problem, isAlert = true) }
    }

    private fun askForFinger(turnsOn: Boolean, onEnd: (String?) -> Unit) {
        fingerprintQuestion?.cancel()
        val question = CancellationSignal().also { fingerprintQuestion = it }
        GuardFingerprint.ask(this, turnsOn, question) { problem ->
            if (isDestroyed) return@ask
            if (fingerprintQuestion === question) fingerprintQuestion = null
            fingerprint = GuardFingerprint.state(this)
            onEnd(problem)
            renderCompose()
        }
    }

    // ---- Service connection ----

    private fun bindGuard(create: Boolean) {
        if (bound) return
        val flags = if (create) Context.BIND_AUTO_CREATE else 0
        bound = bindService(Intent(this, GuardService::class.java), connection, flags)
    }

    private fun unbindGuard() {
        if (bound) {
            unbindService(connection)
        }
        bound = false
        binder = null
    }

    private fun attachPreview(texture: SurfaceTexture) {
        setPreviewBuffer(texture)
        previewSurface?.release()
        previewSurface = Surface(texture)
        pushPreview()
        applyPreviewTransform()
    }

    private fun setPreviewBuffer(texture: SurfaceTexture) {
        texture.setDefaultBufferSize(previewResolution.width, previewResolution.height)
    }

    @Suppress("DEPRECATION")
    private fun displayRotation(): Int =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) display?.rotation ?: Surface.ROTATION_0
        else windowManager.defaultDisplay.rotation

    /** Keeps the live preview upright and undistorted for the view's size and the turn of the display. */
    private fun applyPreviewTransform() {
        if (!::previewView.isInitialized) return
        val values = PreviewFit.transform(
            previewView.width, previewView.height,
            previewResolution.width, previewResolution.height,
            sensorOrientation, displayRotation() * 90,
        )
        previewView.setTransform(Matrix().apply { setValues(values) })
    }

    // How the back camera is mounted on the phone, which never changes
    private val sensorOrientation: Int by lazy {
        runCatching {
            val manager = getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val ids = manager.cameraIdList
            val backCamera = ids.firstOrNull { id ->
                manager.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
            } ?: ids.first()
            manager.getCameraCharacteristics(backCamera).get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
        }.getOrDefault(90)
    }

    private fun pushPreview() {
        binder?.setPreview(previewSurface)
    }

    // ---- Permissions and start ----

    private fun ensurePermissionsThenStart() {
        val missing = requiredPermissions().filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isEmpty()) {
            startRecording()
        } else {
            permissionLauncher.launch(missing.toTypedArray())
        }
    }

    private fun startRecording() {
        GuardService.start(this)
        bindGuard(create = true)
        updateStatus()
    }

    private fun requiredPermissions(): List<String> {
        val permissions = mutableListOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33) {
            permissions.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        return permissions
    }

    // ---- Display ----

    private fun updateStatus() {
        if (!composeReady) return
        // The phone was removed at home while the camera was shown, so the pairing takes over
        if (activeScreen == SCREEN_LIVE && !GuardConfig.load(this).isComplete) {
            showSetup()
            return
        }
        val current = binder?.status()
        lastStatus = current
        // The phone can refuse a larger size and record at 480p instead
        if (current != null) updatePreviewResolution(current.resolution)
        renderCompose()
    }

    private fun onResolutionPressed(choice: VideoResolution) {
        val guard = binder
        if (guard != null) guard.setResolution(choice) else GuardConfig.saveResolution(this, choice)
        updatePreviewResolution(choice)
        renderCompose()
    }

    /** Switches the preview to the recording size. */
    private fun updatePreviewResolution(resolution: VideoResolution) {
        if (resolution == previewResolution) return
        previewResolution = resolution
        // A new buffer size needs a new surface, so the camera session is rebuilt with that size
        if (visible && previewView.isAvailable) previewView.surfaceTexture?.let { attachPreview(it) }
    }

    private val closeMessage = Runnable { say("") }

    /** Shows a short message over the screen. It goes away by itself. */
    private fun say(text: String, isAlert: Boolean = false) {
        handler.removeCallbacks(closeMessage)
        message = text
        messageIsAlert = isAlert
        if (text.isNotEmpty()) handler.postDelayed(closeMessage, if (isAlert) 10_000 else 5_000)
        renderCompose()
    }

    companion object {
        private const val REFRESH_MS = 500L
        private const val CAMERA_OPENS_MS = 4_000L
        private const val SCREEN_SETUP = "setup"
        private const val SCREEN_NAME = "name"
        private const val SCREEN_ROOM = "room"
        private const val SCREEN_LIVE = "live"
        private const val SCREEN_DEVICE = "device"
        private const val STATE_SCREEN = "screen"
        private const val STATE_SERVER_URL = "server_url"
        private const val STATE_GUARD_ID = "guard_id"
        private const val STATE_NAME_INPUT = "name_input"
        private const val STATE_ROOM_ID = "room_id"
    }
}
