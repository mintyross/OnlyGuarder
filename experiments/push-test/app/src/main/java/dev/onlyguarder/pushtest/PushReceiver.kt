package dev.onlyguarder.pushtest

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicInteger

/** Receives the encrypted messages from Google Play services. */
class PushReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val store = Store(context)
        var id = 0
        val body = intent.getByteArrayExtra("rawData") ?: return
        val sleeping = !(context.getSystemService(Context.POWER_SERVICE) as PowerManager).isInteractive
        try {
            val text = String(WebPushCrypto.decrypt(body, store.privateKey, store.publicPoint, store.auth))
            val message = JSONObject(text)
            val delay = System.currentTimeMillis() - message.getLong("sentAt")
            id = message.getInt("id")
            store.addLog("Received #$id after $delay ms, screen ${if (sleeping) "off" else "on"}")
            show(context, id, message.getString("title"), message.getString("text"))
        } catch (error: Exception) {
            store.addLog("Could not read a message: ${error.javaClass.simpleName}")
        }
        val pending = goAsync()
        val left = AtomicInteger(2)
        val done = { if (left.decrementAndGet() == 0) pending.finish() }
        WebTry.run(context, id, done)
        GoogleMessaging.confirm(context, intent.extras ?: Bundle(), done)
        context.sendBroadcast(Intent(ACTION_CHANGED).setPackage(context.packageName))
    }

    private fun show(context: Context, id: Int, title: String, text: String) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val builder = if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, "Movement alerts", NotificationManager.IMPORTANCE_HIGH)
            )
            Notification.Builder(context, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(context).setPriority(Notification.PRIORITY_HIGH).setDefaults(Notification.DEFAULT_ALL)
        }
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        manager.notify(
            id,
            builder.setSmallIcon(android.R.drawable.ic_dialog_alert)
                .setContentTitle(title)
                .setContentText(text)
                .setContentIntent(open)
                .setAutoCancel(true)
                .build()
        )
    }

    companion object {
        const val ACTION_CHANGED = "dev.onlyguarder.pushtest.CHANGED"
        private const val CHANNEL = "movement"
    }
}
