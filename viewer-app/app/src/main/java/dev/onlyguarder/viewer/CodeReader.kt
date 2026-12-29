package dev.onlyguarder.viewer

import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.LuminanceSource
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader

/** Finds a QR code in the brightness values of a camera picture. The picture may be turned in any direction. */
object CodeReader {
    private val HINTS = mapOf(
        DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
        DecodeHintType.TRY_HARDER to true,
    )

    fun read(brightness: ByteArray, rowLength: Int, width: Int, height: Int): String? {
        val picture = PlanarYUVLuminanceSource(brightness, rowLength, height, 0, 0, width, height, false)
        // A dark screen can show the code with light and dark swapped
        return read(picture) ?: read(picture.invert())
    }

    private fun read(picture: LuminanceSource): String? = try {
        QRCodeReader().decode(BinaryBitmap(HybridBinarizer(picture)), HINTS).text
    } catch (_: ReaderException) {
        null
    }
}
