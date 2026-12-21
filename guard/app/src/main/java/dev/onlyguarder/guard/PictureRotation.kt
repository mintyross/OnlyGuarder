package dev.onlyguarder.guard

import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.roundToInt

/**
 * Works out the turn of the picture from the direction of gravity, so footage plays with its top pointing up,
 * as on a video site, whichever way the phone is standing. Pure Kotlin, so it can be tested on the JVM.
 */
object PictureRotation {
    // Below this pull the phone lies flat or is moving, so the last known turn is kept
    private const val MIN_GRAVITY = 3.0

    /**
     * Returns how far the phone is turned counter-clockwise from its natural portrait: 0, 90, 180 or 270 degrees.
     * x and y are the accelerometer values in m/s² on the phone's own axes. Keeps lastDegrees when the reading is too weak.
     */
    fun deviceRotation(x: Double, y: Double, lastDegrees: Int): Int {
        if (hypot(x, y) < MIN_GRAVITY) return lastDegrees
        // Gravity reads as the phone's up direction, so its angle in the x and y plane is the turn
        val angle = Math.toDegrees(atan2(x, y))
        val quarterTurns = (angle / QUARTER_TURN).roundToInt()
        return normalize(quarterTurns * QUARTER_TURN)
    }

    /**
     * The orientation hint for MediaRecorder: the mounting angle of the camera sensor minus the turn of the phone,
     * so the picture comes out upright. Both values are in degrees.
     */
    fun orientationHint(sensorOrientation: Int, deviceRotation: Int): Int =
        normalize(sensorOrientation - deviceRotation)

    private fun normalize(degrees: Int): Int = ((degrees % FULL_TURN) + FULL_TURN) % FULL_TURN

    private const val QUARTER_TURN = 90
    private const val FULL_TURN = 360
}
