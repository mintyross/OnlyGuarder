package dev.onlyguarder.guard

/**
 * Packs the planes of a YUV_420_888 frame into NV21, the layout Android can compress to JPEG.
 * It is plain byte arithmetic, so it is tested on the JVM without a camera.
 * Width and height must be even, as they are for every recording size the phone uses.
 */
object Nv21 {
    fun pack(
        width: Int,
        height: Int,
        luma: ByteArray,
        lumaRowStride: Int,
        chromaU: ByteArray,
        chromaV: ByteArray,
        chromaRowStride: Int,
        chromaPixelStride: Int,
    ): ByteArray {
        require(width > 0 && height > 0 && width % 2 == 0 && height % 2 == 0) { "frame size must be even" }
        val out = ByteArray(width * height * 3 / 2)
        var offset = 0
        for (row in 0 until height) {
            System.arraycopy(luma, row * lumaRowStride, out, offset, width)
            offset += width
        }
        // NV21 stores the chroma pairs as V then U, one pair for each 2x2 block of pixels
        for (row in 0 until height / 2) {
            for (col in 0 until width / 2) {
                val index = row * chromaRowStride + col * chromaPixelStride
                out[offset++] = chromaV[index]
                out[offset++] = chromaU[index]
            }
        }
        return out
    }

    /**
     * Turns an NV21 frame clockwise by 0, 90, 180 or 270 degrees.
     * After 90 or 270 degrees the picture is [height] wide and [width] high.
     */
    fun rotate(nv21: ByteArray, width: Int, height: Int, degrees: Int): ByteArray {
        require(degrees in listOf(0, 90, 180, 270)) { "the turn must be a quarter turn" }
        if (degrees == 0) return nv21
        val out = ByteArray(width * height * 3 / 2)
        turn(nv21, out, 0, width, height, degrees, bytesPerCell = 1)
        // Chroma has one V and U pair for each 2x2 block, and a pair moves as one cell
        turn(nv21, out, width * height, width / 2, height / 2, degrees, bytesPerCell = 2)
        return out
    }

    private fun turn(source: ByteArray, out: ByteArray, start: Int, columns: Int, rows: Int, degrees: Int, bytesPerCell: Int) {
        val outColumns = if (degrees == 180) columns else rows
        var from = start
        for (row in 0 until rows) {
            for (column in 0 until columns) {
                val outRow: Int
                val outColumn: Int
                when (degrees) {
                    90 -> { outRow = column; outColumn = rows - 1 - row }
                    180 -> { outRow = rows - 1 - row; outColumn = columns - 1 - column }
                    else -> { outRow = columns - 1 - column; outColumn = row }
                }
                val to = start + (outRow * outColumns + outColumn) * bytesPerCell
                for (byte in 0 until bytesPerCell) out[to + byte] = source[from++]
            }
        }
    }
}
