package dev.onlyguarder.guard

import androidx.compose.ui.graphics.Color
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File

/** The Guard and the viewer have one look, so their colours and signs are the same. */
class GuardColorsTest {
    private val page = File("../../viewer/index.html").readText()

    private fun colorsAfter(start: String): Map<String, String> =
        Regex("--([a-z-]+): (#[0-9a-f]{6});").findAll(page.substringAfter("\n  $start {").substringBefore("}")).associate { it.groupValues[1] to it.groupValues[2] }

    private fun compare(theme: String, colors: Palette) {
        val wanted = colorsAfter(theme)
        val own = mapOf(
            "bg" to colors.bg, "surface" to colors.surface, "secondary" to colors.secondary, "field" to colors.field, "line" to colors.line,
            "soft" to colors.soft, "text" to colors.text, "muted" to colors.muted, "accent" to colors.accent, "on-accent" to colors.onAccent,
            "accent-ink" to colors.accentInk, "wash" to colors.wash,
            "live" to colors.live, "motion" to colors.motion, "motion-text" to colors.motionText, "alert" to colors.alert, "danger" to colors.danger,
        )
        assertEquals(own.mapValues { wanted[it.key] }, own.mapValues { hex(it.value) })
    }

    private fun hex(color: Color): String {
        fun part(share: Float) = "%02x".format(Math.round(share * 255))
        return "#" + part(color.red) + part(color.green) + part(color.blue)
    }

    @Test fun darkColorsAreThoseOfTheViewer() = compare(":root", Palette.DARK)

    @Test fun lightColorsAreThoseOfTheViewer() = compare(":root.light", Palette.LIGHT)

    @Test
    fun signsAreThoseOfTheViewer() {
        for (sign in Sign.values()) {
            val drawn = Regex("\\n  ${sign.name.lowercase()}: \"([^\"]+)\"").find(page)?.groupValues?.get(1)
            assertEquals(sign.name, drawn, sign.path)
        }
        val icons = listOf("drawable/ic_shield", "drawable/ic_launcher_sign", "mipmap-anydpi/ic_launcher")
        for (icon in icons) assertEquals(icon, true, Sign.SHIELD.path in File("src/main/res/$icon.xml").readText())
    }
}
