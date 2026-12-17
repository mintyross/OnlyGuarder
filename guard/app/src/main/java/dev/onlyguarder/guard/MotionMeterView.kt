package dev.onlyguarder.guard

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.view.View
import kotlin.math.max
import kotlin.math.min

/**
 * Shows the share of changed blocks in the latest frame, with a line at the sensitivity threshold.
 * The bar turns amber when it passes the line, so the owner can see whether a movement would count.
 */
class MotionMeterView(context: Context) : View(context) {
    private var score = 0.0
    private var threshold = MotionSensitivity.DEFAULT.changedFraction
    private val radius = resources.displayMetrics.density * 6

    private val trackPaint = Paint().apply { color = Color.parseColor("#1E242C") }
    private val calmPaint = Paint().apply { color = Color.parseColor("#4FC3F7") }
    private val alertPaint = Paint().apply { color = Color.parseColor("#FFB74D") }
    private val linePaint = Paint().apply {
        color = Color.parseColor("#FFFFFF")
        strokeWidth = resources.displayMetrics.density * 2
    }

    fun update(score: Double, threshold: Double) {
        this.score = score
        this.threshold = threshold
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        canvas.drawRoundRect(0f, 0f, w, h, radius, radius, trackPaint)

        // The full bar is three times the threshold, so a movement that counts is clearly past the line
        val full = max(threshold * 3, MIN_FULL_SCALE)
        val fraction = min(score / full, 1.0).toFloat()
        val paint = if (score >= threshold) alertPaint else calmPaint
        canvas.drawRoundRect(0f, 0f, w * fraction, h, radius, radius, paint)

        val x = w * (threshold / full).toFloat()
        canvas.drawLine(x, 0f, x, h, linePaint)
    }

    companion object {
        private const val MIN_FULL_SCALE = 0.01
    }
}
