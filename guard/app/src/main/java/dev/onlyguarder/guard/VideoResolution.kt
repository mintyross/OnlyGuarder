package dev.onlyguarder.guard

/**
 * Recording sizes the owner can choose on the phone. Motion analysis always runs at 640x480,
 * so changing the size does not change how motion is measured.
 */
enum class VideoResolution(val width: Int, val height: Int, val bitrate: Int, val label: String) {
    SD(640, 480, 800_000, "480p"),
    HD(1280, 720, 2_500_000, "720p"),
    FULL_HD(1920, 1080, 4_000_000, "1080p");

    companion object {
        val DEFAULT = SD

        // Unknown or missing saved names fall back to the default, so an old install still starts
        fun fromName(name: String?): VideoResolution =
            values().firstOrNull { it.name == name } ?: DEFAULT
    }
}
