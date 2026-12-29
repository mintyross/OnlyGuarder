package dev.onlyguarder.pushtest

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.PowerManager
import java.net.URL
import javax.net.ssl.HttpsURLConnection
import kotlin.concurrent.thread

/**
 * Tries whether the app can reach the internet right after an alert, as it must to confirm one. The address is a
 * public page of Cloudflare, whose network also carries the introducer, so no address of a home is needed.
 */
object WebTry {

    private const val ADDRESS = "https://www.cloudflare.com/cdn-cgi/trace"
    // Android gives the receiver about ten seconds
    private const val WAIT_MS = 4_000

    fun run(context: Context, id: Int, done: () -> Unit) {
        val power = context.getSystemService(Context.POWER_SERVICE) as PowerManager
        val asleep = power.isDeviceIdleMode
        thread {
            val started = System.nanoTime()
            val result = try {
                val connection = URL(ADDRESS).openConnection() as HttpsURLConnection
                connection.connectTimeout = WAIT_MS
                connection.readTimeout = WAIT_MS
                connection.useCaches = false
                // A connection kept from the last alert would hide a refusal
                connection.setRequestProperty("Connection", "close")
                try { "answer ${connection.responseCode}" } finally { connection.disconnect() }
            } catch (error: Exception) {
                "failed ${error.javaClass.simpleName}"
            }
            val ms = (System.nanoTime() - started) / 1_000_000
            Store(context).addLog(
                "Web #$id $result after $ms ms, deep sleep ${asleep && power.isDeviceIdleMode}, over ${network(context)}"
            )
            done()
        }
    }

    private fun network(context: Context): String {
        val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val now = manager.getNetworkCapabilities(manager.activeNetwork) ?: return "no network"
        return when {
            now.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "Wi-Fi"
            now.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "mobile data"
            else -> "another network"
        }
    }
}
