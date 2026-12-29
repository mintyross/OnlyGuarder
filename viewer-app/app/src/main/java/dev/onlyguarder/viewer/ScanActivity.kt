package dev.onlyguarder.viewer

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.ImageFormat
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.util.Size
import android.view.Gravity
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/** Shows the camera and returns the first code of this app that it sees. No picture is stored. */
class ScanActivity : Activity(), SurfaceHolder.Callback {
    private lateinit var preview: SurfaceView
    private lateinit var words: TextView
    private var size = Size(1280, 720)
    private var worker: HandlerThread? = null
    private var camera: CameraDevice? = null
    private var pictures: ImageReader? = null
    private var isReady = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        preview = SurfaceView(this)
        words = TextView(this).apply {
            text = "Point the camera at the code in the viewer."
            textSize = 16f
            gravity = Gravity.CENTER
            setTextColor(Color.WHITE)
        }
        val gap = (16 * resources.displayMetrics.density).toInt()
        val below = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xB0000000.toInt())
            setPadding(gap, gap, gap, gap)
            addView(words)
            addView(Button(this@ScanActivity).apply {
                text = "Cancel"
                isAllCaps = false
                setOnClickListener { finish() }
            }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = gap })
        }
        setContentView(FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            fitsSystemWindows = true
            addView(preview, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER))
            addView(below, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.BOTTOM))
        })
        preview.holder.addCallback(this)
        if (!isAllowed()) requestPermissions(arrayOf(Manifest.permission.CAMERA), 1)
    }

    private fun isAllowed() = checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED

    override fun onRequestPermissionsResult(code: Int, permissions: Array<String>, results: IntArray) {
        if (isAllowed()) open() else words.text = "Without the camera, the app cannot scan. You can allow it in the settings of Android, or log in and press \"Pair this phone\" in the viewer."
    }

    override fun surfaceCreated(holder: SurfaceHolder) = Unit

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
        isReady = true
        open()
    }

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        isReady = false
        close()
    }

    @SuppressLint("MissingPermission")
    private fun open() {
        if (!isReady || !isAllowed() || worker != null) return
        val manager = getSystemService(CameraManager::class.java)
        try {
            val id = manager.cameraIdList.minByOrNull { id ->
                if (manager.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK) 0 else 1
            } ?: return fail("This phone has no camera.")
            val sizes = manager.getCameraCharacteristics(id).get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
                ?.getOutputSizes(ImageFormat.YUV_420_888).orEmpty()
            // Large enough for a small code, and small enough to read several pictures a second
            size = sizes.filter { it.width <= 1920 && it.height <= 1080 }.maxByOrNull { it.width * it.height } ?: size
            preview.holder.setFixedSize(size.width, size.height)
            showUndistorted()
            val thread = HandlerThread("scanner").apply { start() }
            worker = thread
            val handler = Handler(thread.looper)
            pictures = ImageReader.newInstance(size.width, size.height, ImageFormat.YUV_420_888, 2).apply { setOnImageAvailableListener(::look, handler) }
            manager.openCamera(id, Opened(handler), handler)
        } catch (_: CameraAccessException) {
            fail()
        } catch (_: IllegalArgumentException) {
            fail()
        }
    }

    /** The camera lies on its side in the phone. The picture fills the screen, and what is too wide is cut off. */
    private fun showUndistorted() {
        val parent = preview.parent as FrameLayout
        val scale = maxOf(parent.width / size.height.toFloat(), parent.height / size.width.toFloat())
        val wanted = FrameLayout.LayoutParams((size.height * scale).toInt(), (size.width * scale).toInt(), Gravity.CENTER)
        if (preview.layoutParams.width != wanted.width) preview.layoutParams = wanted
    }

    private inner class Opened(private val handler: Handler) : CameraDevice.StateCallback() {
        override fun onOpened(device: CameraDevice) {
            val reader = pictures?.surface
            if (reader == null || !preview.holder.surface.isValid) return device.close()
            camera = device
            try {
                val targets = listOf<Surface>(preview.holder.surface, reader)
                val request = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                    targets.forEach(::addTarget)
                    set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                }
                @Suppress("DEPRECATION")
                device.createCaptureSession(targets, object : CameraCaptureSession.StateCallback() {
                    override fun onConfigured(session: CameraCaptureSession) {
                        // The screen can be closed in the same moment
                        runCatching { session.setRepeatingRequest(request.build(), null, handler) }
                    }

                    override fun onConfigureFailed(session: CameraCaptureSession) = fail()
                }, handler)
            } catch (_: Exception) {
                fail()
            }
        }

        // The Guard or another app has taken the camera
        override fun onDisconnected(device: CameraDevice) {
            device.close()
            fail()
        }

        override fun onError(device: CameraDevice, error: Int) {
            device.close()
            fail()
        }
    }

    private fun look(reader: ImageReader) {
        val image = runCatching { reader.acquireLatestImage() }.getOrNull() ?: return
        val link = image.use {
            val plane = it.planes[0]
            val bytes = ByteArray(plane.buffer.remaining()).also(plane.buffer::get)
            // The last row may be shorter than the others
            CodeReader.read(bytes.copyOf(plane.rowStride * it.height), plane.rowStride, it.width, it.height)
        } ?: return
        runOnUiThread {
            if (isFinishing) return@runOnUiThread
            if (Pairing.ofLink(link, allowLocal = BuildConfig.DEBUG) == null) {
                words.text = "This is another code. Make one in the viewer: Settings, My security, Pair a device."
                return@runOnUiThread
            }
            setResult(RESULT_OK, Intent().putExtra(LINK, link))
            finish()
        }
    }

    private fun fail(text: String = "The camera cannot be used. Another app, for example the Guard, may be using it.") = runOnUiThread { words.text = text }

    private fun close() {
        camera?.close()
        camera = null
        pictures?.close()
        pictures = null
        worker?.quitSafely()
        worker = null
    }

    companion object {
        const val LINK = "link"
    }
}
