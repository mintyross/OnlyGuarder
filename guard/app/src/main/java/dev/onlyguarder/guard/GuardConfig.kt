package dev.onlyguarder.guard

import android.content.Context
import android.content.SharedPreferences

/** Settings saved on the phone: server address, guard id, device token and motion sensitivity. */
data class GuardConfig(
    val serverUrl: String,
    val guardId: String,
    val deviceToken: String,
    val motionSensitivity: MotionSensitivity = MotionSensitivity.DEFAULT,
) {
    val isComplete: Boolean
        get() = serverUrl.isNotBlank() && guardId.isNotBlank() && deviceToken.isNotBlank()

    companion object {
        private const val PREFS = "onlyguarder_guard"

        // Plain preferences are enough for this stage. Encrypted storage is a later hardening task.
        fun load(context: Context): GuardConfig {
            val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            return GuardConfig(
                serverUrl = prefs.getString("server_url", "") ?: "",
                guardId = prefs.getString("guard_id", "") ?: "",
                deviceToken = prefs.getString("device_token", "") ?: "",
                motionSensitivity = MotionSensitivity.fromName(prefs.getString("motion_sensitivity", null)),
            )
        }

        /** The shared preferences of the app, also used by the service to follow changes made on the screen. */
        fun preferences(context: Context): SharedPreferences =
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

        /** The recording size chosen on this phone. It is not set from the server. */
        fun loadResolution(context: Context): VideoResolution =
            VideoResolution.fromName(preferences(context).getString("resolution", null))

        fun saveResolution(context: Context, value: VideoResolution) {
            preferences(context).edit().putString("resolution", value.name).apply()
        }

        /**
         * Forgets the server address, guard id and token after the owner removed this phone, and remembers
         * that it was removed, so the pairing screen can say so once.
         */
        fun clearPairing(context: Context) {
            preferences(context).edit()
                .remove("server_url")
                .remove("guard_id")
                .remove("device_token")
                .putBoolean("removed_notice", true)
                .apply()
        }

        /** True once after the owner removed this phone. Reading it clears it. */
        fun takeRemovedNotice(context: Context): Boolean {
            val prefs = preferences(context)
            val removed = prefs.getBoolean("removed_notice", false)
            if (removed) prefs.edit().putBoolean("removed_notice", false).apply()
            return removed
        }

        /**
         * False after the owner stops the service, so a reboot does not start it again.
         * Missing means true, which keeps an install from before this flag recording after a reboot.
         */
        fun isServiceEnabled(context: Context): Boolean =
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean("service_enabled", true)

        fun setServiceEnabled(context: Context, enabled: Boolean) {
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putBoolean("service_enabled", enabled)
                .apply()
        }

        fun save(context: Context, config: GuardConfig) {
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString("server_url", config.serverUrl.trimEnd('/'))
                .putString("guard_id", config.guardId)
                .putString("device_token", config.deviceToken)
                .putString("motion_sensitivity", config.motionSensitivity.name)
                .apply()
        }
    }
}
