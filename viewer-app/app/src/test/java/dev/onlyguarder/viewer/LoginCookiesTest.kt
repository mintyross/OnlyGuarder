package dev.onlyguarder.viewer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LoginCookiesTest {
    private var saved = ""
    private var time = 1_000_000L

    private fun cookies() = LoginCookies(saved, { saved = it }, { time })

    @Test
    fun keepsCookiesAcrossARestart() {
        cookies().read(listOf("session=abc-_1; HttpOnly; Max-Age=60; Path=/; SameSite=strict", "device=xyz; Max-Age=600; Path=/"))
        assertEquals("device=xyz; session=abc-_1", cookies().header())
    }

    @Test
    fun forgetsThemInTime() {
        val cookies = cookies()
        cookies.read(listOf("session=abc; Max-Age=60", "device=xyz; Max-Age=600"))
        time += 61_000
        assertEquals("device=xyz", cookies.header())
        time += 600_000
        assertNull(cookies.header())
    }

    @Test
    fun followsALogout() {
        val cookies = cookies()
        cookies.read(listOf("session=abc; Max-Age=60"))
        cookies.read(listOf("session=\"\"; expires=Thu, 01 Jan 1970 00:00:00 GMT; Max-Age=0; Path=/"))
        assertNull(cookies.header())
        assertEquals("", saved)
    }

    @Test
    fun anAnswerWithoutCookiesChangesNothing() {
        val cookies = cookies()
        cookies.read(listOf("session=abc; Max-Age=60"))
        cookies.read(emptyList())
        assertEquals("session=abc", cookies.header())
    }

    @Test
    fun aDamagedFileIsNoLogin() {
        saved = "nonsense\nsession\tabc\tsoon\n\t\t"
        assertNull(cookies().header())
    }

    @Test
    fun clearRemovesEverything() {
        cookies().read(listOf("session=abc; Max-Age=60"))
        cookies().clear()
        assertNull(cookies().header())
    }
}
