package dev.onlyguarder.viewer

import android.content.Context
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView

/**
 * What the app has to say while a page is open. It stands below the page and not over it, because the page may need an
 * answer in the same moment, such as Add this device.
 */
class MessageLine(context: Context, private var parts: Parts, private val onChange: () -> Unit) : ScrollView(context) {
    private class Message(val words: String, val action: String?, val run: () -> Unit, val hasBar: Boolean, val percent: Int?)

    private var message: Message? = null
    private var text: TextView? = null
    private var bar: ProgressBar? = null
    private val hide = Runnable {
        visibility = View.GONE
        onChange()
    }

    init { visibility = View.GONE }

    fun say(words: String, stays: Boolean = false, action: String? = null, run: () -> Unit = {}) {
        show(Message(words, action, run, hasBar = false, percent = null))
        if (!stays) hideAfter(8_000)
    }

    /** Shows a step that takes time, with a bar. Without [percent], the bar only moves. It stays until the next message. */
    fun showProgress(words: String, percent: Int? = null) {
        val next = Message(words, null, {}, hasBar = true, percent)
        if (bar == null || visibility != View.VISIBLE) return show(next)
        message = next
        text?.text = words
        // Not every percent is read aloud
        text?.accessibilityLiveRegion = if (percent == null) View.ACCESSIBILITY_LIVE_REGION_POLITE else View.ACCESSIBILITY_LIVE_REGION_NONE
        fill(next)
    }

    fun hideAfter(ms: Long) {
        removeCallbacks(hide)
        postDelayed(hide, ms)
    }

    fun repaint(parts: Parts) {
        this.parts = parts
        message?.let(::draw)
    }

    private fun show(next: Message) {
        removeCallbacks(hide)
        message = next
        draw(next)
        visibility = View.VISIBLE
        onChange()
    }

    private fun fill(message: Message) = bar?.run {
        isIndeterminate = message.percent == null
        progress = message.percent ?: 0
    }

    private fun draw(message: Message) {
        val look = parts.look
        val words = parts.words(message.words).apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
        text = words
        bar = null
        val isBelow = parts.isStacked || message.hasBar
        val row = LinearLayout(look).apply {
            orientation = if (isBelow) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
            if (!isBelow) gravity = Gravity.CENTER_VERTICAL
            minimumHeight = parts.dp(56)
            setPadding(parts.dp(16), parts.dp(8), parts.dp(if (message.action == null) 16 else 8), parts.dp(8))
            addView(words, if (isBelow) LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT) else LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            if (message.hasBar) {
                bar = ProgressBar(look, null, android.R.attr.progressBarStyleHorizontal).apply {
                    progressTintList = look.getColorStateList(R.color.accent)
                    indeterminateTintList = look.getColorStateList(R.color.accent)
                }
                addView(bar, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            }
            message.action?.let {
                val button = parts.button(it, isMain = false) { message.run() }
                addView(button, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { if (isBelow) topMargin = parts.dp(8) else leftMargin = parts.dp(12) })
            }
        }
        fill(message)
        removeAllViews()
        setBackgroundColor(look.getColor(R.color.surface))
        addView(LinearLayout(look).apply {
            orientation = LinearLayout.VERTICAL
            addView(View(look).apply { setBackgroundColor(look.getColor(R.color.line)) }, LinearLayout.LayoutParams(MATCH_PARENT, parts.dp(1)))
            addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        })
    }

    /** With very large letters on a small screen, the words are scrolled and the page keeps its half. */
    override fun onMeasure(width: Int, height: Int) {
        val half = resources.displayMetrics.heightPixels / 2
        super.onMeasure(width, MeasureSpec.makeMeasureSpec(half, MeasureSpec.AT_MOST))
    }
}
