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
        fun load(context: Context): GuardConfig = load(preferences(context))

        internal fun load(prefs: SharedPreferences): GuardConfig {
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
        fun takeViewerResolution(context: Context, wanted: VideoResolution?): Boolean =
            takeViewerResolution(preferences(context), wanted)

        internal fun takeViewerResolution(prefs: SharedPreferences, wanted: VideoResolution?): Boolean {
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
        fun clearPairing(context: Context) = clearPairing(preferences(context))

        internal fun clearPairing(prefs: SharedPreferences) {
            val change = prefs.edit()
            noteUnsent(prefs, change, load(prefs))
            change
                .remove("viewer_resolution")
                .remove("paused_in_viewer")
                .remove("server_url")
                .remove("guard_id")
                .remove("device_token")
                .putBoolean("removed_notice", true)
                .apply()
        }

        /**
         * True while recordings wait on this phone that belong to another camera or server than [config].
         * They must not be sent there.
         */
        fun hasForeignRecordings(context: Context, config: GuardConfig): Boolean =
            hasForeignRecordings(preferences(context), config)

        internal fun hasForeignRecordings(prefs: SharedPreferences, config: GuardConfig): Boolean {
            val owner = prefs.getString("unsent_of", null) ?: return false
            return owner != config.camera
        }

        /** Call this after the recordings of the other camera were deleted. */
        fun foreignRecordingsDeleted(context: Context) = foreignRecordingsDeleted(preferences(context))

        internal fun foreignRecordingsDeleted(prefs: SharedPreferences) = prefs.edit().remove("unsent_of").apply()

        /** An older note stays, because the phone has recorded nothing for the camera that it is now. */
        private fun noteUnsent(prefs: SharedPreferences, change: SharedPreferences.Editor, old: GuardConfig) {
            if (!prefs.contains("unsent_of")) change.putString("unsent_of", old.camera)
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

        fun save(context: Context, config: GuardConfig) = save(preferences(context), config)

        internal fun save(prefs: SharedPreferences, config: GuardConfig) {
            val old = load(prefs)
            val change = prefs.edit()
            // Wishes of the old server do not count for the new one
            if (config.deviceToken != old.deviceToken) change.remove("viewer_resolution").remove("paused_in_viewer")
            // The phone becomes another camera without being removed first
            if (old.isComplete && old.camera != config.camera) noteUnsent(prefs, change, old)
            change
                .putString("server_url", config.serverUrl.trimEnd('/'))
                .putString("guard_id", config.guardId)
                .putString("device_token", config.deviceToken)
                .putString("motion_sensitivity", config.motionSensitivity.name)
                .apply()
        }
    }
}
