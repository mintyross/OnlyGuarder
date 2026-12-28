package dev.onlyguarder.viewer

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Test

class PartOfFileTest {
    private val file = ByteArray(1000) { it.toByte() }

    private fun part(from: Int, to: Int) =
        PartOfFile.of(file.copyOfRange(from, to + 1).inputStream(), "bytes $from-$to/${file.size}")

    @Test
    fun aReaderThatSkipsToTheStartGetsThePart() {
        val stream = part(300, 599)
        assertEquals(1000, stream.available())
        var left = 300L
        while (left > 0) left -= stream.skip(minOf(left, 128))
        assertArrayEquals(file.copyOfRange(300, 600), stream.readBytes())
    }

    @Test
    fun aReaderThatDoesNotSkipGetsThePartToo() {
        assertArrayEquals(file.copyOfRange(300, 600), part(300, 599).readBytes())
    }

    @Test
    fun skippingFurtherLeavesOutData() {
        val stream = part(300, 599)
        assertEquals(300, stream.skip(300))
        assertEquals(10, stream.skip(10))
        assertArrayEquals(file.copyOfRange(310, 600), stream.readBytes())
    }

    @Test
    fun aWholeFileStaysAsItIs() {
        val body = file.inputStream()
        assertSame(body, PartOfFile.of(body, null))
        assertSame(body, PartOfFile.of(body, "bytes */1000"))
    }
}
