package dev.onlyguarder.pushtest

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.Message
import android.os.Messenger
import java.util.UUID

/** Talks to the messaging service of Google Play services without a Firebase project or library. */
object GoogleMessaging {

    private const val SEND = 1
    private const val BROADCAST_ACK = 2
    private const val RPC_ACK = 3
    private const val TIMEOUT_MS = 10_000L

    /** Asks for a Web Push address that belongs to the server's public key. Returns the token or an error. */
    fun register(context: Context, serverKey: String, done: (token: String?, error: String?) -> Unit) {
        // Play services gives the same address again for a name it knows, also when Google no longer accepts it
        val name = "onlyguarder-test-" + UUID.randomUUID()
        val data = Bundle().apply {
            putString("scope", "GCM")
            for (field in listOf("sender", "subscription", "X-subscription")) putString(field, serverKey)
            for (field in listOf("subtype", "X-subtype")) putString(field, "wp:$name")
            putString("kid", "0:$name")
        }
        call(context, SEND, data, oneWay = false) { answer, error ->
            val result = answer?.getBundle("data")
            // The answer looks like "0:channel:token", and the token can hold colons itself
            val token = result?.getString("registration_id")?.split(":", limit = 3)?.getOrNull(2)
            done(token, if (token == null) error ?: result?.getString("error") ?: "no token in the answer" else null)
        }
    }

    /** Confirms a delivered message. */
    fun confirm(context: Context, message: Bundle, done: () -> Unit) {
        val data = Bundle().apply {
            message.getString("google.message_id")?.let { putString("google.message_id", it) }
            if (message.containsKey("google.product_id")) {
                putInt("google.product_id", message.getInt("google.product_id"))
            }
        }
        val received = Bundle(data).apply { putBoolean("supports_message_handled", true) }
        call(context, BROADCAST_ACK, received, oneWay = true) { _, _ ->
            call(context, RPC_ACK, data, oneWay = true) { _, _ -> done() }
        }
    }

    private fun call(context: Context, what: Int, data: Bundle, oneWay: Boolean, done: (Bundle?, String?) -> Unit) {
        val app = context.applicationContext
        val main = Handler(Looper.getMainLooper())
        var finished = false
        lateinit var connection: ServiceConnection
        fun finish(answer: Bundle?, error: String?) {
            if (finished) return
            finished = true
            main.removeCallbacksAndMessages(null)
            try { app.unbindService(connection) } catch (_: IllegalArgumentException) { }
            done(answer, error)
        }
        val replies = Messenger(object : Handler(Looper.getMainLooper()) {
            override fun handleMessage(msg: Message) {
                val unsupported = msg.data.getBoolean("unsupported", false)
                finish(msg.data.takeUnless { unsupported }, if (unsupported) "not supported by this phone" else null)
            }
        })
        connection = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName, binder: IBinder) {
                val request = Message.obtain().apply {
                    this.what = what
                    arg1 = 1
                    replyTo = replies
                    this.data = Bundle().apply {
                        putBoolean("oneWay", oneWay)
                        putString("pkg", app.packageName)
                        putBundle("data", data)
                    }
                }
                try { Messenger(binder).send(request) } catch (error: Exception) { finish(null, error.javaClass.simpleName) }
            }

            override fun onServiceDisconnected(name: ComponentName) = finish(null, "service disconnected")
            override fun onNullBinding(name: ComponentName) = finish(null, "service refused the connection")
        }
        main.postDelayed({ finish(null, "no answer in 10 seconds") }, TIMEOUT_MS)
        val service = Intent("com.google.android.c2dm.intent.REGISTER").setPackage("com.google.android.gms")
        val bound = try {
            app.bindService(service, connection, Context.BIND_AUTO_CREATE)
        } catch (_: SecurityException) {
            false
        }
        if (!bound) finish(null, "Google Play services not available")
    }
}
