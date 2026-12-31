package dev.onlyguarder.guard

import android.graphics.Bitmap
import android.graphics.Canvas
import android.view.View
import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.ViewRootForTest
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsNode
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.style.TextOverflow
import androidx.activity.compose.setContent
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.android.controller.ActivityController
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/** Measures every screen in every state. With GUARD_PICTURES set to a folder, the pictures are kept there. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34])
class GuardLookTest {
    @get:Rule val rule = createEmptyComposeRule()

    private var shown by mutableStateOf(GuardUiState())
    private var opened: ActivityController<ComponentActivity>? = null

    private fun open(width: Int, height: Int, letters: Float = 1f) {
        val turn = if (width > height) "land" else "port"
        RuntimeEnvironment.setQualifiers("w${width}dp-h${height}dp-$turn-xhdpi")
        RuntimeEnvironment.setFontScale(letters)
        // Otherwise the screen before this one would be measured again
        close()
        opened = Robolectric.buildActivity(ComponentActivity::class.java).setup().also { it.get().setContent { GuardUi(shown) } }
    }

    @After
    fun close() {
        opened?.pause()?.stop()?.destroy()
        opened = null
    }

    /** All parts on the screen and in its windows, not joined with their neighbours. */
    private fun parts(): List<SemanticsNode> =
        rule.onAllNodes(SemanticsMatcher("anything") { true }, useUnmergedTree = true).fetchSemanticsNodes()

    private fun SemanticsNode.words(): String? = config.getOrNull(SemanticsProperties.Text)?.joinToString(" ") { it.text }

    private fun SemanticsNode.written(): TextLayoutResult? {
        val found = mutableListOf<TextLayoutResult>()
        config.getOrNull(SemanticsActions.GetTextLayoutResult)?.action?.invoke(found)
        return found.firstOrNull()
    }

    private fun faults(name: String): List<String> = parts().flatMap { part ->
        val density = part.layoutInfo.density.density
        val seen = part.boundsInRoot
        val out = mutableListOf<String>()
        val label = part.words() ?: part.config.getOrNull(SemanticsProperties.ContentDescription)?.joinToString() ?: "?"
        if (seen.width > 0 && seen.width + 1.5f < part.size.width) out += "is cut at its side"
        part.written()?.let { text ->
            val mayBeCut = text.layoutInput.overflow == TextOverflow.Ellipsis
            val widest = (0 until text.lineCount).maxOf { text.getLineRight(it) - text.getLineLeft(it) }
            // What is typed moves inside its field
            val isTyped = part.config.getOrNull(SemanticsProperties.EditableText) != null
            if (!mayBeCut && !isTyped && widest > min(text.size.width, part.size.width) + 1.5f) out += "is wider than its place"
            if (!mayBeCut && text.didOverflowHeight) out += "is higher than its place"
        }
        if (part.config.contains(SemanticsActions.OnClick) && part.config.getOrNull(SemanticsProperties.EditableText) == null) {
            if (part.size.height < 44 * density || part.size.width < 44 * density) out += "is too small for a finger, ${part.size}"
        }
        out.map { "$name: \"${label.take(40)}\" $it" }
    }

    private fun everyState(check: (String) -> List<String>): List<String> = GuardStates.all.flatMap { (name, state) ->
        shown = state.copy(dark = shown.dark)
        rule.waitForIdle()
        check(name)
    }

    private fun fits(width: Int, height: Int) {
        val found = listOf(1f, 1.3f, 2f).flatMap { letters ->
            open(width, height, letters)
            everyState { faults("$it, letters $letters") }
        }
        assertEquals(emptyList<String>(), found)
    }

    @Test fun fitsASmallPhone() = fits(320, 568)
    @Test fun fitsAPhone() = fits(393, 780)
    @Test fun fitsASmallPhoneOnItsSide() = fits(568, 320)
    @Test fun fitsAPhoneOnItsSide() = fits(780, 393)
    @Test fun fitsATablet() = fits(800, 1280)
    @Test fun fitsATabletOnItsSide() = fits(1280, 800)

    @Test fun everyTextCanBeReadInTheDark() = canBeRead(dark = true)
    @Test fun everyTextCanBeReadInTheLight() = canBeRead(dark = false)

    private fun canBeRead(dark: Boolean) {
        shown = shown.copy(dark = dark)
        // Tall, so that nothing has to be scrolled to
        open(393, 2000)
        val found = everyState { name ->
            val pictures = mutableMapOf<View, Bitmap>()
            parts().mapNotNull { part ->
                val text = part.written() ?: return@mapNotNull null
                if (part.words().isNullOrBlank() || isSwitchedOff(part)) return@mapNotNull null
                val picture = pictures.getOrPut((part.root as ViewRootForTest).view) { draw((part.root as ViewRootForTest).view) }
                val box = part.boundsInRoot
                if (box.width < 1 || box.height < 1) return@mapNotNull null
                val behind = mostOften(picture, box.left.toInt(), box.top.toInt(), box.right.toInt(), box.bottom.toInt())
                val contrast = contrast(text.layoutInput.style.color.toArgb(), behind)
                if (contrast < 4.5) "$name: \"${part.words()}\" has %.1f".format(contrast) else null
            }
        }
        assertEquals(emptyList<String>(), found)
    }

    private fun isSwitchedOff(part: SemanticsNode): Boolean =
        generateSequence(part) { it.parent }.any { it.config.contains(SemanticsProperties.Disabled) }

    private fun draw(view: View): Bitmap = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888).also { view.draw(Canvas(it)) }

    private fun mostOften(picture: Bitmap, left: Int, top: Int, right: Int, bottom: Int): Int {
        val counts = HashMap<Int, Int>()
        for (y in max(top, 0) until min(bottom, picture.height)) for (x in max(left, 0) until min(right, picture.width)) {
            counts.merge(picture.getPixel(x, y), 1, Int::plus)
        }
        return counts.maxBy { it.value }.key
    }

    private fun contrast(one: Int, other: Int): Double {
        fun light(color: Int): Double {
            fun part(shift: Int): Double {
                val share = (color shr shift and 255) / 255.0
                return if (share <= .04045) share / 12.92 else ((share + .055) / 1.055).pow(2.4)
            }
            return .2126 * part(16) + .7152 * part(8) + .0722 * part(0)
        }
        val (dark, bright) = listOf(light(one), light(other)).sorted()
        return (bright + .05) / (dark + .05)
    }

    @Test
    fun picturesAreKept() {
        val folder = File(System.getenv("GUARD_PICTURES") ?: return).apply { mkdirs() }
        for ((width, height) in listOf(393 to 780, 780 to 393)) for (dark in listOf(true, false)) {
            shown = shown.copy(dark = dark)
            open(width, height)
            everyState { name ->
                parts().map { (it.root as ViewRootForTest).view }.distinct().forEachIndexed { index, view ->
                    val file = File(folder, "${name.replace(Regex("\\W+"), "-")}-$width-${if (dark) "dark" else "light"}-$index.png")
                    file.outputStream().use { draw(view).compress(Bitmap.CompressFormat.PNG, 100, it) }
                }
                emptyList()
            }
        }
    }
}
