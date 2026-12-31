package dev.onlyguarder.guard

/**
 * Four sensitivity positions. Higher positions count smaller brightness changes
 * and smaller changed areas as motion, so they also produce more events.
 */
enum class MotionSensitivity(
    /** Change in average block brightness from the previous frame that counts a block as changed. */
    val pixelDelta: Int,
    /** Share of blocks that must change before a frame counts as motion. */
    val changedFraction: Double,
    val label: String,
) {
    // Blocks average 16 pixels, so sensor noise is about four times smaller than on single pixels.
    // These values came from a simulation with noise of 12 levels per pixel, which gave no false events
    // at any position. They are a starting point and are tuned on the phone.
    LOW(pixelDelta = 25, changedFraction = 0.04, label = "Low"),
    MEDIUM(pixelDelta = 20, changedFraction = 0.015, label = "Medium"),
    HIGH(pixelDelta = 18, changedFraction = 0.007, label = "High"),
    MAXIMUM(pixelDelta = 15, changedFraction = 0.004, label = "Max");

    companion object {
        val DEFAULT = MEDIUM

        // Unknown or missing saved names fall back to the default, so an old install still starts
        fun fromName(name: String?): MotionSensitivity =
            values().firstOrNull { it.name == name } ?: DEFAULT
    }
}
