package dev.onlyguarder.guard

import android.content.SharedPreferences
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.lang.reflect.Proxy

class GuardConfigTest {
    private val prefs = fakePreferences()
    private val old = GuardConfig("http://192.168.1.50:8000", "hall", "token-1")

    /** Settings that are kept only in memory. */
    private fun fakePreferences(): SharedPreferences {
        val values = HashMap<String, Any?>()
        val loader = javaClass.classLoader
        val editor = Proxy.newProxyInstance(loader, arrayOf(SharedPreferences.Editor::class.java)) { self, method, args ->
            when (method.name) {
                "putString", "putBoolean" -> self.also { if (args[1] == null) values.remove(args[0]) else values[args[0] as String] = args[1] }
                "remove" -> self.also { values.remove(args[0]) }
                "apply" -> null
                else -> throw UnsupportedOperationException(method.name)
            }
        }
        return Proxy.newProxyInstance(loader, arrayOf(SharedPreferences::class.java)) { _, method, args ->
            when (method.name) {
                "edit" -> editor
                "contains" -> args[0] in values
                "getString", "getBoolean" -> values[args[0]] ?: args[1]
                else -> throw UnsupportedOperationException(method.name)
            }
        } as SharedPreferences
    }

    @Test
    fun recordingsOfAnotherCameraAreForeignWithoutARemoval() {
        for (other in listOf(old.copy(guardId = "door", deviceToken = "token-2"), old.copy(serverUrl = "http://192.168.1.60:8000", deviceToken = "token-2"))) {
            val prefs = fakePreferences()
            GuardConfig.save(prefs, old)
            assertFalse(GuardConfig.hasForeignRecordings(prefs, old))
            GuardConfig.save(prefs, other)
            assertTrue(GuardConfig.hasForeignRecordings(prefs, other))
            GuardConfig.foreignRecordingsDeleted(prefs)
            assertFalse(GuardConfig.hasForeignRecordings(prefs, other))
        }
    }

    @Test
    fun theSameCameraKeepsItsRecordings() {
        GuardConfig.save(prefs, old)
        GuardConfig.save(prefs, old.copy(serverUrl = old.serverUrl + "/", deviceToken = "token-2"))
        assertFalse(GuardConfig.hasForeignRecordings(prefs, GuardConfig.load(prefs)))
        GuardConfig.clearPairing(prefs)
        GuardConfig.save(prefs, old.copy(deviceToken = "token-3"))
        assertFalse(GuardConfig.hasForeignRecordings(prefs, GuardConfig.load(prefs)))
    }

    @Test
    fun theFirstCameraStaysTheOwnerUntilItsRecordingsAreGone() {
        val second = old.copy(guardId = "door", deviceToken = "token-2")
        GuardConfig.save(prefs, old)
        GuardConfig.save(prefs, second)
        GuardConfig.clearPairing(prefs)
        GuardConfig.save(prefs, second)
        assertTrue(GuardConfig.hasForeignRecordings(prefs, second))
        GuardConfig.save(prefs, old)
        assertFalse(GuardConfig.hasForeignRecordings(prefs, old))
    }

    @Test
    fun aSizeChosenOnThePhoneStaysUntilANewRequest() {
        assertTrue(GuardConfig.takeViewerResolution(prefs, VideoResolution.FULL_HD))
        assertFalse(GuardConfig.takeViewerResolution(prefs, VideoResolution.FULL_HD))
        assertFalse(GuardConfig.takeViewerResolution(prefs, null))
        assertTrue(GuardConfig.takeViewerResolution(prefs, VideoResolution.FULL_HD))
        assertEquals("FULL_HD", prefs.getString("resolution", null))
    }
}
