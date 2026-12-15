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
    LOW(pixelDelta = 40, changedFraction = 0.06),
    MEDIUM(pixelDelta = 25, changedFraction = 0.03),
    HIGH(pixelDelta = 15, changedFraction = 0.015),
    MAXIMUM(pixelDelta = 10, changedFraction = 0.006);

    companion object {
        val DEFAULT = MEDIUM

        // Unknown or missing saved names fall back to the default, so an old install still starts
        fun fromName(name: String?): MotionSensitivity =
            values().firstOrNull { it.name == name } ?: DEFAULT
    }
}
