package dev.onlyguarder.viewer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The app has one look with the viewer and the Guard, so their colours and signs are the same. */
class LookTest {
    private val page = File("../../viewer/index.html").readText()

    private fun compare(theme: String, folder: String) {
        val wanted = Regex("--([a-z-]+): (#[0-9a-f]{6});").findAll(page.substringAfter("\n  $theme {").substringBefore("}"))
            .associate { it.groupValues[1].replace('-', '_') to it.groupValues[2] }
        val own = Regex("<color name=\"([a-z_]+)\">(#[0-9A-F]{6})<").findAll(res("$folder/colors"))
            .associate { it.groupValues[1] to it.groupValues[2].lowercase() } - "icon"
        assertEquals(15, own.size)
        assertEquals(own.mapValues { wanted[it.key] }, own)
    }

    private fun res(name: String) = File("src/main/res/$name.xml").readText()

    private fun signOfPage(name: String) = Regex("\\n  $name: \"([^\"]+)\"").find(page)!!.groupValues[1]

    private fun signOf(name: String) = Regex("pathData=\"([^\"]+)\"").find(res(name))!!.groupValues[1]

    @Test fun darkColorsAreThoseOfTheViewer() = compare(":root", "values-night")

    @Test fun lightColorsAreThoseOfTheViewer() = compare(":root.light", "values")

    @Test
    fun signsAreThoseOfTheViewer() {
        for (name in listOf("shield", "left", "right")) assertEquals(name, signOfPage(name), signOf("drawable/ic_$name"))
    }

    @Test
    fun theIconHasTheShieldOfTheGuard() {
        val shield = signOfPage("shield").substringBefore('z') + "z"
        assertTrue(signOf("drawable/ic_launcher_sign").startsWith(shield))
        assertEquals(signOf("drawable/ic_launcher_sign"), signOf("drawable/ic_alert"))
        val guard = File("../../guard/app/src/main/res/values/colors.xml").readText()
        assertTrue("<color name=\"icon\">#1D5FD8</color>" in guard && "<color name=\"icon\">#1D5FD8</color>" in res("values/colors"))
    }

    @Test
    fun onlySystemFollowsThePhone() {
        assertEquals(listOf(true, false), listOf(true, false).map { Theme.SYSTEM.isDark(it) })
        assertEquals(listOf(false, false), listOf(true, false).map { Theme.LIGHT.isDark(it) })
        assertEquals(listOf(true, true), listOf(true, false).map { Theme.DARK.isDark(it) })
        assertEquals(listOf(Theme.LIGHT, Theme.DARK, Theme.SYSTEM, Theme.SYSTEM, Theme.SYSTEM), listOf("light", "dark", "system", "blue", null).map(Theme::ofName))
    }
}
