package dev.onlyguarder.viewer

import dev.onlyguarder.viewer.Silence.Step
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test

class SilenceTest {
    private fun next(home: String, told: Long) = Silence.next(JSONObject(home), told)

    @Test
    fun aSilenceIsShownOnceAndANewOneAgain() {
        val silent = """{"type":"home","silent":true,"since":5000,"alarm":true}"""
        assertEquals(Step.SHOW, next(silent, 0))
        assertEquals(Step.NOTHING, next(silent, 5000))
        assertEquals(Step.SHOW, next(silent, 4000))
    }

    @Test
    fun theAlarmFromGoogleOnlyGetsItsTime() {
        assertEquals(Step.ADD_TIME, next("""{"silent":true,"since":5000,"alarm":true}""", Silence.TIME_UNKNOWN))
    }

    @Test
    fun aShortOrPausedSilenceAndAnOlderIntroducerCauseNoAlarm() {
        for (told in listOf(0L, 5000L, Silence.TIME_UNKNOWN)) assertEquals(Step.NOTHING, next("""{"silent":true,"since":5000}""", told))
    }

    @Test
    fun anAlarmThatCameLateIsCorrected() {
        for (told in listOf(5000L, Silence.TIME_UNKNOWN)) assertEquals(Step.HOME_IS_BACK, next("""{"silent":false,"since":null}""", told))
        assertEquals(Step.NOTHING, next("""{"silent":false,"since":null}""", 0))
    }
}
