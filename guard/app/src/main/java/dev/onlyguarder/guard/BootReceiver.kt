package dev.onlyguarder.guard

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Restarts recording after the phone reboots, this app was updated or the service died, if it was set up before. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED &&
            intent.action != RecordingRestart.ACTION_SERVICE_SILENT
        ) return
        if (!GuardConfig.load(context).isComplete) return
        // The owner stopped the service, so it stays stopped until they start it again
        if (!GuardConfig.isServiceEnabled(context)) return
        // Android can report the restart minutes later, when the app was already opened by hand
        if (GuardService.isStartedByApp) return
        RecordingRestart.begin(context)
    }
}
