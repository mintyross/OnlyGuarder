package dev.onlyguarder.viewer

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File
import java.util.Random
import kotlin.math.cos
import kotlin.math.sin

/** pairing_code.txt was drawn by the viewer's own code, for the link in server/tests/pairing_example.json. */
class CodeReaderTest {
    private val link = JSONObject(File("../../server/tests/pairing_example.json").readText()).getString("link")
    private val code = File("src/test/resources/pairing_code.txt").readLines()
    private val width = 1280
    private val height = 720

    /** A camera picture of the code, turned by some degrees, with noise and with unused bytes at the end of each row. */
    private fun picture(degrees: Int, module: Double = 9.0, swapped: Boolean = false, rowLength: Int = width + 32): ByteArray {
        val random = Random(1)
        val angle = Math.toRadians(degrees.toDouble())
        val light = if (swapped) 30 else 215
        return ByteArray(rowLength * height) { index ->
            val x = (index % rowLength) - width / 2.0
            val y = (index / rowLength) - height / 2.0
            val column = Math.floor((x * cos(angle) + y * sin(angle)) / module + code.size / 2.0).toInt()
            val row = Math.floor((y * cos(angle) - x * sin(angle)) / module + code.size / 2.0).toInt()
            val dark = code.getOrNull(row)?.getOrNull(column) == '#'
            val inside = row in -4 until code.size + 4 && column in -4 until code.size + 4
            val value = if (!inside) 120 else if (dark) 245 - light else light
            (value + random.nextInt(21) - 10).toByte()
        }
    }

    @Test
    fun readsTheViewersCodeInEveryDirection() {
        for (degrees in listOf(0, 90, 180, 270, 7, 100)) {
            assertEquals("$degrees degrees", link, CodeReader.read(picture(degrees), width + 32, width, height))
        }
    }

    @Test
    fun readsASmallCodeAndOneWithSwappedColours() {
        assertEquals(link, CodeReader.read(picture(0, module = 4.0), width + 32, width, height))
        assertEquals(link, CodeReader.read(picture(90, swapped = true), width + 32, width, height))
    }

    @Test
    fun findsNothingInAnEmptyPicture() = assertNull(CodeReader.read(ByteArray(width * height) { 100 }, width, width, height))
}
