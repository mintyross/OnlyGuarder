package dev.onlyguarder.viewer

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.graphics.drawable.StateListDrawable
import android.os.Build
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView

/** The parts of the app's own pages, in the form of the viewer. [look] comes from [Look.of]. */
class Parts(val look: Context) {
    /** With very large letters, two things of a row stand below each other. */
    val isStacked: Boolean = look.resources.configuration.fontScale > 1.3f

    fun dp(value: Int): Int = (value * look.resources.displayMetrics.density).toInt()

    fun words(text: String, size: Float = BODY, color: Int = R.color.text, isStrong: Boolean = false) = TextView(look).apply {
        this.text = text
        textSize = size
        setTextColor(look.getColor(color))
        if (isStrong) typeface = STRONG
    }

    fun shape(fill: Int, line: Int? = null, corner: Int = CONTROL_CORNER, lineWidth: Int = 1) = GradientDrawable().apply {
        setColor(look.getColor(fill))
        if (line != null) setStroke(dp(lineWidth), look.getColor(line))
        cornerRadius = dp(corner).toFloat()
    }

    /** Shows a touch, and with a keyboard also where it is. */
    private fun touched(under: Drawable?, shape: Drawable, color: Int): Drawable =
        RippleDrawable(ColorStateList.valueOf(look.getColor(color) and 0xFFFFFF or 0x30000000), under, shape)

    /** Without a color, the sign has colours of its own. */
    fun sign(id: Int, size: Int, color: Int?) = ImageView(look).apply {
        setImageDrawable(look.getDrawable(id))
        imageTintList = color?.let(look::getColorStateList)
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        layoutParams = LinearLayout.LayoutParams(dp(size), dp(size))
    }

    fun signButton(id: Int, name: String, action: () -> Unit) = ImageView(look).apply {
        setImageDrawable(look.getDrawable(id))
        imageTintList = look.getColorStateList(R.color.text)
        scaleType = ImageView.ScaleType.CENTER
        contentDescription = name
        background = touched(null, shape(R.color.text), R.color.text)
        layoutParams = LinearLayout.LayoutParams(dp(CONTROL), dp(CONTROL))
        isFocusable = true
        actsAsButton()
        setOnClickListener { action() }
    }

    fun button(label: String, isMain: Boolean = true, action: () -> Unit) = Button(look, null, 0).apply {
        text = label
        textSize = BODY
        typeface = STRONG
        gravity = Gravity.CENTER
        val ink = if (isMain) R.color.on_accent else R.color.text
        setTextColor(look.getColor(ink))
        background = touched(if (isMain) shape(R.color.accent) else shape(R.color.secondary, R.color.line), shape(R.color.text), ink)
        minHeight = dp(CONTROL)
        setPadding(dp(16), dp(8), dp(16), dp(8))
        isFocusable = true
        setOnClickListener { action() }
    }

    /** One box of a page, with a title and at most one state beside it. */
    fun box(title: String, state: String? = null, stateColor: Int = R.color.muted) = Box(title, state, stateColor)

