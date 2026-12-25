package dev.onlyguarder.guard

import android.Manifest
import android.app.Activity
import android.app.DownloadManager
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.SurfaceTexture
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.Settings
import android.text.InputFilter
import android.text.InputType
import android.util.Size
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONException
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.Locale

/** Hosts the Compose Guard UI and binds its visible preview to the recording service. */
class MainActivity : ComponentActivity() {
    private val handler = Handler(Looper.getMainLooper())
    private val permissionLauncher = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { grants ->
        val allGranted = requiredPermissions().all { permission ->
            grants[permission] == true || checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED
        }
        if (allGranted) startRecording() else showMessage("Camera and microphone permissions are needed.", error = true)
    }
    private val updatePrefs by lazy { getSharedPreferences("guard_update", MODE_PRIVATE) }
    private val downloadComplete = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val id = intent.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1L)
            if (id == updatePrefs.getLong("download_id", -2L)) openDownloadedApk(id)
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
    private var uiMessage = ""
    private var uiMessageError = false
    private var uiLockMode = GuardUiLockMode.NONE
    private var uiState by mutableStateOf(GuardUiState())
    private var updateStatus = GuardUiUpdateStatus.IDLE
    private var updateDetail = ""
    private var availableRelease: GuardRelease? = null

    private lateinit var liveRoot: View
    private lateinit var setupRoot: View
    private lateinit var previewView: TextureView
    private lateinit var statusLine: TextView
    private lateinit var meterView: MotionMeterView
    private lateinit var meterText: TextView
    private lateinit var messageLine: TextView
    private lateinit var audioSwitch: Switch
    private lateinit var pauseButton: Button
    private lateinit var serviceButton: Button
    private val sensitivityButtons = LinkedHashMap<MotionSensitivity, Button>()
    private lateinit var previewFrame: FrameLayout
    private lateinit var previewArea: FrameLayout
    private lateinit var leftColumn: LinearLayout
    private lateinit var controlsScroll: ScrollView
    private lateinit var livePanel: LinearLayout
    private lateinit var liveScroll: ScrollView
    private lateinit var resolutionNote: TextView
    private val resolutionButtons = LinkedHashMap<VideoResolution, Button>()

    // Setup screen state
    private lateinit var serverUrl: EditText
    private lateinit var guardId: EditText
    private lateinit var pairingCode: EditText
    private lateinit var setupStatus: TextView
    private lateinit var pairButton: Button
    private lateinit var backButton: Button

    // Setup steps after pairing: step 2 names the camera, step 3 picks its room
    private lateinit var nameRoot: View
    private lateinit var roomRoot: View
    private lateinit var nameInput: EditText
    private lateinit var nameStatus: TextView
    private lateinit var roomList: LinearLayout
    private lateinit var roomStatus: TextView
    private val roomButtons = LinkedHashMap<Int?, Button>()
    // The name and room saved on the server, or null when they could not be read
    private var loadedSetup: GuardSetup? = null
    private var chosenRoomId: Int? = null

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, service: IBinder?) {
            binder = service as? GuardService.GuardBinder
            pushPreview()
            updateControls()
            updateStatus()
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            binder = null
            updateControls()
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

        // The buffer size is fixed when a surface is attached. A layout change only moves the picture,
        // because resizing a buffer that the camera is writing to stops the preview stream.
        override fun onSurfaceTextureSizeChanged(texture: SurfaceTexture, width: Int, height: Int) {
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

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val filter = android.content.IntentFilter(DownloadManager.ACTION_DOWNLOAD_COMPLETE)
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(downloadComplete, filter, RECEIVER_NOT_EXPORTED)
        else registerReceiver(downloadComplete, filter)
        window.statusBarColor = BACKGROUND
        window.navigationBarColor = BACKGROUND
        setupRoot = buildSetupScreen()
        nameRoot = buildNameScreen()
        roomRoot = buildRoomScreen()
        liveRoot = buildLiveScreen()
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

    override fun onResume() {
        super.onResume()
        lifecyclePaused = false
        if (Build.VERSION.SDK_INT >= 26 && packageManager.canRequestPackageInstalls()) {
            updatePrefs.getString("pending_url", null)?.let { url ->
                updatePrefs.edit().remove("pending_url").apply()
                downloadGuardApk(url)
            }
        }
        val savedId = updatePrefs.getLong("download_id", -1L)
        if (savedId >= 0L) {
            val manager = getSystemService(DOWNLOAD_SERVICE) as DownloadManager
            manager.query(DownloadManager.Query().setFilterById(savedId)).use { cursor ->
                if (cursor.moveToFirst() && cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS)) == DownloadManager.STATUS_SUCCESSFUL) {
                    updatePrefs.edit().remove("download_id").apply()
                    openDownloadedApk(savedId)
                }
            }
        }
    }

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
            updateDetail = "Contacting GitHub Releases."
            renderCompose()
        }
        Thread {
            val release = try {
                val connection = URL("https://api.github.com/repos/mintyross/OnlyGuarder/releases/latest").openConnection() as HttpURLConnection
                connection.connectTimeout = 8000
                connection.readTimeout = 8000
                connection.setRequestProperty("Accept", "application/vnd.github+json")
                connection.setRequestProperty("User-Agent", "OnlyGuarder-Android")
                if (connection.responseCode !in 200..299) null
                else ReleaseUpdate.parseLatest(connection.inputStream.bufferedReader().use { it.readText() })
            } catch (_: Exception) { null }
            val current = runCatching {
                if (Build.VERSION.SDK_INT >= 28) packageManager.getPackageInfo(packageName, 0).longVersionCode
                else packageManager.getPackageInfo(packageName, 0).versionCode.toLong()
            }.getOrNull()
            runOnUiThread {
                when {
                    release == null || current == null -> {
                        updateStatus = if (manual) GuardUiUpdateStatus.FAILED else GuardUiUpdateStatus.IDLE
                        updateDetail = if (manual) "Could not verify the latest release. Check the connection and try again." else ""
                        availableRelease = null
                    }
                    release.versionCode > current -> {
                        updateStatus = GuardUiUpdateStatus.AVAILABLE
                        updateDetail = "${release.tag}\n${release.notes.ifBlank { "Release notes are not available." }}"
                        availableRelease = release
                        if (!manual) {
                            android.app.AlertDialog.Builder(this)
                                .setTitle("Guard update ${release.tag}")
                                .setMessage(release.notes.ifBlank { "A newer Guard app is available on GitHub." } + "\n\nAndroid will ask you to confirm installation.")
                                .setNegativeButton("Later", null)
                                .setPositiveButton("Download and install") { _, _ -> beginGuardUpdate(release.apkUrl) }
                                .show()
                        }
                    }
                    else -> {
                        updateStatus = if (manual) GuardUiUpdateStatus.CURRENT else GuardUiUpdateStatus.IDLE
                        updateDetail = if (manual) {
                            val installedName = packageManager.getPackageInfo(packageName, 0).versionName.orEmpty()
                            "Installed version $installedName is current."
                        } else ""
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
            android.app.AlertDialog.Builder(this).setMessage("Android could not open the downloaded update. Install it from the GitHub Releases page.")
                .setPositiveButton("Open Releases") { _, _ -> startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/mintyross/OnlyGuarder/releases"))) }
                .setNegativeButton("Close", null).show()
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(STATE_SCREEN, activeScreen)
        outState.putString(STATE_SERVER_URL, serverUrl.text.toString())
        outState.putString(STATE_GUARD_ID, guardId.text.toString())
        outState.putString(STATE_NAME_INPUT, nameInput.text.toString())
        chosenRoomId?.let { outState.putInt(STATE_ROOM_ID, it) }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (activeScreen == SCREEN_LIVE) {
            applyLiveLayout()
            previewView.post { applyPreviewTransform() }
            renderCompose()
        }
    }

    override fun onStart() {
        super.onStart()
        visible = true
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
            lockInput = ""
            lockConfirmInput = ""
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
        handler.removeCallbacks(refresh)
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
            serverUrl.setText(config.serverUrl)
            guardId.setText(config.guardId)
        }
        backButton.visibility = if (config.isComplete) View.VISIBLE else View.GONE
        val removed = GuardConfig.takeRemovedNotice(this)
        setupStatus.text = when {
            removed -> "The owner removed this phone from the server. Enter a new pairing code to connect it again."
            config.isComplete -> "Paired. Enter a new code only to pair with another server."
            else -> "Not paired. Enter a pairing code from the server owner."
        }
        uiMessage = setupStatus.text.toString()
        uiMessageError = removed
        activeScreen = SCREEN_SETUP
        renderCompose()
    }

    private fun showLive() {
        activeScreen = SCREEN_LIVE
        val chosen = GuardConfig.loadResolution(this)
        applyLiveLayout()
        updatePreviewSize(chosen)
        updateResolutionButtons(chosen)
        updateSensitivityButtons()
        updateControls()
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
        serverUrl.setText(saved.getString(STATE_SERVER_URL, ""))
        guardId.setText(saved.getString(STATE_GUARD_ID, ""))
        pairingCode.setText("")
        nameInput.setText(saved.getString(STATE_NAME_INPUT, ""))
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

    private fun buildNameScreen(): View {
        nameInput = styledEdit("Camera name, e.g. Kitchen window")
        nameStatus = textView("", 14f, MUTED)
        val column = screenColumn()
        column.addView(textView("Step 2 of 3: name this camera", 22f, TEXT))
        column.addView(textView("Optional. The name is shown in the viewer and the admin panel.", 14f, MUTED), matchWidth(top = 8))
        column.addView(nameInput, matchWidth(top = 16))
        column.addView(button("Next") { onNameNext() }, matchWidth(top = 12))
        column.addView(button("Back to pairing") { showSetup() }, matchWidth(top = 8))
        column.addView(nameStatus, matchWidth(top = 12))
        return ScrollView(this).apply {
            setBackgroundColor(BACKGROUND)
            addView(column)
        }
    }

    private fun buildRoomScreen(): View {
        roomList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        roomStatus = textView("", 14f, MUTED)
        val column = screenColumn()
        column.addView(textView("Step 3 of 3: choose the room", 22f, TEXT))
        column.addView(textView("The room decides which camera the room card shows.", 14f, MUTED), matchWidth(top = 8))
        column.addView(roomList, matchWidth(top = 12))
        column.addView(roomStatus, matchWidth(top = 8))
        column.addView(button("Save and start") { onSaveSetupPressed() }, matchWidth(top = 16))
        column.addView(button("Back") {
            activeScreen = SCREEN_NAME
            renderCompose()
        }, matchWidth(top = 8))
        return ScrollView(this).apply {
            setBackgroundColor(BACKGROUND)
            addView(column)
        }
    }

    private fun buildSetupScreen(): View {
        serverUrl = styledEdit("Server, e.g. http://192.168.1.50:8000").apply {
            inputType = InputType.TYPE_TEXT_VARIATION_URI
        }
        guardId = styledEdit("Guard id")
        pairingCode = styledEdit("Pairing code (6 digits)").apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            filters = arrayOf<InputFilter>(InputFilter.LengthFilter(6))
        }
        setupStatus = textView("", 14f, MUTED)
        pairButton = button("Pair and continue") { onPairPressed() }
        backButton = button("Back to the live view") { showLive() }

        val column = screenColumn()
        column.addView(textView("Step 1 of 3: pair this phone", 22f, TEXT))
        column.addView(serverUrl, matchWidth(top = 16))
        column.addView(guardId, matchWidth(top = 8))
        column.addView(pairingCode, matchWidth(top = 8))
        column.addView(pairButton, matchWidth(top = 12))
        column.addView(backButton, matchWidth(top = 8))
        column.addView(setupStatus, matchWidth(top = 12))
        return ScrollView(this).apply {
            setBackgroundColor(BACKGROUND)
            addView(column)
        }
    }

    private fun buildLiveScreen(): View {
        statusLine = textView("", 14f, MUTED)
        // TextureView cannot take a background color, so a black frame sits behind it
        previewView = TextureView(this).apply {
            surfaceTextureListener = previewListener
        }
        previewFrame = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(previewView, FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            ))
        }
        // The space around the frame shows the screen background. updatePreviewSize places the frame inside it
        previewArea = FrameLayout(this).apply {
            setBackgroundColor(BACKGROUND)
            addView(previewFrame, FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ))
            // The area's size is known only after layout, so the frame is sized again whenever the area changes
            addOnLayoutChangeListener { _, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom ->
                if (right - left != oldRight - oldLeft || bottom - top != oldBottom - oldTop) {
                    post { updatePreviewSize(previewResolution) }
                }
            }
        }
        // The status line and the preview share one column, which keeps the preview's parent when the phone turns
        leftColumn = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(statusLine, matchWidth(top = 4))
            addView(previewArea, matchWidth(top = 12))
        }

        // The controls form one scrollable panel: beside the preview in landscape, below it in portrait
        val controls = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }

        meterView = MotionMeterView(this)
        controls.addView(meterView, matchWidth(top = 12, height = dp(14)))
        meterText = textView("", 13f, MUTED)
        controls.addView(meterText, matchWidth(top = 4))

        controls.addView(textView("Sensitivity of this phone", 14f, MUTED), matchWidth(top = 16))
        val sensitivityRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for (level in MotionSensitivity.values()) {
            val levelButton = button(level.label()) { onSensitivityPressed(level) }
            sensitivityButtons[level] = levelButton
            sensitivityRow.addView(levelButton, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(2), 0, dp(2), 0)
            })
        }
        controls.addView(sensitivityRow, matchWidth(top = 6))

        controls.addView(textView("Recording size", 14f, MUTED), matchWidth(top = 16))
        val resolutionRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for (choice in VideoResolution.values()) {
            val choiceButton = button(choice.label) { onResolutionPressed(choice) }
            resolutionButtons[choice] = choiceButton
            resolutionRow.addView(choiceButton, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(2), 0, dp(2), 0)
            })
        }
        controls.addView(resolutionRow, matchWidth(top = 6))
        resolutionNote = textView("", 13f, MUTED)
        controls.addView(resolutionNote, matchWidth(top = 4))

        audioSwitch = Switch(this).apply {
            text = "Live audio"
            setTextColor(TEXT)
            setOnCheckedChangeListener { _, checked -> onAudioToggled(checked) }
        }
        controls.addView(audioSwitch, matchWidth(top = 16))

        pauseButton = button("Pause recording") { onPausePressed() }
        controls.addView(pauseButton, matchWidth(top = 12))
        serviceButton = button("Stop service") { onServicePressed() }
        controls.addView(serviceButton, matchWidth(top = 8))
        controls.addView(button("Change pairing") { showSetup() }, matchWidth(top = 16))

        messageLine = textView("", 14f, MUTED)
        controls.addView(messageLine, matchWidth(top = 12))

        controlsScroll = ScrollView(this).apply {
            setBackgroundColor(BACKGROUND)
            addView(controls)
        }
        livePanel = LinearLayout(this).apply {
            setPadding(dp(16), dp(16), dp(16), dp(24))
            setBackgroundColor(BACKGROUND)
            addView(leftColumn)
            addView(controlsScroll)
        }
        liveScroll = ScrollView(this).apply {
            setBackgroundColor(BACKGROUND)
            addView(livePanel)
        }
        applyLiveLayout()
        return liveScroll
    }

    /**
     * Arranges the live screen for the current orientation. The same views are used in both layouts,
     * so the camera preview is not rebuilt when the phone turns.
     */
    private fun applyLiveLayout() {
        if (!::livePanel.isInitialized) return
        val landscape = isLandscape()
        val match = ViewGroup.LayoutParams.MATCH_PARENT
        val wrap = ViewGroup.LayoutParams.WRAP_CONTENT
        livePanel.orientation = if (landscape) LinearLayout.HORIZONTAL else LinearLayout.VERTICAL
        livePanel.layoutParams = FrameLayout.LayoutParams(match, if (landscape) match else wrap)
        // In landscape the panel fills the screen height, so the controls scroll inside the space beside the preview
        liveScroll.isFillViewport = landscape
        if (landscape) {
            leftColumn.layoutParams = LinearLayout.LayoutParams(0, match, 3f)
            previewArea.layoutParams = LinearLayout.LayoutParams(match, 0, 1f).apply { topMargin = dp(12) }
            controlsScroll.layoutParams = LinearLayout.LayoutParams(0, match, 2f).apply { marginStart = dp(16) }
        } else {
            leftColumn.layoutParams = LinearLayout.LayoutParams(match, wrap)
            previewArea.layoutParams = LinearLayout.LayoutParams(match, wrap).apply { topMargin = dp(12) }
            controlsScroll.layoutParams = LinearLayout.LayoutParams(match, wrap)
        }
        updatePreviewSize(previewResolution)
    }

    private fun isLandscape(): Boolean =
        resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE

    private fun onPairPressed() {
        val url = serverUrl.text.toString().trim().trimEnd('/')
        val id = guardId.text.toString().trim()
        val code = pairingCode.text.toString().trim()
        if (url.isBlank() || id.isBlank()) {
            showMessage("Enter the server address and guard id.", error = true)
            return
        }

        // With no new code, the saved pairing is reused when it belongs to the same server and guard
        val saved = GuardConfig.load(this)
        val canReuse = code.isEmpty() && saved.deviceToken.isNotBlank() &&
            saved.serverUrl == url && saved.guardId == id
        if (canReuse) {
            GuardConfig.save(this, GuardConfig(url, id, saved.deviceToken, saved.motionSensitivity))
            showNameStep()
            return
        }

        if (!Regex("\\d{6}").matches(code)) {
            showMessage("Enter the six-digit pairing code from the server owner.", error = true)
            return
        }
        pair(url, id, code)
    }

    /** Exchanges the code on a background thread, because the network may not be used on the main thread. */
    private fun pair(url: String, id: String, code: String) {
        pairButton.isEnabled = false
        showMessage("Pairing...")
        Thread {
            var token: String? = null
            var error: String? = null
            try {
                token = Pairing.complete(url, id, code)
            } catch (e: Pairing.Rejected) {
                error = e.message
            } catch (e: IOException) {
                error = "The server cannot be reached. Check the address and the network."
            } catch (e: JSONException) {
                error = "The server sent an unexpected reply."
            }
            val paired = token
            runOnUiThread {
                pairButton.isEnabled = true
                if (paired != null) {
                    // Keeps the sensitivity the server last sent, so re-pairing does not reset it
                    val keep = GuardConfig.load(this).motionSensitivity
                    GuardConfig.save(this, GuardConfig(url, id, paired, keep))
                    pairingCode.setText("")
                    showNameStep()
                } else {
                    pairingCode.setText("")
                    showMessage(error ?: "Pairing failed.", error = true)
                }
            }
        }.start()
    }

    // ---- Setup steps 2 and 3 ----

    private fun showNameStep() {
        loadedSetup = null
        nameInput.setText("")
        uiMessage = "Loading the saved name..."
        uiMessageError = false
        activeScreen = SCREEN_NAME
        renderCompose()
        loadSetup {
            loadedSetup?.let { nameInput.setText(it.label) }
            uiMessage = if (loadedSetup == null) {
                "The server cannot be reached right now, so the saved name stays as it is."
            } else {
                ""
            }
            renderCompose()
        }
    }

    private fun onNameNext() {
        if (loadedSetup != null) {
            showRoomStep()
            return
        }
        uiMessage = "Loading..."
        renderCompose()
        loadSetup { showRoomStep() }
    }

    private fun showRoomStep() {
        val setup = loadedSetup
        chosenRoomId = setup?.roomId
        buildRoomButtons(setup)
        uiMessage = if (setup == null) "The rooms could not be loaded, so the camera keeps its room." else ""
        uiMessageError = setup == null
        activeScreen = SCREEN_ROOM
        renderCompose()
    }

    private fun buildRoomButtons(setup: GuardSetup?) {
        roomList.removeAllViews()
        roomButtons.clear()
        if (setup != null) {
            addRoomButton(null, "No room")
            for ((id, name) in setup.rooms) addRoomButton(id, name)
        }
        updateRoomButtons()
    }

    private fun addRoomButton(roomId: Int?, label: String) {
        roomButtons[roomId] = button(label) { onRoomPressed(roomId) }
        roomList.addView(roomButtons.getValue(roomId), matchWidth(top = 6))
    }

    private fun onRoomPressed(roomId: Int?) {
        chosenRoomId = roomId
        updateRoomButtons()
    }

    private fun updateRoomButtons() {
        val known = loadedSetup != null
        for ((id, choice) in roomButtons) {
            val selected = known && id == chosenRoomId
            choice.setBackgroundColor(if (selected) SELECTED else CARD)
            choice.setTextColor(if (selected) TEXT else MUTED)
        }
    }

    /**
     * Saves the name and room, then starts recording. A failure is shown, but the phone still starts,
     * because the owner can change the name and room later with Change pairing.
     */
    private fun onSaveSetupPressed() {
        val config = GuardConfig.load(this)
        val typed = nameInput.text.toString().trim()
        val label = if (typed.isEmpty()) null else typed
        val roomsKnown = loadedSetup != null
        val room = chosenRoomId
        uiMessage = "Saving..."
        uiMessageError = false
        renderCompose()
        Thread {
            val saved = try {
                ServerClient(config).sendSetup(label, roomsKnown, room)
            } catch (e: IOException) {
                false
            }
            runOnUiThread {
                showLive()
                ensurePermissionsThenStart()
                if (!saved) {
                    showMessage("The name and room could not be saved. Change them later with Change pairing.")
                }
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
                loadedSetup = setup
                then()
            }
        }.start()
    }

    // ---- Live actions ----

    private fun onSensitivityPressed(level: MotionSensitivity) {
        val config = GuardConfig.load(this)
        if (!config.isComplete || level == config.motionSensitivity) return
        showMessage("Saving sensitivity...")
        // The phone applies the change only after the server has stored it, so the two never disagree
        Thread {
            // -1 means the server could not be reached at all
            val code = try {
                ServerClient(config).sendSensitivity(level)
            } catch (e: IOException) {
                -1
            }
            runOnUiThread {
                when (code) {
                    in 200..299 -> {
                        GuardConfig.save(this, config.copy(motionSensitivity = level))
                        showMessage("Sensitivity set to ${level.label()}.")
                    }
                    -1 -> showMessage("Server unreachable, change not saved.")
                    else -> showMessage("Server refused the change (HTTP $code). The server may be older than this app; run the install script again on the server.")
                }
                updateSensitivityButtons()
            }
        }.start()
    }

    private fun onAudioToggled(on: Boolean) {
        val guard = binder ?: return
        val started = guard.setLiveAudio(on)
        if (on && !started) {
            showMessage("The microphone is busy, live audio is off.")
            audioSwitch.isChecked = false
        }
    }

    private fun onPausePressed() {
        val guard = binder ?: return
        val paused = lastStatus?.pausedByOwner ?: false
        guard.setPausedByOwner(!paused)
        showMessage(if (paused) "Recording resumed." else "Recording paused.")
    }

    private fun onPrimaryGuardAction() {
        if (binder == null || lastStatus == null) {
            ensurePermissionsThenStart()
        } else if (lastStatus?.recording == false && lastStatus?.pausedByOwner != true) {
            showMessage("Recording resumes when charging or when battery reaches 20%. Uploads continue while recording is paused.")
        } else {
            onPausePressed()
        }
    }

    private fun onServicePressed() {
        val guard = binder
        if (guard == null) {
            ensurePermissionsThenStart()
            return
        }
        guard.stopGuard()
        unbindGuard()
        showMessage("Service stopped. It stays stopped after a reboot until you start it again.")
        updateControls()
        updateStatus()
    }

    private fun onStopServiceConfirmed() {
        if (binder == null || !GuardConfig.isServiceEnabled(this)) {
            ensurePermissionsThenStart()
            return
        }
        android.app.AlertDialog.Builder(this)
            .setTitle("Stop the Guard service?")
            .setMessage("Recording and uploads will stop. The service stays stopped after reboot until you start it again.")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Stop service") { _, _ -> onServicePressed() }
            .show()
    }

    private fun renderCompose() {
        if (!::previewView.isInitialized) return
        uiState = buildUiState()
        if (composeReady) return
        (previewView.parent as? ViewGroup)?.removeView(previewView)
        composeReady = true
        setContent {
            GuardUi(
                state = uiState,
                callbacks = buildUiCallbacks(),
                previewView = previewView,
            )
        }
    }

    private fun buildUiState(): GuardUiState {
        val config = GuardConfig.load(this)
        val current = lastStatus ?: binder?.status()
        val status = when {
            current == null && config.isComplete && GuardConfig.isServiceEnabled(this) -> GuardUiStatus.STARTING
            current == null -> GuardUiStatus.STOPPED
            current.pausedByOwner -> GuardUiStatus.PAUSED_BY_OWNER
            !current.recording && current.batteryPercent in 0..19 && !current.charging -> GuardUiStatus.PAUSED_BY_BATTERY
            !current.recording -> GuardUiStatus.STOPPED
            current.moving -> GuardUiStatus.MOVING
            current.serverReachable == false -> GuardUiStatus.RECORDING_UNREACHABLE
            current.serverReachable == null -> GuardUiStatus.STARTING
            else -> GuardUiStatus.RECORDING_CONNECTED
        }
        val sensitivity = config.motionSensitivity
        val roomName = loadedSetup?.rooms?.firstOrNull { it.first == chosenRoomId }?.second ?: "Room not set"
        val cameraName = loadedSetup?.label?.takeIf { it.isNotBlank() } ?: config.guardId.ifBlank { "Unnamed camera" }
        val lastContact = current?.lastServerContactAtMs?.let {
            java.text.DateFormat.getDateTimeInstance(java.text.DateFormat.SHORT, java.text.DateFormat.SHORT).format(java.util.Date(it))
        } ?: "Not yet confirmed"
        val setupStep = when (activeScreen) {
            SCREEN_NAME -> 2
            SCREEN_ROOM -> 3
            else -> 1
        }
        val screen = when (activeScreen) {
            SCREEN_DEVICE -> GuardUiScreen.DEVICE
            SCREEN_LIVE -> GuardUiScreen.GUARD
            else -> GuardUiScreen.SETUP
        }
        val batterySummary = current?.let {
            "${it.batteryPercent}% · ${if (it.charging) "charging" else "not charging"}"
        } ?: "Not available"
        val cameraPermission = checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
        val microphonePermission = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        val version = runCatching { packageManager.getPackageInfo(packageName, 0).versionName }.getOrNull().orEmpty()
        val statusDetail = when {
            uiMessage.isNotBlank() -> uiMessage
            status == GuardUiStatus.PAUSED_BY_BATTERY -> "Recording resumes when charging or when battery reaches 20%. Uploads continue while recording is paused."
            else -> ""
        }
        val roomText = loadedSetup?.rooms?.firstOrNull { it.first == chosenRoomId }?.second.orEmpty()
        val roomChoices = loadedSetup?.let { listOf("No room") + it.rooms.map { room -> room.second } }.orEmpty()
        return GuardUiState(
            screen = screen,
            status = status,
            statusDetail = statusDetail,
            cameraName = cameraName,
            roomName = roomName,
            serverConnected = current?.serverReachable == true,
            lastContact = lastContact,
            motionScore = (current?.motionScore ?: 0.0) * 100.0,
            motionThreshold = sensitivity.changedFraction * 100.0,
            sensitivity = sensitivity.label(),
            sensitivityChoices = MotionSensitivity.values().map { it.label() },
            resolution = GuardConfig.loadResolution(this).label,
            resolutionChoices = VideoResolution.values().map { it.label },
            actualResolution = current?.resolution?.label ?: "Not available",
            audioEnabled = current?.liveAudio == true,
            serverUrl = serverUrl.text?.toString().orEmpty(),
            guardId = guardId.text?.toString().orEmpty(),
            pairingCode = pairingCode.text?.toString().orEmpty(),
            pairingName = nameInput.text?.toString().orEmpty(),
            pairingRoom = roomText.ifBlank { if (loadedSetup == null) "" else "No room" },
            roomChoices = roomChoices,
            pairingStep = setupStep,
            setupMessage = uiMessage,
            setupError = uiMessageError,
            appVersion = version,
            androidVersion = "Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})",
            batterySummary = batterySummary,
            permissionSummary = "Camera ${if (cameraPermission) "allowed" else "not allowed"} · Microphone ${if (microphonePermission) "allowed" else "not allowed"}",
            cameraPermission = if (cameraPermission) "Allowed" else "Not allowed",
            microphonePermission = if (microphonePermission) "Allowed" else "Not allowed",
            serviceRunning = binder != null && GuardConfig.isServiceEnabled(this),
            previewAspectRatio = previewAspectRatio(),
            updateStatus = updateStatus,
            updateDetail = updateDetail,
            lockMode = uiLockMode,
            lockValue = lockInput,
            lockConfirmValue = lockConfirmInput,
        )
    }

    private var lockInput = ""
    private var lockConfirmInput = ""

    private fun buildUiCallbacks() = GuardUiCallbacks(
        onNavigate = { screen ->
            when (screen) {
                GuardUiScreen.GUARD -> showLive()
                GuardUiScreen.SETUP -> showSetup()
                GuardUiScreen.DEVICE -> {
                    activeScreen = SCREEN_DEVICE
                    renderCompose()
                }
            }
        },
        onPauseResume = { onPrimaryGuardAction() },
        onStopService = { onStopServiceConfirmed() },
        onAudioChanged = { onAudioToggled(it) },
        onSensitivityChanged = { label -> MotionSensitivity.values().firstOrNull { it.label() == label }?.let(::onSensitivityPressed) },
        onResolutionChanged = { label -> VideoResolution.values().firstOrNull { it.label == label }?.let(::onResolutionPressed) },
        onServerUrlChanged = { setDraft(serverUrl, it) },
        onGuardIdChanged = { setDraft(guardId, it) },
        onPairingCodeChanged = { setDraft(pairingCode, it.take(6)) },
        onPairingNameChanged = { setDraft(nameInput, it) },
        onPairingRoomChanged = { room ->
            chosenRoomId = if (room == "No room") null else loadedSetup?.rooms?.firstOrNull { it.second == room }?.first
            renderCompose()
        },
        onPair = {
            when (activeScreen) {
                SCREEN_SETUP -> onPairPressed()
                SCREEN_NAME -> onNameNext()
                else -> onSaveSetupPressed()
            }
        },
        onSaveIdentity = { onSaveSetupPressed() },
        onCheckUpdates = { checkForGuardUpdate(manual = true) },
        onInstallUpdate = { availableRelease?.let { beginGuardUpdate(it.apkUrl) } },
        onLockValueChanged = { lockInput = it; renderCompose() },
        onLockConfirmChanged = { lockConfirmInput = it; renderCompose() },
        onLockSubmit = { submitLockPassword() },
        onUnlock = { verifyLockPassword() },
    )

    private fun setDraft(field: EditText, value: String) {
        if (field.text.toString() != value) field.setText(value)
        renderCompose()
    }

    private fun submitLockPassword() {
        val password = lockInput
        if (password.length < 8) {
            uiMessageError = true
            uiMessage = "Use at least eight characters."
            renderCompose()
            return
        }
        if (password != lockConfirmInput) {
            uiMessageError = true
            uiMessage = "The passwords do not match."
            renderCompose()
            return
        }
        Thread {
            val result = runCatching { GuardPasswordStore.setPassword(this, password) }
            runOnUiThread {
                if (result.isSuccess) {
                    lockInput = ""
                    lockConfirmInput = ""
                    uiMessage = ""
                    uiMessageError = false
                    uiLockMode = if (lifecyclePaused) GuardUiLockMode.LOCKED else GuardUiLockMode.NONE
                    if (uiLockMode == GuardUiLockMode.LOCKED) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
                    else window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                    renderCompose()
                    if (visible && activeScreen == SCREEN_LIVE && previewSurface == null && previewView.isAvailable) {
                        previewView.surfaceTexture?.let { attachPreview(it) }
                    }
                } else {
                    uiMessageError = true
                    uiMessage = "Could not save the password. Try again."
                    renderCompose()
                }
            }
        }.start()
    }

    private fun verifyLockPassword() {
        val password = lockInput
        lockInput = ""
        renderCompose()
        Thread {
            val valid = GuardPasswordStore.verifyPassword(this, password)
            runOnUiThread {
                if (valid) {
                    if (!lifecyclePaused) {
                        uiLockMode = GuardUiLockMode.NONE
                        window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                    }
                    uiMessage = ""
                    renderCompose()
                    if (visible && activeScreen == SCREEN_LIVE && previewSurface == null && previewView.isAvailable) {
                        previewView.surfaceTexture?.let { attachPreview(it) }
                    }
                } else {
                    uiMessageError = true
                    uiMessage = "Password did not match. If it is forgotten, clear app data and pair this Guard again."
                    renderCompose()
                }
            }
        }.start()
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

    /** Rotates and scales the camera buffer so the live preview stays upright in portrait and landscape. */
    private fun applyPreviewTransform() {
        if (!::previewView.isInitialized) return
        val viewWidth = previewView.width.toFloat()
        val viewHeight = previewView.height.toFloat()
        if (viewWidth <= 0f || viewHeight <= 0f) return

        val sourceWidth = previewResolution.width.toFloat()
        val sourceHeight = previewResolution.height.toFloat()
        val displayDegrees = displayRotation() * 90
        val rotation = ((cameraSensorOrientation() - displayDegrees) % 360 + 360) % 360
        val rotatedWidth = if (rotation == 90 || rotation == 270) sourceHeight else sourceWidth
        val rotatedHeight = if (rotation == 90 || rotation == 270) sourceWidth else sourceHeight
        val scale = maxOf(viewWidth / rotatedWidth, viewHeight / rotatedHeight)
        val left = (viewWidth - rotatedWidth * scale) / 2f
        val top = (viewHeight - rotatedHeight * scale) / 2f
        val values = when (rotation) {
            90 -> floatArrayOf(0f, -scale, left + sourceHeight * scale, scale, 0f, top, 0f, 0f, 1f)
            180 -> floatArrayOf(-scale, 0f, left + sourceWidth * scale, 0f, -scale, top + sourceHeight * scale, 0f, 0f, 1f)
            270 -> floatArrayOf(0f, scale, left, -scale, 0f, top + sourceWidth * scale, 0f, 0f, 1f)
            else -> floatArrayOf(scale, 0f, left, 0f, scale, top, 0f, 0f, 1f)
        }
        val matrix = Matrix().apply { setValues(values) }
        previewView.setTransform(matrix)
    }

    private fun cameraSensorOrientation(): Int = runCatching {
        val manager = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        val ids = manager.cameraIdList
        val backCamera = ids.firstOrNull { id ->
            manager.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
        } ?: ids.first()
        manager.getCameraCharacteristics(backCamera).get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
    }.getOrDefault(90)

    private fun previewAspectRatio(): Float {
        val displayDegrees = displayRotation() * 90
        val rotation = ((cameraSensorOrientation() - displayDegrees) % 360 + 360) % 360
        return if (rotation == 90 || rotation == 270) previewResolution.height.toFloat() / previewResolution.width else previewResolution.width.toFloat() / previewResolution.height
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
        showMessage("Recording started.")
        updateControls()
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
        // The owner removed this phone while the live screen was open, so the pairing screen takes over
        if (!GuardConfig.load(this).isComplete) {
            showSetup()
            return
        }
        // Read from the saved settings on every refresh, so a change made in the admin panel shows at once
        updateSensitivityButtons()
        val current = binder?.status()
        lastStatus = current
        val threshold = GuardConfig.load(this).motionSensitivity.changedFraction
        if (current == null) {
            statusLine.text = "Stopped. Press Start to record again."
            meterView.update(0.0, threshold)
            meterText.text = "Motion meter is off while the service is stopped."
            renderCompose()
            return
        }

        val state = when {
            current.pausedByOwner -> "Paused by you"
            !current.recording -> "Paused, battery low"
            current.moving -> "Phone moving, scoring paused"
            else -> "Recording"
        }
        statusLine.text = state

        meterView.update(current.motionScore, threshold)
        meterText.text = "Motion ${percent(current.motionScore)} % · threshold ${percent(threshold)} %"
        pauseButton.text = if (current.pausedByOwner) "Resume recording" else "Pause recording"
        if (audioSwitch.isChecked != current.liveAudio) audioSwitch.isChecked = current.liveAudio
        updateResolutionButtons(GuardConfig.loadResolution(this))
        renderCompose()
    }

    private fun updateControls() {
        val running = binder != null
        pauseButton.isEnabled = running
        audioSwitch.isEnabled = running
        serviceButton.text = if (running) "Stop service" else "Start service"
        updateSensitivityButtons()
    }

    private fun onResolutionPressed(choice: VideoResolution) {
        val guard = binder
        if (guard != null) {
            guard.setResolution(choice)
        } else {
            GuardConfig.saveResolution(this, choice)
        }
        updatePreviewSize(choice)
        updateResolutionButtons(choice)
        showMessage("Recording size set to ${choice.label}.")
    }

    /** Sizes the preview frame for the phone's orientation and the chosen recording shape. */
    private fun updatePreviewSize(resolution: VideoResolution) {
        val resolutionChanged = resolution != previewResolution
        previewResolution = resolution
        if (!::previewFrame.isInitialized) return
        val landscape = isLandscape()
        // The camera buffer is landscape. The frame keeps that shape in landscape and turns it in portrait
        val frameWidth = if (landscape) resolution.width else resolution.height
        val frameHeight = if (landscape) resolution.height else resolution.width

        if (landscape) {
            // The largest frame that fits beside the controls, with the whole frame visible and centred
            val area = previewArea
            // Not laid out yet: the layout listener calls this again once the area has a size
            if (area.width <= 0 || area.height <= 0) return
            val fit = PreviewFit.fit(area.width, area.height, frameWidth, frameHeight)
            placePreviewFrame(
                fit.width, fit.height, fit.left, fit.top,
                android.view.Gravity.TOP or android.view.Gravity.START,
            )
        } else {
            // Full width, and at most 55% of the screen height
            val resRatio = frameWidth.toFloat() / frameHeight.toFloat()
            var width = resources.displayMetrics.widthPixels - dp(32)
            var height = (width / resRatio).toInt()
            val maxHeight = resources.displayMetrics.heightPixels * 55 / 100
            if (height > maxHeight) {
                height = maxHeight
                width = (height * resRatio).toInt()
            }
            placePreviewFrame(width, height, 0, 0, android.view.Gravity.CENTER)
        }

        if (previewView.isAvailable) {
            // A new buffer size needs a new surface, so the camera session is rebuilt with that size
            if (resolutionChanged && visible) previewView.surfaceTexture?.let { attachPreview(it) }
            previewView.post { applyPreviewTransform() }
        }
    }

    /** Sets the frame's size and offset only when they change, so a layout pass does not trigger another one. */
    private fun placePreviewFrame(width: Int, height: Int, left: Int, top: Int, gravity: Int) {
        val current = previewFrame.layoutParams as? FrameLayout.LayoutParams
        if (current != null && current.width == width && current.height == height &&
            current.leftMargin == left && current.topMargin == top && current.gravity == gravity
        ) return
        previewFrame.layoutParams = FrameLayout.LayoutParams(width, height, gravity).apply {
            leftMargin = left
            topMargin = top
        }
    }

    private fun updateResolutionButtons(chosen: VideoResolution) {
        if (resolutionButtons.isEmpty()) return
        for ((choice, button) in resolutionButtons) {
            button.setBackgroundColor(if (choice == chosen) SELECTED else CARD)
            button.setTextColor(if (choice == chosen) TEXT else MUTED)
        }
        // The phone can refuse a larger size and record at 480p instead, so the screen says so
        val recorded = lastStatus?.resolution ?: chosen
        if (recorded != previewResolution) {
            updatePreviewSize(recorded)
        }
        resolutionNote.text = if (recorded == chosen) "" else "Recording at ${recorded.label}, the phone refused ${chosen.label}."
    }

    private fun updateSensitivityButtons() {
        if (sensitivityButtons.isEmpty()) return
        val current = GuardConfig.load(this).motionSensitivity
        for ((level, button) in sensitivityButtons) {
            button.setBackgroundColor(if (level == current) SELECTED else CARD)
            button.setTextColor(if (level == current) TEXT else MUTED)
        }
    }

    private fun showMessage(text: String, error: Boolean = false) {
        uiMessage = text
        uiMessageError = error
        if (::messageLine.isInitialized) messageLine.text = text
        if (::setupStatus.isInitialized) setupStatus.text = text
        renderCompose()
    }

    // ---- View helpers ----

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private fun screenColumn(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(16), dp(16), dp(16), dp(24))
        setBackgroundColor(BACKGROUND)
    }

    private fun matchWidth(top: Int, height: Int = ViewGroup.LayoutParams.WRAP_CONTENT): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, height).apply { topMargin = dp(top) }

    private fun textView(text: String, sizeSp: Float, color: Int): TextView = TextView(this).apply {
        this.text = text
        textSize = sizeSp
        setTextColor(color)
    }

    private fun styledEdit(hintText: String): EditText = EditText(this).apply {
        hint = hintText
        setHintTextColor(MUTED)
        setTextColor(TEXT)
        setBackgroundColor(CARD)
        setPadding(dp(12), dp(12), dp(12), dp(12))
    }

    private fun button(label: String, onClick: () -> Unit): Button = Button(this).apply {
        text = label
        isAllCaps = false
        setTextColor(TEXT)
        setBackgroundColor(CARD)
        setOnClickListener { onClick() }
    }

    private fun MotionSensitivity.label(): String = when (this) {
        MotionSensitivity.LOW -> "Low"
        MotionSensitivity.MEDIUM -> "Mid"
        MotionSensitivity.HIGH -> "High"
        MotionSensitivity.MAXIMUM -> "Max"
    }

    private fun percent(fraction: Double): String = String.format(Locale.US, "%.2f", fraction * 100)

    companion object {
        private const val REFRESH_MS = 500L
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
        private val BACKGROUND = Color.parseColor("#0E1116")
        private val CARD = Color.parseColor("#1A1F27")
        private val SELECTED = Color.parseColor("#2E4A63")
        private val TEXT = Color.parseColor("#E6EAF0")
        private val MUTED = Color.parseColor("#9AA4B2")
    }
}
