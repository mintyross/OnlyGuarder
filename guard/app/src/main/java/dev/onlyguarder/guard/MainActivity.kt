package dev.onlyguarder.guard

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView

/** Setup screen: enter the server address, guard id, device token and motion sensitivity, then start recording. */
class MainActivity : Activity() {
    private lateinit var serverUrl: EditText
    private lateinit var guardId: EditText
    private lateinit var deviceToken: EditText
    private lateinit var sensitivity: Spinner
    private lateinit var status: TextView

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
        deviceToken = EditText(this).apply {
            hint = "Device token"
            setText(config.deviceToken)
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
        status = TextView(this).apply { text = "Not recording" }

        val startButton = Button(this).apply {
            text = "Save and start"
            setOnClickListener { onStartPressed() }
        }

        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 48, 48, 48)
            addView(serverUrl, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            addView(guardId, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            addView(deviceToken, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            addView(TextView(this@MainActivity).apply { text = "Motion sensitivity" })
            addView(sensitivity, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            addView(startButton)
            addView(status)
        }
        setContentView(layout)
    }

    private fun onStartPressed() {
        val config = GuardConfig(
            serverUrl = serverUrl.text.toString().trim(),
            guardId = guardId.text.toString().trim(),
            deviceToken = deviceToken.text.toString().trim(),
            motionSensitivity = MotionSensitivity.values()[sensitivity.selectedItemPosition],
        )
        if (!config.isComplete) {
            status.text = "Fill in all three fields."
            return
        }
        GuardConfig.save(this, config)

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
        status.text = "Recording. The server address is saved."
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
