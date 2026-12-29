package dev.onlyguarder.guard

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Restarts recording after the phone reboots or this app was updated, if it was set up before. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        if (!GuardConfig.load(context).isComplete) return
        // The owner stopped the service, so it stays stopped until they start it again
        if (!GuardConfig.isServiceEnabled(context)) return
        RecordingRestart.begin(context)
    }
}
