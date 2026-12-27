package dev.onlyguarder.guard

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test

class Nv21Test {

    @Test
    fun copiesLumaRowsWithoutTheRowPadding() {
        // A 4x4 luma plane with a row stride of 6 bytes, where the last two bytes of each row are padding
        val luma = ByteArray(6 * 4) { 0x7F }
        for (row in 0 until 4) for (col in 0 until 4) luma[row * 6 + col] = (row * 10 + col).toByte()
        val chroma = ByteArray(8) { 0 }
        val packed = Nv21.pack(4, 4, luma, 6, chroma, chroma, 4, 2)

        val expectedLuma = ByteArray(16) { i -> ((i / 4) * 10 + i % 4).toByte() }
        assertArrayEquals(expectedLuma, packed.copyOfRange(0, 16))
        assertEquals(24, packed.size)
    }

    @Test
    fun interleavesVBeforeUAndHonorsChromaStrides() {
        val luma = ByteArray(16)
        // Chroma planes with a row stride of 8 and a pixel stride of 2, as semi-planar phones report them
        val u = ByteArray(16) { 0 }
        val v = ByteArray(16) { 0 }
        for (row in 0 until 2) for (col in 0 until 2) {
            val index = row * 8 + col * 2
            u[index] = (100 + row * 10 + col).toByte()
            v[index] = (200 + row * 10 + col).toByte()
        }
        val packed = Nv21.pack(4, 4, luma, 4, u, v, 8, 2)

        val chromaPart = packed.copyOfRange(16, 24)
        val expected = byteArrayOf(
            (200).toByte(), (100).toByte(),
            (201).toByte(), (101).toByte(),
            (210).toByte(), (110).toByte(),
            (211).toByte(), (111).toByte(),
        )
        assertArrayEquals(expected, chromaPart)
    }

    // A frame 4 wide and 2 high: luma 0..7, then two chroma pairs
    private val frame = byteArrayOf(0, 1, 2, 3, 4, 5, 6, 7, 50, 60, 51, 61)

    @Test
    fun rotatesClockwiseAndKeepsChromaPairsTogether() {
        assertArrayEquals(byteArrayOf(4, 0, 5, 1, 6, 2, 7, 3, 50, 60, 51, 61), Nv21.rotate(frame, 4, 2, 90))
        assertArrayEquals(byteArrayOf(7, 6, 5, 4, 3, 2, 1, 0, 51, 61, 50, 60), Nv21.rotate(frame, 4, 2, 180))
        assertArrayEquals(byteArrayOf(3, 7, 2, 6, 1, 5, 0, 4, 51, 61, 50, 60), Nv21.rotate(frame, 4, 2, 270))
        assertArrayEquals(frame, Nv21.rotate(frame, 4, 2, 0))
    }

    @Test
    fun fourQuarterTurnsGiveTheFrameBack() {
        val source = ByteArray(8 * 6 * 3 / 2) { it.toByte() }
        var turned = source
        var width = 8
        var height = 6
        repeat(4) {
            turned = Nv21.rotate(turned, width, height, 90)
            width = height.also { height = width }
        }
        assertArrayEquals(source, turned)
    }

    @Test
    fun rejectsOddSizes() {
        try {
            Nv21.pack(3, 4, ByteArray(12), 3, ByteArray(4), ByteArray(4), 2, 1)
            fail("an odd width must be refused")
        } catch (expected: IllegalArgumentException) {
            // expected
        }
    }
}
