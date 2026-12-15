package dev.onlyguarder.guard

/**
 * Four sensitivity positions. Higher positions count smaller brightness changes
 * and smaller changed areas as motion, so they also produce more events.
 */
enum class MotionSensitivity(
    /** Brightness change from the previous frame that counts a pixel as changed. */
    val pixelDelta: Int,
    /** Share of sampled pixels that must change before a frame counts as motion. */
    val changedFraction: Double,
) {
    // 30 is the default luminance threshold in Frigate. Motion's default noise level is 32, so
    // pixel deltas stay near that floor, and the higher positions change the area share instead.
    LOW(pixelDelta = 40, changedFraction = 0.02),
    MEDIUM(pixelDelta = 30, changedFraction = 0.005),
    HIGH(pixelDelta = 30, changedFraction = 0.0025),
    MAXIMUM(pixelDelta = 30, changedFraction = 0.001);

    companion object {
        val DEFAULT = MEDIUM

        // Unknown or missing saved names fall back to the default, so an old install still starts
        fun fromName(name: String?): MotionSensitivity =
            values().firstOrNull { it.name == name } ?: DEFAULT
    }
}
