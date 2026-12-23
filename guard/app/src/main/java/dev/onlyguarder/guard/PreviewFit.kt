package dev.onlyguarder.guard

/** A rectangle in pixels, measured from the top-left corner of its container. */
data class FitRect(val left: Int, val top: Int, val width: Int, val height: Int)

/**
 * Scales a frame to the largest size that fits inside a container, keeps its aspect ratio and centres it.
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
}
