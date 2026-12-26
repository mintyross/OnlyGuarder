package dev.onlyguarder.guard

/** A rectangle in pixels, measured from the top-left corner of its container. */
data class FitRect(val left: Int, val top: Int, val width: Int, val height: Int)

/** The width and height of a picture. */
data class FrameSize(val width: Int, val height: Int)

/**
 * Sizing and turning math for the live camera preview.
 * Pure Kotlin, so it can be tested on the JVM.
 */
object PreviewFit {

    /**
     * Returns the frame's size and offset inside the container. The frame touches the container on one side
     * and is centred on the other. Returns an empty rectangle when any size is zero or negative.
     */
    fun fit(containerWidth: Int, containerHeight: Int, frameWidth: Int, frameHeight: Int): FitRect {
        if (containerWidth <= 0 || containerHeight <= 0 || frameWidth <= 0 || frameHeight <= 0) {
            return FitRect(0, 0, 0, 0)
        }
        // Compare the two scales without division: width is the limit when it gives the smaller scale
        val widthLimited = containerWidth.toLong() * frameHeight <= containerHeight.toLong() * frameWidth
        val width: Int
        val height: Int
        if (widthLimited) {
            width = containerWidth
            height = (containerWidth.toLong() * frameHeight / frameWidth).toInt()
        } else {
            height = containerHeight
            width = (containerHeight.toLong() * frameWidth / frameHeight).toInt()
        }
        return FitRect(
            left = (containerWidth - width) / 2,
            top = (containerHeight - height) / 2,
            width = width,
            height = height,
        )
    }

    /**
     * The shape of the upright picture on screen. The camera buffer is turned by the sensor mounting angle
     * and by the turn of the display, so a quarter turn in total swaps its sides.
     */
    fun uprightFrame(bufferWidth: Int, bufferHeight: Int, sensorOrientation: Int, displayDegrees: Int): FrameSize =
        if (isQuarterTurn(sensorOrientation - displayDegrees)) FrameSize(bufferHeight, bufferWidth)
        else FrameSize(bufferWidth, bufferHeight)

    /**
     * The values of the 3x3 matrix for TextureView.setTransform, row by row.
     *
     * A TextureView showing the camera already corrects for the sensor mounting angle, and stretches that picture
     * over its own bounds. Only the turn of the display is left to undo, and the stretch has to be replaced
     * with the frame's own shape. The matrix therefore maps view pixels to view pixels.
     */
    fun transform(
        viewWidth: Int,
        viewHeight: Int,
        bufferWidth: Int,
        bufferHeight: Int,
        sensorOrientation: Int,
        displayDegrees: Int,
    ): FloatArray {
        if (viewWidth <= 0 || viewHeight <= 0 || bufferWidth <= 0 || bufferHeight <= 0) {
            return floatArrayOf(1f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 1f)
        }
        val frame = uprightFrame(bufferWidth, bufferHeight, sensorOrientation, displayDegrees)
        val scale = minOf(viewWidth.toFloat() / frame.width, viewHeight.toFloat() / frame.height)
        val shownWidth = frame.width * scale
        val shownHeight = frame.height * scale

        // The picture turns against the display, clockwise on screen for a positive angle
        val turn = Math.floorMod(-displayDegrees, 360)
        // The sides before the turn, so that the picture has the shown size after it
        val scaleX = (if (isQuarterTurn(turn)) shownHeight else shownWidth) / viewWidth
        val scaleY = (if (isQuarterTurn(turn)) shownWidth else shownHeight) / viewHeight
        val cos = when (turn) { 0 -> 1f; 180 -> -1f; else -> 0f }
        val sin = when (turn) { 90 -> 1f; 270 -> -1f; else -> 0f }

        // Scale and turn around the centre of the view
        val centreX = viewWidth / 2f
        val centreY = viewHeight / 2f
        val a = cos * scaleX
        val b = -sin * scaleY
        val d = sin * scaleX
        val e = cos * scaleY
        return floatArrayOf(
            a, b, centreX - a * centreX - b * centreY,
            d, e, centreY - d * centreX - e * centreY,
            0f, 0f, 1f,
        )
    }

    private fun isQuarterTurn(degrees: Int): Boolean = Math.floorMod(degrees, 180) == 90
}
