package dev.onlyguarder.guard

import android.content.Context
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** The colours of docs/DESIGN.md. A test compares them with those of the viewer. */
@Immutable
data class Palette(
    val bg: Color,
    val surface: Color,
    val secondary: Color,
    val field: Color,
    val line: Color,
    val soft: Color,
    val text: Color,
    val muted: Color,
    val accent: Color,
    val onAccent: Color,
    /** The accent for signs and lines, which stand on a surface and not under white letters. */
    val accentInk: Color,
    val wash: Color,
    val live: Color,
    val motion: Color,
    val motionText: Color,
    val alert: Color,
    val danger: Color,
) {
    companion object {
        val DARK = Palette(
            bg = Color(0xFF0F1110),
            surface = Color(0xFF171A19),
            secondary = Color(0xFF232826),
            field = Color(0xFF0F1110),
            line = Color(0xFF353B38),
            soft = Color(0xFF272C2A),
            text = Color(0xFFF3F5F2),
            muted = Color(0xFFA5ADA8),
            accent = Color(0xFF2E6BE6),
            onAccent = Color(0xFFFFFFFF),
            accentInk = Color(0xFF7FABFF),
            wash = Color(0xFF1A2744),
            live = Color(0xFF62D394),
            motion = Color(0xFFFFB02E),
            motionText = Color(0xFFFFB02E),
            alert = Color(0xFFFF8276),
            danger = Color(0xFFA32D26),
        )
        val LIGHT = Palette(
            bg = Color(0xFFECEFEC),
            surface = Color(0xFFFBFCFB),
            secondary = Color(0xFFE6EAE6),
            field = Color(0xFFF3F5F3),
            line = Color(0xFFC2CAC5),
            soft = Color(0xFFDDE2DE),
            text = Color(0xFF161A18),
            muted = Color(0xFF545D58),
            accent = Color(0xFF1D5FD8),
            onAccent = Color(0xFFFFFFFF),
            accentInk = Color(0xFF1D5FD8),
            wash = Color(0xFFDFE8FA),
            live = Color(0xFF15794A),
            motion = Color(0xFFE07B00),
            motionText = Color(0xFF9A4D00),
            alert = Color(0xFFB3261E),
            danger = Color(0xFFB3261E),
        )
    }
}

val LocalPalette = staticCompositionLocalOf { Palette.DARK }

/** What a state means. It decides only the colour. */
enum class Tone { PLAIN, QUIET, GOOD, WAITS, ALERT }

@Composable
fun Tone.color(): Color = LocalPalette.current.let {
    when (this) {
        Tone.PLAIN -> it.text
        Tone.QUIET -> it.muted
        Tone.GOOD -> it.live
        Tone.WAITS -> it.motionText
        Tone.ALERT -> it.alert
    }
}

/** The theme is chosen on each phone and kept there. */
enum class GuardTheme(val label: String) {
    SYSTEM("System"),
    LIGHT("Light"),
    DARK("Dark");

    fun isDark(systemIsDark: Boolean): Boolean = if (this == SYSTEM) systemIsDark else this == DARK

    companion object {
        // A file of its own, because the service follows every change of the settings
        private fun prefs(context: Context) = context.getSharedPreferences("onlyguarder_look", Context.MODE_PRIVATE)

        fun load(context: Context): GuardTheme = fromName(prefs(context).getString("theme", null))

        fun save(context: Context, theme: GuardTheme) = prefs(context).edit().putString("theme", theme.name).apply()

        fun fromName(name: String?): GuardTheme = values().firstOrNull { it.name == name } ?: SYSTEM
    }
}

object Sizes {
    /** Buttons and fields. Higher than in the viewer, because here only a finger is used. */
    val control = 48.dp
    val gap = 12.dp
    val inset = 16.dp
    val corner = 12.dp
    val controlCorner = 9.dp
    val menu = 58.dp
    val menuEdge = 14.dp
    val rail = 80.dp
    val bar = 60.dp

    val headline = 22.sp
    val title = 17.sp
    val body = 15.sp
    val small = 13.sp
}

/** The drawn signs of the viewer, on a grid of 24. A test compares them with the list there. */
enum class Sign(val path: String) {
    SHIELD("M12 3l8 2.8v6c0 5-3.6 8-8 9.4-4.4-1.4-8-4.4-8-9.4v-6zM8.8 11.3a3.2 3.2 0 1 0 6.4 0a3.2 3.2 0 1 0-6.4 0"),
    CAMERA("M3.5 7h11v10h-11zM14.5 10.5l6-3v9l-6-3"),
    SERVER("M4 5h16v6H4zM4 13h16v6H4zM8 8h.01M8 16h.01"),
    PHONE("M8 3.5h8v17H8zM11 17.5h2"),
    FINGER("M4.6 8.6a8.4 8.4 0 0 1 14.8 0M5.6 16.4c.8-1.5 1.1-3 1.1-4.9a5.3 5.3 0 0 1 10.6 0c0 1.6-.1 3-.4 4.4M9 19.8c1.3-2.5 1.8-5 1.8-8.3a1.2 1.2 0 0 1 2.4 0c0 3.6-.5 6.4-1.7 9.2M16 19.2l-.7 1.7"),
    LEFT("M14 6l-6 6 6 6"),
    RIGHT("M10 6l6 6-6 6"),
    CLOSE("M6 6l12 12M18 6L6 18"),
    TICK("M5 13l4 4L19 7");

    val shape: Path by lazy { PathParser().parsePathString(path).toPath() }
}

/** Decoration for the eye. The thing it stands on carries the name. */
@Composable
fun Icon(sign: Sign, color: Color, size: Dp = 20.dp, fill: Color = Color.Transparent) {
    Canvas(Modifier.size(size)) {
        scale(this.size.width / 24f, pivot = Offset.Zero) {
            drawPath(sign.shape, fill)
            drawPath(sign.shape, color, style = Stroke(1.8f, cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
    }
}
