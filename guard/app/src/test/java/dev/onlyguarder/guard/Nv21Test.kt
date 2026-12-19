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
