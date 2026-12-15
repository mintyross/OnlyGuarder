package dev.onlyguarder.guard

/** Decides when recording may run, based on battery level and charging state. */
object PowerPolicy {
    const val PAUSE_BELOW_PERCENT = 20

    /**
     * Recording runs while the phone is charging or the battery is at or above the pause level.
     * A negative percent means the phone does not report its level, so recording continues.
     */
    fun shouldRecord(percent: Int, charging: Boolean): Boolean =
        charging || percent < 0 || percent >= PAUSE_BELOW_PERCENT
}
