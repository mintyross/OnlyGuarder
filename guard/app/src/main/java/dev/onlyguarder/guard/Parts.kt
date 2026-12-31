package dev.onlyguarder.guard

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.autofill.AutofillNode
import androidx.compose.ui.autofill.AutofillType
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalAutofill
import androidx.compose.ui.platform.LocalAutofillTree
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.error
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlin.math.max
import kotlin.math.min

// The parts that every screen is built from. They are those of the viewer: a box with rows, and lines around things

/** Text on one line. Only names that people gave may be cut, and they say so with [name]. */
@Composable
fun Label(
    text: String,
    modifier: Modifier = Modifier,
    color: Color = LocalPalette.current.text,
    size: TextUnit = Sizes.body,
    weight: FontWeight = FontWeight.SemiBold,
    name: Boolean = false,
) {
    Text(
        text, modifier, color = color, fontSize = size, fontWeight = weight, letterSpacing = 0.sp, maxLines = 1, softWrap = false,
        overflow = if (name) TextOverflow.Ellipsis else TextOverflow.Clip,
    )
}

/** A sentence, which may need several lines. */
@Composable
fun Words(text: String, modifier: Modifier = Modifier, tone: Tone = Tone.QUIET) {
    Text(text, modifier, color = tone.color(), fontSize = Sizes.body, letterSpacing = 0.sp, lineHeight = Sizes.title * 1.25f)
}

/** Nothing jumps into its place. Android skips this for people who switched animations off. */
@Composable
fun Modifier.enters(from: Dp = 10.dp): Modifier {
    val there = remember { Animatable(0f) }
    LaunchedEffect(Unit) { there.animateTo(1f, tween(260)) }
    return graphicsLayer {
        alpha = there.value
        translationY = (1 - there.value) * from.toPx()
    }
}

/** A colour that changes in a moment instead of at once. */
@Composable
private fun softly(color: Color): Color = animateColorAsState(color, tween(180), label = "colour").value

/** A box with a title, at most one state beside it, and rows. */
@Composable
fun Panel(title: String, state: String = "", tone: Tone = Tone.QUIET, content: @Composable ColumnScope.() -> Unit) {
    val colors = LocalPalette.current
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(Sizes.corner)).background(colors.surface)
            .border(1.dp, colors.line, RoundedCornerShape(Sizes.corner)),
    ) {
        Apart(Modifier.heightIn(min = 52.dp).padding(horizontal = Sizes.inset, vertical = 6.dp)) {
            Label(title, Modifier.semantics { heading() }, size = Sizes.title)
            Label(state, color = tone.color())
        }
        Line(colors.line)
        content()
    }
}

@Composable
fun Line(color: Color = LocalPalette.current.soft) {
    Box(Modifier.fillMaxWidth().height(1.dp).background(color))
}

/** Something to know: a name and its value. */
@Composable
fun Fact(name: String, value: String, tone: Tone = Tone.PLAIN, isName: Boolean = false) {
    Apart(Modifier.semantics(mergeDescendants = true) {}.heightIn(min = 46.dp).padding(horizontal = Sizes.inset, vertical = 6.dp)) {
        Label(name, color = LocalPalette.current.muted, weight = FontWeight.Normal)
        Label(value, color = tone.color(), name = isName)
    }
}

/** Two texts at the two ends of a line. When they do not fit, the second one takes a line of its own. */
@Composable
fun Apart(modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    Layout(content, modifier.fillMaxWidth()) { measurables, constraints ->
        val loose = constraints.copy(minWidth = 0, minHeight = 0)
        val left = measurables[0].measure(loose)
        val right = measurables[1].measure(loose)
        val width = constraints.maxWidth
        val stacked = left.width + right.width + 12.dp.roundToPx() > width
        val used = if (stacked) left.height + right.height else max(left.height, right.height)
        val height = max(used, constraints.minHeight)
        layout(width, height) {
            val top = (height - used) / 2
            left.place(0, if (stacked) top else (height - left.height) / 2)
            right.place(width - right.width, if (stacked) top + left.height else (height - right.height) / 2)
        }
    }
}

