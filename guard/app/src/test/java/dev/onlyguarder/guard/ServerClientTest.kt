package dev.onlyguarder.guard

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException

class ServerClientTest {
    private fun heartbeat(status: Int, text: String): Result<HeartbeatControl> =
        FakeServer { status to text }.use { server -> runCatching { ServerClient(server.config).sendHeartbeat(50, 0, true, false) } }

    @Test
    fun onlyTheServersOwnRefusalRemovesThePhone() {
        for (reason in listOf("guard removed", "invalid device token")) {
            assertTrue(heartbeat(401, """{"detail":"$reason"}""").exceptionOrNull() is DeviceRemovedException)
        }
        // A router or another program at the same address
        for (text in listOf("<html>Please log in</html>", "", "{}", """{"detail":"Not authenticated"}""", "[]")) {
            val problem = heartbeat(401, text).exceptionOrNull()
            assertTrue(text, problem is IOException && problem !is DeviceRemovedException)
        }
    }

    @Test
    fun readsPauseAndSizeFromTheHeartbeat() {
        val paused = heartbeat(200, """{"ok":true,"motion_sensitivity":"high","recording":false,"resolution":"FULL_HD","preview_fps":2.0}""").getOrThrow()
        assertEquals(false, paused.recording)
        assertEquals(WantedResolution(VideoResolution.FULL_HD), paused.resolution)
        assertEquals(2f, paused.previewFps)
        val free = heartbeat(200, """{"ok":true,"recording":true,"resolution":null}""").getOrThrow()
        assertEquals(true, free.recording)
        assertEquals(WantedResolution(null), free.resolution)
        // An old server, one with a problem and a size of a later version change nothing. That differs from no request
        for ((status, text) in listOf(200 to """{"ok":true}""", 200 to """{"ok":true,"resolution":"8K"}""", 500 to "broken")) {
            val nothing = heartbeat(status, text).getOrThrow()
            assertNull(nothing.recording)
            assertNull(nothing.resolution)
        }
    }

    @Test
    fun sendsNamesInEveryScript() {
        FakeServer { 200 to "{}" }.use { server ->
            for (name in listOf("Кухня", "Küche", "厨房 🎥")) {
                assertTrue(ServerClient(server.config).sendSetup(name, changeRoom = false, roomId = null))
                assertEquals(name, JSONObject(server.requests.last().body.toString(Charsets.UTF_8)).getString("label"))
            }
        }
        FakeServer { 422 to "{}" }.use { server ->
            assertFalse(ServerClient(server.config).sendSetup("x", changeRoom = false, roomId = null))
        }
    }
}
