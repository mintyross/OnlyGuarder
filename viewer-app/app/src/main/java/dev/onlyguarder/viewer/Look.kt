package dev.onlyguarder.viewer

import android.app.Activity
import android.content.Context
import android.content.res.Configuration
import android.os.Build
import android.view.ContextThemeWrapper
import android.view.View
import android.view.Window
import android.view.WindowInsetsController
import android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
import android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS

/** Chosen in the settings of the viewer page, which tells the app. It is kept here for the time before the page is there. */
enum class Theme {
    SYSTEM, LIGHT, DARK;

    fun isDark(systemIsDark: Boolean): Boolean = if (this == SYSTEM) systemIsDark else this == DARK

    companion object {
        private fun values(context: Context) = context.getSharedPreferences("look", Context.MODE_PRIVATE)

        fun load(context: Context): Theme = ofName(values(context).getString("theme", null))

        fun save(context: Context, theme: Theme) = values(context).edit().putString("theme", theme.name).apply()

        fun ofName(name: String?): Theme = entries.firstOrNull { it.name.equals(name, ignoreCase = true) } ?: SYSTEM
    }
}

/** The look of docs/DESIGN.md. Its colours are in the resources, once for each theme. */
object Look {
    /** Everything made with this context has the chosen theme, even when the phone has the other one. */
    fun of(activity: Activity, theme: Theme = Theme.load(activity)): Context {
        val night = if (theme.isDark(isDark(activity))) Configuration.UI_MODE_NIGHT_YES else Configuration.UI_MODE_NIGHT_NO
        val type = activity.resources.configuration.uiMode and Configuration.UI_MODE_TYPE_MASK
        return ContextThemeWrapper(activity, R.style.Viewer).apply { applyOverrideConfiguration(Configuration().apply { uiMode = type or night }) }
    }

    fun isDark(context: Context): Boolean =
        context.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES

    /** Gives the bars of Android the colours of what they touch. */
    @Suppress("DEPRECATION")
    fun paintBars(window: Window, look: Context, top: Int, bottom: Int) {
        window.statusBarColor = look.getColor(top)
        window.navigationBarColor = look.getColor(bottom)
        if (Build.VERSION.SDK_INT >= 30) {
            val dark = APPEARANCE_LIGHT_STATUS_BARS or APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(if (isDark(look)) 0 else dark, dark)
        } else {
            val dark = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
            val others = window.decorView.systemUiVisibility and dark.inv()
            window.decorView.systemUiVisibility = if (isDark(look)) others else others or dark
        }
    }

    @Suppress("DEPRECATION")
    fun showBars(window: Window, show: Boolean) {
        if (Build.VERSION.SDK_INT >= 30) {
            val bars = window.insetsController ?: return
            val all = android.view.WindowInsets.Type.systemBars()
            bars.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            if (show) bars.show(all) else bars.hide(all)
        } else {
            val hidden = View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
            val others = window.decorView.systemUiVisibility and hidden.inv()
            window.decorView.systemUiVisibility = if (show) others else others or hidden
        }
    }
}
