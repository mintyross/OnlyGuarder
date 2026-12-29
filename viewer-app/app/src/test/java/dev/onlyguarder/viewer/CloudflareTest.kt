package dev.onlyguarder.viewer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File

class CloudflareTest {
    @Test
    fun opensOnlyTheTwoPagesThatTheViewerNames() {
        val viewer = File("../../viewer/index.html").readText()
        val line = viewer.lines().single { it.contains("const CLOUDFLARE = {") }
        val named = Regex("(\\w+): \"(https://[^\"]+)\"").findAll(line).associate { it.groupValues[1] to it.groupValues[2] }
        assertEquals(setOf("approval", "account"), named.keys)
        for ((page, address) in named) assertEquals(address, Cloudflare.address(page))
        for (page in listOf("", "Approval", "https://example.net")) assertNull(Cloudflare.address(page))
    }
}
