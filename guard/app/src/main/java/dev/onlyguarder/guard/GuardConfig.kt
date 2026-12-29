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

    // Names the camera and its server. A new pairing of the same camera changes only the token
    private val camera: String get() = "$guardId ${serverUrl.trimEnd('/')}"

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

        /** The recording size for this phone. The last choice counts, whether it was made here or in the viewer. */
        fun loadResolution(context: Context): VideoResolution =
            VideoResolution.fromName(preferences(context).getString("resolution", null))

        fun saveResolution(context: Context, value: VideoResolution) {
            preferences(context).edit().putString("resolution", value.name).apply()
        }

        /**
         * Saves the size that the viewer asks for, or null when it asks for none. Returns true when this is a
         * new request, so a size chosen later on the phone stays.
         */
        fun takeViewerResolution(context: Context, wanted: VideoResolution?): Boolean {
            val prefs = preferences(context)
            if (prefs.getString("viewer_resolution", null) == wanted?.name) return false
            val change = prefs.edit().putString("viewer_resolution", wanted?.name)
            if (wanted != null) change.putString("resolution", wanted.name)
            change.apply()
            return wanted != null
        }

        /** True while recording is paused in the viewer. Kept, so a restart without the server does not end the pause. */
        fun isPausedInViewer(context: Context): Boolean = preferences(context).getBoolean("paused_in_viewer", false)

        fun setPausedInViewer(context: Context, paused: Boolean) {
            preferences(context).edit().putBoolean("paused_in_viewer", paused).apply()
        }

        /**
         * Forgets the server address, guard id and token after the owner removed this phone, and remembers
         * that it was removed, so the pairing screen can say so once. It also remembers which camera the
         * unsent recordings belong to.
         */
        fun clearPairing(context: Context) {
            val old = load(context)
            preferences(context).edit()
                .putString("unsent_of", old.camera)
                .remove("viewer_resolution")
                .remove("paused_in_viewer")
                .remove("server_url")
                .remove("guard_id")
                .remove("device_token")
                .putBoolean("removed_notice", true)
                .apply()
        }

        /**
         * True once when recordings wait on this phone that belong to another camera or server than [config].
         * They must not be sent there.
         */
        fun takeForeignRecordings(context: Context, config: GuardConfig): Boolean {
            val owner = preferences(context).getString("unsent_of", null) ?: return false
            preferences(context).edit().remove("unsent_of").apply()
            return owner != config.camera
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
            val change = preferences(context).edit()
            // Wishes of the old server do not count for the new one
            if (config.deviceToken != load(context).deviceToken) change.remove("viewer_resolution").remove("paused_in_viewer")
            change
                .putString("server_url", config.serverUrl.trimEnd('/'))
                .putString("guard_id", config.guardId)
                .putString("device_token", config.deviceToken)
                .putString("motion_sensitivity", config.motionSensitivity.name)
                .apply()
        }
    }
}
