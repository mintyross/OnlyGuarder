package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Test

class PictureRotationTest {

    private val g = 9.8

    @Test
    fun naturalPortraitIsZeroDegrees() {
        assertEquals(0, PictureRotation.deviceRotation(0.0, g, lastDegrees = 90))
    }

    @Test
    fun turnedLeftIsNinetyDegrees() {
        // Top edge pointing left: gravity pulls along the phone's x axis
        assertEquals(90, PictureRotation.deviceRotation(g, 0.0, lastDegrees = 0))
    }

    @Test
    fun upsideDownIsOneHundredEightyDegrees() {
        assertEquals(180, PictureRotation.deviceRotation(0.0, -g, lastDegrees = 0))
    }

    @Test
    fun turnedRightIsTwoHundredSeventyDegrees() {
        assertEquals(270, PictureRotation.deviceRotation(-g, 0.0, lastDegrees = 0))
    }

    @Test
    fun tiltedSlightlyStillSnapsToTheNearestQuarterTurn() {
        assertEquals(0, PictureRotation.deviceRotation(0.8, g, lastDegrees = 90))
        assertEquals(90, PictureRotation.deviceRotation(g, 0.8, lastDegrees = 0))
    }

    @Test
    fun weakGravityKeepsTheLastTurn() {
        // Lying flat gives almost no pull in the x and y plane, so the picture does not jump
        assertEquals(180, PictureRotation.deviceRotation(0.5, 0.5, lastDegrees = 180))
    }

    @Test
    fun cameraMountedUprightNeedsNinetyDegreeHintInPortrait() {
        assertEquals(90, PictureRotation.orientationHint(sensorOrientation = 90, deviceRotation = 0))
    }

    @Test
    fun hintCancelsThePhoneTurn() {
        assertEquals(0, PictureRotation.orientationHint(sensorOrientation = 90, deviceRotation = 90))
        assertEquals(270, PictureRotation.orientationHint(sensorOrientation = 90, deviceRotation = 180))
        assertEquals(180, PictureRotation.orientationHint(sensorOrientation = 90, deviceRotation = 270))
    }
}
