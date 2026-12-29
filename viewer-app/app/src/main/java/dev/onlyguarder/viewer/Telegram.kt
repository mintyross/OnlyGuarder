package dev.onlyguarder.viewer

/**
 * The chats that the viewer needs for the setup of Telegram: BotFather, and the person's own bot with the code of the
 * server. The viewer names only the two parts, so no page can make the app open another address.
 */
object Telegram {
    private val BOT = Regex("[A-Za-z][A-Za-z0-9_]{3,31}")
    private val CODE = Regex("[A-Z0-9]{8}")

    fun address(bot: String, code: String): String? = when {
        bot == "BotFather" && code.isEmpty() -> "https://t.me/BotFather"
        // Telegram lets only bots have such a name
        BOT.matches(bot) && bot.endsWith("bot", ignoreCase = true) && CODE.matches(code) -> "https://t.me/$bot?start=$code"
        else -> null
    }
}