/** Something to press: a name and an arrow. */
@Composable
fun Item(name: String, onClick: () -> Unit, tone: Tone = Tone.PLAIN, sign: Sign? = null, arrow: Boolean = true) {
    Row(
        Modifier.fillMaxWidth().clickable(role = Role.Button, onClick = onClick).heightIn(min = 54.dp)
            .padding(horizontal = Sizes.inset, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (sign != null) Icon(sign, LocalPalette.current.accentInk)
        Text(name, Modifier.weight(1f), color = tone.color(), fontSize = Sizes.body, fontWeight = FontWeight.SemiBold, letterSpacing = 0.sp)
        if (arrow) Icon(Sign.RIGHT, LocalPalette.current.muted, 18.dp)
    }
}

/** One of several rows, marked with a tick. */
@Composable
fun Pick(name: String, chosen: Boolean, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().selectable(chosen, role = Role.RadioButton, onClick = onClick).heightIn(min = 50.dp)
            .padding(horizontal = Sizes.inset, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Label(name, Modifier.weight(1f), color = if (chosen) LocalPalette.current.text else LocalPalette.current.muted, name = true)
        if (chosen) Icon(Sign.TICK, LocalPalette.current.accentInk)
    }
}

/** On or off. */
@Composable
fun Toggle(name: String, on: Boolean, enabled: Boolean, onChange: (Boolean) -> Unit) {
    val colors = LocalPalette.current
    Row(
        Modifier.fillMaxWidth().toggleable(on, enabled, Role.Switch, onChange).heightIn(min = 54.dp)
            .padding(horizontal = Sizes.inset).alpha(if (enabled) 1f else .5f),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Label(name, Modifier.weight(1f))
        Box(
            Modifier.size(24.dp).clip(RoundedCornerShape(6.dp)).background(softly(if (on) colors.accent else colors.field))
                .border(1.dp, if (on) colors.accent else colors.line, RoundedCornerShape(6.dp)),
            contentAlignment = Alignment.Center,
        ) { if (on) Icon(Sign.TICK, colors.onAccent, 18.dp) }
    }
}

/** What to know, or what went wrong, inside a box. */
@Composable
fun Note(text: String, tone: Tone = Tone.QUIET) {
    val spoken = if (tone == Tone.ALERT) Modifier.semantics { liveRegion = LiveRegionMode.Assertive } else Modifier
    Words(text, spoken.fillMaxWidth().padding(horizontal = Sizes.inset, vertical = 12.dp), tone)
}

/** What stays wrong until it is right again, above everything else. */
@Composable
fun Warning(text: String, tone: Tone) {
    val colors = LocalPalette.current
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(Sizes.corner)).background(colors.surface)
            .border(1.dp, tone.color(), RoundedCornerShape(Sizes.corner)).padding(horizontal = Sizes.inset, vertical = 12.dp)
            .semantics { liveRegion = LiveRegionMode.Polite },
    ) { Words(text, tone = Tone.PLAIN) }
}

/** A button. The main one of a screen has the colour of OnlyGuarder. */
@Composable
fun Action(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, main: Boolean = true, enabled: Boolean = true, busy: Boolean = false, danger: Boolean = false) {
    val colors = LocalPalette.current
    val back = if (danger) colors.danger else if (main) colors.accent else colors.surface
    val front = if (danger) Color.White else if (main) colors.onAccent else colors.text
    val shape = RoundedCornerShape(Sizes.controlCorner)
    Row(
        modifier.fillMaxWidth().alpha(if (enabled || busy) 1f else .5f).clip(shape).background(back)
            .border(1.dp, if (main || danger) back else colors.line, shape)
            .clickable(enabled && !busy, role = Role.Button, onClick = onClick)
            .heightIn(min = Sizes.control).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterHorizontally),
    ) {
        if (busy) CircularProgressIndicator(Modifier.size(16.dp), color = front, strokeWidth = 2.dp)
        Label(label, color = front)
    }
}

