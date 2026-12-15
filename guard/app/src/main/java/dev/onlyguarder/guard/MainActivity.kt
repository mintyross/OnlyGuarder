package dev.onlyguarder.guard

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.text.InputFilter
import android.text.InputType
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import org.json.JSONException
import java.io.IOException

/**
 * Setup screen: server address, guard id and a pairing code from the server owner.
 * The code is exchanged once for a device token, which is saved on the phone.
 */
class MainActivity : Activity() {
    private lateinit var serverUrl: EditText
    private lateinit var guardId: EditText
    private lateinit var pairingCode: EditText
    private lateinit var sensitivity: Spinner
    private lateinit var status: TextView
    private lateinit var startButton: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val config = GuardConfig.load(this)

        serverUrl = EditText(this).apply {
            hint = "Server, e.g. http://192.168.1.50:8000"
            inputType = InputType.TYPE_TEXT_VARIATION_URI
            setText(config.serverUrl)
        }
        guardId = EditText(this).apply {
            hint = "Guard id"
            setText(config.guardId)
        }
        pairingCode = EditText(this).apply {
            hint = "Pairing code (6 digits)"
            inputType = InputType.TYPE_CLASS_NUMBER
            filters = arrayOf<InputFilter>(InputFilter.LengthFilter(6))
        }
        val levels = MotionSensitivity.values()
        sensitivity = Spinner(this).apply {
            adapter = ArrayAdapter(
                this@MainActivity,
                android.R.layout.simple_spinner_dropdown_item,
                levels.map { level -> level.name.lowercase().replaceFirstChar { it.uppercase() } },
            )
            setSelection(levels.indexOf(config.motionSensitivity))
        }
        status = TextView(this).apply {
            text = if (config.deviceToken.isNotBlank()) {
                "Paired. Leave the code empty to start again with the saved pairing."
            } else {
                "Not paired. Enter a pairing code from the server owner."
            }
        }

        startButton = Button(this).apply {
            text = "Pair and start"
            setOnClickListener { onStartPressed() }
        }

        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 48, 48, 48)
            addView(serverUrl, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            addView(guardId, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            addView(pairingCode, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            addView(TextView(this@MainActivity).apply { text = "Motion sensitivity" })
            addView(sensitivity, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            addView(startButton)
            addView(status)
        }
        setContentView(layout)
    }

    private fun onStartPressed() {
        val url = serverUrl.text.toString().trim().trimEnd('/')
        val id = guardId.text.toString().trim()
        val code = pairingCode.text.toString().trim()
        val level = MotionSensitivity.values()[sensitivity.selectedItemPosition]
        if (url.isBlank() || id.isBlank()) {
            status.text = "Enter the server address and guard id."
            return
        }

        // With no new code, the saved pairing is reused when it belongs to the same server and guard
        val saved = GuardConfig.load(this)
        val canReuse = code.isEmpty() && saved.deviceToken.isNotBlank() &&
            saved.serverUrl == url && saved.guardId == id
        if (canReuse) {
            GuardConfig.save(this, GuardConfig(url, id, saved.deviceToken, level))
            ensurePermissionsThenStart()
            return
        }

        if (!Regex("\\d{6}").matches(code)) {
            status.text = "Enter the six-digit pairing code from the server owner."
            return
        }
        pair(url, id, code, level)
    }

    /** Exchanges the code on a background thread, because the network may not be used on the main thread. */
    private fun pair(url: String, id: String, code: String, level: MotionSensitivity) {
        startButton.isEnabled = false
        status.text = "Pairing..."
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
                startButton.isEnabled = true
                if (paired != null) {
                    GuardConfig.save(this, GuardConfig(url, id, paired, level))
                    pairingCode.setText("")
                    ensurePermissionsThenStart()
                } else {
                    status.text = error ?: "Pairing failed."
                }
            }
        }.start()
    }

    private fun ensurePermissionsThenStart() {
        val missing = requiredPermissions().filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isEmpty()) {
            startRecording()
        } else {
            requestPermissions(missing.toTypedArray(), PERMISSION_REQUEST)
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != PERMISSION_REQUEST) return
        if (grantResults.isNotEmpty() && grantResults.all { it == PackageManager.PERMISSION_GRANTED }) {
            startRecording()
        } else {
            status.text = "Camera and microphone permissions are needed."
        }
    }

    private fun startRecording() {
        GuardService.start(this)
        status.text = "Recording. The pairing is saved on this phone."
    }

    private fun requiredPermissions(): List<String> {
        val permissions = mutableListOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33) {
            permissions.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        return permissions
    }

    companion object {
        private const val PERMISSION_REQUEST = 100
    }
}
