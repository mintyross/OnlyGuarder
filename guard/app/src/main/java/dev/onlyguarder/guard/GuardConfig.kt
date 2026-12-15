package dev.onlyguarder.guard

import android.content.Context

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