/** A few values beside each other. When the letters are too large for that, they stand below each other. */
@Composable
fun <T> Choice(name: String?, options: List<Pair<T, String>>, chosen: T, onChoose: (T) -> Unit) {
    val colors = LocalPalette.current
    val shape = RoundedCornerShape(Sizes.controlCorner)
    Column(Modifier.fillMaxWidth().padding(start = Sizes.inset, end = Sizes.inset, top = 12.dp, bottom = 14.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
        if (name != null) Label(name, color = colors.muted, size = Sizes.small, weight = FontWeight.Normal)
        Layout(
            content = {
                options.forEach { (value, label) ->
                    val on = value == chosen
                    Box(
                        Modifier.background(softly(if (on) colors.accent else colors.surface))
                            .selectable(on, role = Role.RadioButton) { onChoose(value) }
                            .heightIn(min = Sizes.control).padding(horizontal = 6.dp),
                        contentAlignment = Alignment.Center,
                    ) { Label(label, color = if (on) colors.onAccent else colors.text) }
                }
            },
            // The lines between the values are what shows through
            modifier = Modifier.fillMaxWidth().selectableGroup()
                .clip(shape).background(colors.line).border(1.dp, colors.line, shape),
        ) { measurables, constraints ->
            val line = 1.dp.roundToPx()
            val room = constraints.maxWidth - line * (measurables.size - 1)
            val wanted = measurables.map { it.maxIntrinsicWidth(Constraints.Infinity) }
            val equal = room / measurables.size
            val beside = wanted.sum() <= room
            val widths = when {
                !beside -> wanted.map { constraints.maxWidth }
                wanted.all { it <= equal } -> wanted.map { equal }
                else -> wanted.map { it + (room - wanted.sum()) / wanted.size }
            }.toMutableList()
            // What the division left over
            if (beside) widths[widths.lastIndex] += room - widths.sum()
            val height = measurables.zip(widths).maxOf { (part, width) -> part.minIntrinsicHeight(width) }
            val parts = measurables.zip(widths).map { (part, width) -> part.measure(Constraints.fixed(width, height)) }
            layout(constraints.maxWidth, if (beside) height else (height + line) * parts.size - line) {
                var x = 0
                var y = 0
                for (part in parts) {
                    part.place(x, y)
                    if (beside) x += part.width + line else y += height + line
                }
            }
        }
    }
}

/** A field with its name above it. */
@Composable
fun Field(
    name: String,
    value: String,
    onChange: (String) -> Unit,
    example: String = "",
    keyboard: KeyboardType = KeyboardType.Text,
    secret: Boolean = false,
    code: Boolean = false,
    wrong: Boolean = false,
    onSend: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val colors = LocalPalette.current
    val touched = remember { MutableInteractionSource() }
    val focused by touched.collectIsFocusedAsState()
    val shape = RoundedCornerShape(Sizes.controlCorner)
    val style = TextStyle(
        color = colors.text, fontSize = if (code) Sizes.headline else Sizes.body,
        fontFamily = if (code) FontFamily.Monospace else FontFamily.Default,
        letterSpacing = if (code) Sizes.headline * .12f else TextUnit.Unspecified,
        textAlign = if (code) TextAlign.Center else TextAlign.Start,
    )
    Column(
        Modifier.fillMaxWidth().padding(start = Sizes.inset, end = Sizes.inset, top = 12.dp, bottom = 2.dp),
        verticalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        Label(name, color = colors.muted, size = Sizes.small, weight = FontWeight.Normal)
        BasicTextField(
            value, onChange,
            modifier.fillMaxWidth().then(if (secret) Modifier.fillable(onChange) else Modifier).semantics {
                contentDescription = name
                if (wrong) error("Wrong")
            },
            textStyle = style, singleLine = true, cursorBrush = SolidColor(colors.text), interactionSource = touched,
            visualTransformation = if (secret) PasswordVisualTransformation() else VisualTransformation.None,
            keyboardOptions = KeyboardOptions(
                keyboardType = if (secret) KeyboardType.Password else keyboard, autoCorrectEnabled = false,
                imeAction = if (onSend == null) ImeAction.Next else ImeAction.Done,
            ),
            keyboardActions = KeyboardActions(onDone = { onSend?.invoke() }),
            decorationBox = { inner ->
                Box(
                    Modifier.fillMaxWidth().clip(shape).background(colors.field)
                        .border(if (focused) 2.dp else 1.dp, if (wrong) colors.alert else if (focused) colors.text else colors.line, shape)
                        .heightIn(min = Sizes.control).padding(horizontal = 12.dp),
                    contentAlignment = if (code) Alignment.Center else Alignment.CenterStart,
                ) {
                    if (value.isEmpty() && example.isNotEmpty()) Label(example, color = colors.muted, weight = FontWeight.Normal, name = true)
                    inner()
                }
            },
        )
    }
}

/** Lets the password manager of the phone fill the field in. */
@OptIn(ExperimentalComposeUiApi::class)
@Composable
private fun Modifier.fillable(onFill: (String) -> Unit): Modifier {
    val fill by rememberUpdatedState(onFill)
    val node = remember { AutofillNode(listOf(AutofillType.Password)) { fill(it) } }
    val fields = LocalAutofillTree.current
    val manager = LocalAutofill.current
    DisposableEffect(node) {
        fields += node
        onDispose { fields.children.remove(node.id) }
    }
    return onGloballyPositioned { node.boundingBox = it.boundsInWindow() }.onFocusChanged {
        // Before the first layout, the manager would not know where the field is
        if (node.boundingBox != null) manager?.run { if (it.isFocused) requestAutofillForNode(node) else cancelAutofillForNode(node) }
    }
}

/** How much moves now, with a line where it begins to count. The full bar is three times that. */
@Composable
fun Meter(score: Double, threshold: Double) {
    val colors = LocalPalette.current
    val full = max(threshold * 3, .01)
    val fill = if (score >= threshold) colors.motion else colors.accent
    Canvas(Modifier.fillMaxWidth().height(14.dp).semantics { contentDescription = "Motion" }) {
        val round = CornerRadius(size.height / 2)
        drawRoundRect(colors.line, cornerRadius = round)
        val edge = 1.dp.toPx()
        val inside = Size(size.width - 2 * edge, size.height - 2 * edge)
        drawRoundRect(colors.field, Offset(edge, edge), inside, round)
        val width = inside.width * min(score / full, 1.0).toFloat()
        if (width > 0) drawRoundRect(fill, Offset(edge, edge), Size(width, inside.height), round)
        drawRect(colors.muted, Offset(size.width * (threshold / full).toFloat() - edge, 0f), Size(2 * edge, size.height))
    }
}

/** A short message over the screen, which goes away by itself. */
@Composable
fun Toast(text: String, isAlert: Boolean, onClose: () -> Unit, modifier: Modifier = Modifier) {
    val colors = LocalPalette.current
    Text(
        text,
        modifier.enters().padding(horizontal = 16.dp).widthIn(max = 460.dp).clip(RoundedCornerShape(Sizes.corner))
            .background(if (isAlert) colors.danger else colors.text).clickable(onClickLabel = "Close", onClick = onClose)
            .semantics { liveRegion = if (isAlert) LiveRegionMode.Assertive else LiveRegionMode.Polite }
            .padding(horizontal = 16.dp, vertical = 12.dp),
        color = if (isAlert) Color.White else colors.bg, fontSize = Sizes.body, fontWeight = FontWeight.SemiBold, letterSpacing = 0.sp,
    )
}

/** A window, which floats at the bottom like the menu when the screen is narrow. A press beside it closes it, like the back button. */
@Composable
fun Sheet(title: String, wide: Boolean, onClose: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    val colors = LocalPalette.current
    Dialog(onClose, DialogProperties(dismissOnClickOutside = false, usePlatformDefaultWidth = false)) {
        Box(
            // Only for a finger. Screen readers and keyboards have the button and the way back
            Modifier.fillMaxSize().pointerInput(onClose) { detectTapGestures { onClose() } },
            contentAlignment = if (wide) Alignment.Center else Alignment.BottomCenter,
        ) {
            val shape = RoundedCornerShape(if (wide) Sizes.corner else 20.dp)
            Column(
                Modifier.enters(40.dp).padding(horizontal = Sizes.gap, vertical = if (wide) 24.dp else Sizes.gap).widthIn(max = 460.dp).fillMaxWidth().clip(shape).background(colors.surface).border(1.dp, colors.line, shape)
                    // A press inside is not one beside it
                    .pointerInput(Unit) { detectTapGestures {} },
            ) {
                Row(
                    Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(start = Sizes.inset, end = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Label(title, Modifier.weight(1f).semantics { heading() }, size = Sizes.title)
                    Box(
                        Modifier.size(Sizes.control).clip(CircleShape).clickable(role = Role.Button, onClick = onClose)
                            .semantics { contentDescription = "Close" },
                        contentAlignment = Alignment.Center,
                    ) { Icon(Sign.CLOSE, colors.text) }
                }
                Line(colors.line)
                Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) { content() }
            }
        }
    }
}

/** Space for a button at the end of a box or a window. */
@Composable
fun ColumnScope.Foot(top: Dp = 12.dp, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth().padding(start = Sizes.inset, end = Sizes.inset, top = top, bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) { content() }
}

/** The menu: a floating bar on a narrow screen, a rail beside the page on a wide one. */
@Composable
fun Menu(wide: Boolean, places: List<Place>, modifier: Modifier = Modifier) {
    val colors = LocalPalette.current
    if (wide) {
        Row(modifier) {
            Column(
                Modifier.weight(1f).padding(top = 12.dp).selectableGroup(),
                horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                places.forEach { place ->
                    Column(
                        Modifier.fillMaxWidth().selectable(place.chosen, role = Role.Tab, onClick = place.onClick).heightIn(min = 60.dp),
                        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
                    ) {
                        Box(
                            Modifier.clip(CircleShape).background(softly(if (place.chosen) colors.accent else colors.accent.copy(alpha = 0f))).padding(horizontal = 16.dp, vertical = 5.dp),
                        ) { PlaceSign(place) }
                        Label(place.name, size = Sizes.small, color = if (place.chosen) colors.text else colors.muted)
                    }
                }
            }
            Box(Modifier.width(1.dp).fillMaxHeight().background(colors.line))
        }
        return
    }
    Row(
        modifier.widthIn(max = 380.dp).fillMaxWidth().heightIn(min = Sizes.menu).clip(CircleShape).background(colors.surface)
            .border(1.dp, colors.line, CircleShape).padding(6.dp).selectableGroup(),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp),
    ) { places.forEach { MenuPlace(it) } }
}

data class Place(val name: String, val sign: Sign, val chosen: Boolean, val waits: Boolean = false, val onClick: () -> Unit)

@Composable
private fun RowScope.MenuPlace(place: Place) {
    val colors = LocalPalette.current
    Row(
        (if (place.chosen) Modifier else Modifier.weight(1f)).clip(CircleShape).background(softly(if (place.chosen) colors.accent else colors.accent.copy(alpha = 0f)))
            .selectable(place.chosen, role = Role.Tab, onClick = place.onClick).semantics { contentDescription = place.name }
            .heightIn(min = 46.dp).padding(horizontal = if (place.chosen) 20.dp else 0.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
    ) {
        PlaceSign(place)
        if (place.chosen) Label(place.name, color = colors.onAccent)
    }
}

@Composable
private fun PlaceSign(place: Place) {
    val colors = LocalPalette.current
    Box {
        Icon(place.sign, if (place.chosen) colors.onAccent else colors.muted, 23.dp)
        // Something waits there
        if (place.waits && !place.chosen) Box(Modifier.align(Alignment.TopEnd).size(8.dp).clip(CircleShape).background(colors.motion))
    }
}
