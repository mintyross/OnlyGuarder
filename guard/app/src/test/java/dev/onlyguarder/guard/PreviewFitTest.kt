package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PreviewFitTest {

    @Test
    fun sixteenByNineFrameFillsTheHeightOfALandscapeScreen() {
        // 1280 x 576 area: the height is the limit, so the frame is 1024 x 576 and sits in the middle
        assertEquals(FitRect(left = 128, top = 0, width = 1024, height = 576), PreviewFit.fit(1280, 576, 16, 9))
    }

    @Test
    fun fourByThreeFrameIsCentredInALandscapeArea() {
        assertEquals(FitRect(left = 256, top = 0, width = 768, height = 576), PreviewFit.fit(1280, 576, 640, 480))
    }

    @Test
    fun fourByThreeFrameIsCentredVerticallyInAPortraitArea() {
        // Width is the limit here: 600 wide, 450 high, centred top to bottom
        assertEquals(FitRect(left = 0, top = 175, width = 600, height = 450), PreviewFit.fit(600, 800, 640, 480))
    }

    @Test
    fun sixteenByNineFrameInASquareAreaIsCentredVertically() {
        assertEquals(FitRect(left = 0, top = 109, width = 500, height = 281), PreviewFit.fit(500, 500, 16, 9))
    }

    @Test
    fun frameThatMatchesTheAreaExactlyFillsIt() {
        assertEquals(FitRect(0, 0, 640, 480), PreviewFit.fit(640, 480, 640, 480))
    }

    @Test
    fun resultStaysInsideTheContainerAndKeepsTheShape() {
        val containers = listOf(Pair(1280, 576), Pair(576, 1280), Pair(900, 700), Pair(333, 777))
        val frames = listOf(Pair(640, 480), Pair(1280, 720), Pair(320, 240))
        for ((cw, ch) in containers) {
            for ((fw, fh) in frames) {
                val fit = PreviewFit.fit(cw, ch, fw, fh)
                val label = "container ${cw}x$ch, frame ${fw}x$fh"
                assertTrue("negative offset for $label", fit.left >= 0 && fit.top >= 0)
                assertTrue("frame outside container for $label",
                    fit.left + fit.width <= cw && fit.top + fit.height <= ch)
                // Integer rounding may shift the ratio by less than one pixel on the short side
                val expected = fw.toDouble() / fh
                val actual = fit.width.toDouble() / fit.height
                assertTrue("ratio changed for $label: $actual", Math.abs(expected - actual) / expected < 0.01)
            }
        }
    }

    @Test
    fun emptyContainerOrFrameGivesEmptyRectangle() {
        assertEquals(FitRect(0, 0, 0, 0), PreviewFit.fit(0, 576, 16, 9))
        assertEquals(FitRect(0, 0, 0, 0), PreviewFit.fit(1280, 0, 16, 9))
        assertEquals(FitRect(0, 0, 0, 0), PreviewFit.fit(1280, 576, 0, 9))
    }
}