    inner class Box(title: String, state: String?, stateColor: Int) : LinearLayout(look) {
        init {
            orientation = VERTICAL
            background = shape(R.color.surface, R.color.line, CORNER)
            clipToOutline = true
            // The line around the box stays visible beside its rows
            setPadding(dp(1), dp(1), dp(1), dp(1))
            val head = LinearLayout(look).apply {
                orientation = if (isStacked) VERTICAL else HORIZONTAL
                if (!isStacked) gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(56)
                setPadding(dp(16), dp(8), dp(16), dp(8))
                addView(words(title, TITLE, isStrong = true).apply { if (Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true }, side(1f))
                if (state != null) addView(words(state, BODY, stateColor, isStrong = true))
            }
            addView(head)
            addLine(R.color.line)
        }

        private fun addLine(color: Int) = addView(View(look).apply { setBackgroundColor(look.getColor(color)) }, LayoutParams(MATCH_PARENT, dp(1)))

        fun text(text: String, color: Int = R.color.muted): TextView = words(text, BODY, color).also {
            it.setPadding(dp(16), dp(14), dp(16), dp(14))
            addView(it)
        }

        /** What went wrong. It takes no place until there is something to say. */
        fun fault(): TextView = text("", R.color.alert).apply {
            setPadding(dp(16), 0, dp(16), dp(14))
            visibility = View.GONE
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_ASSERTIVE
        }

        fun field(label: String, example: String, value: String): EditText {
            val name = words(label, SMALL, R.color.muted)
            val field = EditText(look).apply {
                id = View.generateViewId()
                hint = example
                setText(value)
                textSize = 16f
                setTextColor(look.getColor(R.color.text))
                setHintTextColor(look.getColor(R.color.muted))
                isSingleLine = true
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
                background = StateListDrawable().apply {
                    addState(intArrayOf(android.R.attr.state_focused), shape(R.color.field, R.color.text, lineWidth = 2))
                    addState(intArrayOf(), shape(R.color.field, R.color.line))
                }
                minHeight = dp(CONTROL)
                setPadding(dp(12), dp(8), dp(12), dp(8))
            }
            name.labelFor = field.id
            addView(LinearLayout(look).apply {
                orientation = VERTICAL
                setPadding(dp(16), dp(14), dp(16), dp(14))
                addView(name)
                addView(field, LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(6) })
            })
            return field
        }

        fun foot(label: String, isMain: Boolean = true, action: () -> Unit): Button = button(label, isMain, action).also {
            addView(it, LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { setMargins(dp(16), dp(2), dp(16), dp(16)) })
        }

        /** A row that opens or does something. */
        fun row(name: String, color: Int = R.color.text, action: () -> Unit) {
            addLine(R.color.soft)
            addView(LinearLayout(look).apply {
                gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(52)
                setPadding(dp(16), dp(8), dp(12), dp(8))
                background = touched(null, shape(R.color.text, corner = 0), R.color.text)
                addView(words(name, BODY, color, isStrong = true), LayoutParams(0, WRAP_CONTENT, 1f))
                addView(sign(R.drawable.ic_right, 20, R.color.muted))
                isFocusable = true
                actsAsButton()
                setOnClickListener { action() }
            })
        }

        /** A row that only tells something. */
        fun fact(name: String, value: String, hasLine: Boolean = false): TextView {
            if (hasLine) addLine(R.color.soft)
            val told = words(value, BODY, R.color.muted)
            // A long value goes on below its name, so it always gets a line of its own
            addView(LinearLayout(look).apply {
                orientation = VERTICAL
                setPadding(dp(16), dp(10), dp(16), dp(10))
                addView(words(name, BODY, isStrong = true))
                addView(told)
            })
            return told
        }

        private fun side(weight: Float) = if (isStacked) LayoutParams(MATCH_PARENT, WRAP_CONTENT) else LayoutParams(0, WRAP_CONTENT, weight)
    }

    private fun View.actsAsButton() {
        accessibilityDelegate = object : View.AccessibilityDelegate() {
            override fun onInitializeAccessibilityNodeInfo(host: View, info: AccessibilityNodeInfo) {
                super.onInitializeAccessibilityNodeInfo(host, info)
                info.className = Button::class.java.name
            }
        }
    }

    /** A column that is never wider than [widest], however wide the screen is. */
    inner class Column(private val widest: Int, private val edge: Int = 16) : LinearLayout(look) {
        init { orientation = VERTICAL }

        override fun onMeasure(width: Int, height: Int) {
            val side = maxOf(dp(edge), (MeasureSpec.getSize(width) - dp(widest)) / 2)
            if (side != paddingLeft) setPadding(side, dp(edge), side, dp(edge))
            super.onMeasure(width, height)
        }
    }

    companion object {
        const val CONTROL = 48
        const val CORNER = 12
        const val CONTROL_CORNER = 9
        const val HEADLINE = 22f
        const val TITLE = 17f
        const val BODY = 15f
        const val SMALL = 13f
        val STRONG: Typeface = if (Build.VERSION.SDK_INT >= 28) Typeface.create(Typeface.DEFAULT, 600, false) else Typeface.DEFAULT_BOLD
    }
}
