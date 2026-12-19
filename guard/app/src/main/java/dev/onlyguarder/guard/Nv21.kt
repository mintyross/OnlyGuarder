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
}
