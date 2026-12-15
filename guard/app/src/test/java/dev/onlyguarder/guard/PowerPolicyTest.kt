package dev.onlyguarder.guard

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PowerPolicyTest {

    @Test
    fun recordsAboveThePauseLevel() {
        assertTrue(PowerPolicy.shouldRecord(percent = 80, charging = false))
        assertTrue(PowerPolicy.shouldRecord(percent = 20, charging = false))
    }

    @Test
    fun pausesBelowThePauseLevelWhenNotCharging() {
        assertFalse(PowerPolicy.shouldRecord(percent = 19, charging = false))
        assertFalse(PowerPolicy.shouldRecord(percent = 1, charging = false))
    }

    @Test
    fun recordsWhenChargingEvenIfLow() {
        assertTrue(PowerPolicy.shouldRecord(percent = 5, charging = true))
    }

    @Test
    fun recordsWhenTheLevelIsUnknown() {
        assertTrue(PowerPolicy.shouldRecord(percent = -1, charging = false))
    }
}
