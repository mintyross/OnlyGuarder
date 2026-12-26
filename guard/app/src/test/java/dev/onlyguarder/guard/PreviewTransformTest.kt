package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Test

class PreviewTransformTest {

    private val resolutions = VideoResolution.values()
    private val displayTurns = listOf(0, 90, 180, 270)

    /** Where the corners of the view content land: top-left, top-right, bottom-right, bottom-left. */
    private fun corners(m: FloatArray, width: Int, height: Int): List<Pair<Float, Float>> =
        listOf(0 to 0, width to 0, width to height, 0 to height).map { (x, y) ->
            (m[0] * x + m[1] * y + m[2]) to (m[3] * x + m[4] * y + m[5])
        }

    private fun assertCorners(expected: List<Pair<Int, Int>>, actual: List<Pair<Float, Float>>, label: String) {
        expected.zip(actual).forEachIndexed { index, (want, got) ->
            assertEquals("$label, corner $index x", want.first.toFloat(), got.first, 0.5f)
            assertEquals("$label, corner $index y", want.second.toFloat(), got.second, 0.5f)
        }
    }

    /** The box corners in the order the content corners must reach them for each turn of the display. */
    private fun expectedCorners(display: Int, left: Int, top: Int, width: Int, height: Int): List<Pair<Int, Int>> {
        val box = listOf(left to top, left + width to top, left + width to top + height, left to top + height)
        // A display turned by 90 degrees needs the picture turned back by 90, so top-left goes to bottom-left
        val start = when (display) { 0 -> 0; 90 -> 3; 180 -> 2; else -> 1 }
        return List(4) { box[(start + it) % 4] }
    }

    @Test
    fun uprightFrameIsTallOnAPortraitPhoneAndWideInLandscape() {
        for (size in resolutions) {
            val tall = FrameSize(size.height, size.width)
            val wide = FrameSize(size.width, size.height)
            assertEquals(tall, PreviewFit.uprightFrame(size.width, size.height, 90, 0))
            assertEquals(wide, PreviewFit.uprightFrame(size.width, size.height, 90, 90))
            assertEquals(tall, PreviewFit.uprightFrame(size.width, size.height, 90, 180))
            assertEquals(wide, PreviewFit.uprightFrame(size.width, size.height, 90, 270))
        }
    }

    @Test
    fun boxWithTheFrameShapeIsFilledExactlyAndUpright() {
        for (size in resolutions) {
            for (sensor in listOf(0, 90, 180, 270)) {
                for (display in displayTurns) {
                    val frame = PreviewFit.uprightFrame(size.width, size.height, sensor, display)
                    // A box of the frame's shape, at half its size
                    val width = frame.width / 2
                    val height = frame.height / 2
                    val m = PreviewFit.transform(width, height, size.width, size.height, sensor, display)
                    assertCorners(
                        expectedCorners(display, 0, 0, width, height),
                        corners(m, width, height),
                        "${size.label} sensor $sensor display $display",
                    )
                }
            }
        }
    }

    @Test
    fun portraitPhoneNeedsNoTransform() {
        val m = PreviewFit.transform(1080, 1920, 1920, 1080, 90, 0)
        assertCorners(listOf(0 to 0, 1080 to 0, 1080 to 1920, 0 to 1920), corners(m, 1080, 1920), "portrait")
    }

    @Test
    fun boxWithAnotherShapeShowsTheWholeFrameCentred() {
        // A square box: each frame is limited by its long side and centred on the other
        for (display in displayTurns) {
            val landscape = display == 90 || display == 270
            val m = PreviewFit.transform(1600, 1600, 1280, 720, 90, display)
            val left = if (landscape) 0 else 350
            val top = if (landscape) 350 else 0
            val width = if (landscape) 1600 else 900
            val height = if (landscape) 900 else 1600
            assertCorners(expectedCorners(display, left, top, width, height), corners(m, 1600, 1600), "display $display")
        }
    }

    @Test
    fun emptySizesGiveNoTransform() {
        val identity = floatArrayOf(1f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 1f)
        assertEquals(identity.toList(), PreviewFit.transform(0, 100, 640, 480, 90, 0).toList())
        assertEquals(identity.toList(), PreviewFit.transform(100, 100, 0, 480, 90, 0).toList())
    }
}
