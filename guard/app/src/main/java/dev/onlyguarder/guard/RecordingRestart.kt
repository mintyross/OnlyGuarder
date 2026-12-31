package dev.onlyguarder.guard

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import androidx.core.app.NotificationCompat

/**
 * Brings recording back after the phone or the app restarted. From Android 11 on, a service that starts in the
 * background gets no camera, so the app must be open for a moment. Android lets it open itself only with the
 * permission to display over other apps. Without it, a notification asks for a tap.
 */
object RecordingRestart {
    private const val TAG = "RecordingRestart"
    private const val CHANNEL_ID = "restart"
    private const val NOTIFICATION_ID = 2
    private const val AFTER_RESTART = "after_restart"
    private const val SILENT_MS = 120_000L

    /** Sent to [BootReceiver] when the service gave no sign of life for a while. */
    const val ACTION_SERVICE_SILENT = "dev.onlyguarder.guard.SERVICE_SILENT"

    /** True when the app has to be open before it may use the camera. */
    val needsOpenApp: Boolean get() = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R

    fun canOpenItself(context: Context): Boolean = Settings.canDrawOverlays(context)

    /** True for the start of the screen that [begin] caused. */
    fun isRestart(intent: Intent?): Boolean = intent?.getBooleanExtra(AFTER_RESTART, false) == true

    fun begin(context: Context) {
        if (!needsOpenApp) {
            GuardService.start(context)
            return
        }
        // Shown in any case, because a phone can still refuse to open the app. It goes away once recording runs
        askForTap(context)
        if (!canOpenItself(context)) return
        try {
            context.startActivity(openApp(context).putExtra(AFTER_RESTART, true))
        } catch (e: RuntimeException) {
            Log.w(TAG, "The app could not open itself", e)
        }
    }

    /**
     * The running service calls this again and again, which moves an alarm further away each time. After a crash,
     * Android can stop the service for good without a word. Then the alarm goes off and recording begins again.
     */
    fun postponeAlarm(context: Context) {
        val silent = PendingIntent.getBroadcast(
            context, 0, Intent(context, BootReceiver::class.java).setAction(ACTION_SERVICE_SILENT),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        (context.getSystemService(Context.ALARM_SERVICE) as AlarmManager)
            .setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + SILENT_MS, silent)
    }

    fun askForTap(context: Context) = tell(context, "Tap to open the app, so it can use the camera.")

    /** Says that nothing is recorded, and why. It goes away once recording runs. */
    fun tell(context: Context, why: String) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Recording has stopped", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        val tap = PendingIntent.getActivity(
            context, 0, openApp(context), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        manager.notify(
            NOTIFICATION_ID,
            NotificationCompat.Builder(context, CHANNEL_ID)
                .setContentTitle("OnlyGuarder is not recording")
                .setContentText(why)
                .setSmallIcon(R.drawable.ic_shield)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setContentIntent(tap)
                .build(),
        )
    }

    /** Takes the notification away, because recording runs. */
    fun done(context: Context) {
        (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(NOTIFICATION_ID)
    }

    private fun openApp(context: Context): Intent =
        Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
}
