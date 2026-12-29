package dev.onlyguarder.pushtest

import android.Manifest
import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.os.Bundle
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {

    private lateinit var status: TextView
    private lateinit var results: TextView

    private val changed = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) = refresh()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val space = (16 * resources.displayMetrics.density).toInt()
        status = TextView(this).apply { textSize = 18f }
        results = TextView(this).apply { textSize = 14f; setPadding(0, space, 0, 0) }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(space, space, space, space)
            addView(status)
            addView(Button(context).apply { text = "Register again"; setOnClickListener { register() } })
            addView(Button(context).apply { text = "Share phone address"; setOnClickListener { share() } })
            addView(results)
        }
        setContentView(ScrollView(this).apply { addView(content); fitsSystemWindows = true })
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        // The sleep test asks for a new address in this way, because some phones refuse taps from the cable
        if (Store(this).subscription == null || intent.getBooleanExtra("register", false)) register()
    }

    override fun onStart() {
        super.onStart()
        val filter = IntentFilter(PushReceiver.ACTION_CHANGED)
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(changed, filter, RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            registerReceiver(changed, filter)
        }
        refresh()
    }

    override fun onStop() {
        unregisterReceiver(changed)
        super.onStop()
    }

    private fun refresh() {
        val store = Store(this)
        status.text = if (store.subscription == null) "Not registered yet" else "Ready to receive alerts"
        results.text = store.log.lines().filter { it.isNotBlank() }.asReversed().joinToString("\n")
    }

    /** Asks Google Play services for a Web Push address that belongs to the server's own public key. */
    private fun register() {
        val key = BuildConfig.VAPID_PUBLIC_KEY
        if (key.isEmpty()) {
            Store(this).addLog("This build has no server key")
            return refresh()
        }
        GoogleMessaging.register(this, key) { token, error ->
            val store = Store(this)
            if (token != null) {
                store.saveToken(token)
                store.addLog("Registered with Google")
            } else {
                store.addLog("Registration failed: $error")
            }
            refresh()
        }
        Store(this).addLog("Asked Google for an address")
        refresh()
    }

    private fun share() {
        val address = Store(this).subscription ?: return
        startActivity(
            Intent.createChooser(
                Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, address), "Share"
            )
        )
    }
}
