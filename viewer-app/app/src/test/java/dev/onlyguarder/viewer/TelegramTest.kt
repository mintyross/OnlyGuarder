package dev.onlyguarder.viewer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class TelegramTest {
    @Test
    fun opensOnlyBotFatherAndABotWithACode() {
        assertEquals("https://t.me/BotFather", Telegram.address("BotFather", ""))
        assertEquals("https://t.me/home_abc23_bot?start=ABCD2345", Telegram.address("home_abc23_bot", "ABCD2345"))
        val refused = listOf(
            "" to "", "home_bot" to "", "BotFather" to "ABCD2345", "somebody" to "ABCD2345", "home_bot" to "abc", "home_bot" to "ABCD2345&x=1",
            "../x_bot" to "ABCD2345", "x@evil.example/_bot" to "ABCD2345", "home_bot\n" to "ABCD2345", "home_bot" to "ABCD2345\n",
        )
        for ((bot, code) in refused) assertNull("$bot $code", Telegram.address(bot, code))
    }

    @Test
    fun acceptsTheCodesOfTheServer() {
        val server = File("../../server/app/telegram.py").readText()
        val letters = Regex("CODE_LETTERS = \"([A-Z0-9]+)\"").find(server)!!.groupValues[1]
        assertTrue(server.contains("CODE_LENGTH = 8"))
        for (start in letters.indices) {
            val code = (0 until 8).map { letters[(start + it) % letters.length] }.joinToString("")
            assertEquals("https://t.me/home_bot?start=$code", Telegram.address("home_bot", code))
        }
    }
}
