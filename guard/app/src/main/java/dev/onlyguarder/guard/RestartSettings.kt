package dev.onlyguarder.guard

import android.app.Activity
import android.app.AppOpsManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Process
import android.provider.Settings

/** A setting that the phone needs before this app can record again by itself after a restart. */
enum class RestartSetting(val label: String) {
    AUTOSTART("Autostart"),
    OVERLAY("Display over other apps"),
    POP_UP("Display pop-up windows while running in the background"),
}

/** Finds the settings that are still missing. Phones by Xiaomi have two of their own besides Android's. */
object RestartSettings {
    // Xiaomi's numbers for its own permissions
    private const val OP_AUTOSTART = 10008
    private const val OP_POP_UP = 10021

    private val isXiaomi = Build.MANUFACTURER.equals("Xiaomi", ignoreCase = true)

    /** The settings to change, or null on a phone that needs none. */
    fun missing(context: Context): List<RestartSetting>? {
        if (!isXiaomi && !RecordingRestart.needsOpenApp) return null
        return buildList {
            if (isXiaomi && !isAllowed(context, OP_AUTOSTART)) add(RestartSetting.AUTOSTART)
            if (RecordingRestart.needsOpenApp && !RecordingRestart.canOpenItself(context)) add(RestartSetting.OVERLAY)
            if (RecordingRestart.needsOpenApp && isXiaomi && !isAllowed(context, OP_POP_UP)) add(RestartSetting.POP_UP)
        }
    }

    /** Opens the page of a setting, or the app's own page in Android's settings when the phone has no such page. */
    fun open(activity: Activity, setting: RestartSetting) {
        val app = Uri.parse("package:${activity.packageName}")
        val page = when (setting) {
            RestartSetting.AUTOSTART -> Intent("miui.intent.action.OP_AUTO_START").addCategory(Intent.CATEGORY_DEFAULT)
            RestartSetting.OVERLAY -> Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, app)
            RestartSetting.POP_UP -> Intent("miui.intent.action.APP_PERM_EDITOR").putExtra("extra_pkgname", activity.packageName)
        }
        for (intent in listOf(page, Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, app))) {
            try {
                activity.startActivity(intent)
                return
            } catch (_: ActivityNotFoundException) {
                // The next one is tried
            } catch (_: SecurityException) {
                // The phone keeps this page for itself
            }
        }
    }

    /** Android offers no public way to read Xiaomi's permissions. One that cannot be read counts as missing. */
    private fun isAllowed(context: Context, op: Int): Boolean = try {
        val check = AppOpsManager::class.java.getMethod("checkOpNoThrow", Integer.TYPE, Integer.TYPE, String::class.java)
        check.invoke(context.getSystemService(Context.APP_OPS_SERVICE), op, Process.myUid(), context.packageName) == AppOpsManager.MODE_ALLOWED
    } catch (_: ReflectiveOperationException) {
        false
    }
}
