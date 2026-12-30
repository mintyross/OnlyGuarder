package dev.onlyguarder.trial

import android.annotation.SuppressLint
import android.app.Activity
import android.os.Bundle
import android.os.SystemClock
import android.util.Log
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/** Shows a page whose requests go through an invisible web view to the home server. The report goes to run.py. */
class TrialActivity : Activity() {
    private val workers = Executors.newCachedThreadPool()
    private lateinit var page: WebView
    private lateinit var line: WebView
    private lateinit var config: JSONObject
    @Volatile private lateinit var home: Home
    private val tunnel = Tunnel { piece -> run("put(${JSONObject.quote(String(piece, Charsets.ISO_8859_1))})") }
    private var began = 0L
    private var connected = JSONObject()

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WebView.setWebContentsDebuggingEnabled(true)
        page = WebView(this)
        page.settings.javaScriptEnabled = true
        page.settings.mediaPlaybackRequiresUserGesture = false
        page.webViewClient = Requests()
        page.addJavascriptInterface(Page(), "Trial")
        setContentView(page)

        // Never added to the window, so it cannot be seen
        line = WebView(this)
        line.settings.javaScriptEnabled = true
        line.settings.blockNetworkLoads = true
        line.addJavascriptInterface(Line(), "Line")
        line.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView, url: String) {
                began = SystemClock.elapsedRealtime()
                run("offer(${config.getInt("connections")}, ${config.getBoolean("stun")})")
            }
        }
        workers.execute {
            guarded {
                config = JSONObject(cable("config"))
                home = Home(tunnel::open, config.getString("key"))
                val html = assets.open("line.html").bufferedReader().readText()
                runOnUiThread { line.loadDataWithBaseURL("https://line.onlyguarder.invalid/", html, "text/html", "utf-8", null) }
            }
        }
    }

    override fun onDestroy() {
        line.destroy()
        page.destroy()
        super.onDestroy()
    }

    private fun run(script: String) = runOnUiThread { line.evaluateJavascript(script, null) }

    private fun guarded(action: () -> Unit) = try {
        action()
    } catch (problem: Exception) {
        Log.w(TAG, "failed", problem)
        try { cable("result", JSONObject().put("error", problem.toString()).toString()) } catch (_: Exception) {}
        Unit
    }

    /** Through the USB cable to run.py, only for the start and the report */
    private fun cable(name: String, body: String? = null): String {
        val connection = URL("http://127.0.0.1:$CABLE_PORT/$name").openConnection() as HttpURLConnection
        connection.readTimeout = 30_000
        if (body != null) {
            connection.doOutput = true
            connection.outputStream.use { it.write(body.toByteArray()) }
        }
        return connection.inputStream.bufferedReader().use { it.readText() }
    }

    private inner class Line {
        @JavascriptInterface
        fun offers(text: String) = workers.execute {
            guarded {
                connected.put("addresses_ms", SystemClock.elapsedRealtime() - began)
                val answers = JSONArray(cable("offers", text))
                // From here on it is the direct connection alone, without the way of the offer
                began = SystemClock.elapsedRealtime()
                run("answer($answers)")
            }
        }

        @JavascriptInterface
        fun opened(wasHidden: Boolean) {
            connected.put("connect_ms", SystemClock.elapsedRealtime() - began).put("line_is_hidden", wasHidden)
            run("path()")
        }

        @JavascriptInterface
        fun path(text: String, handOver: Int) {
            connected.put("path", JSONArray(text)).put("hand_over_megabits", handOver)
            runOnUiThread { page.loadUrl("$SITE/") }
        }

        @JavascriptInterface
        fun take(message: String) = tunnel.take(message.toByteArray(Charsets.ISO_8859_1))

        @JavascriptInterface
        fun state(number: Int, state: String) {
            Log.i(TAG, "connection $number: $state")
            if (state == "failed") workers.execute { guarded { error("no direct connection") } }
        }
    }

    private inner class Page {
        @JavascriptInterface
        fun report(text: String) = workers.execute { guarded { cable("result", JSONObject(text).put("connection", connected).toString()) } }

        @JavascriptInterface
        fun stage(text: String) = workers.execute { guarded { cable("stage", text) } }

        @JavascriptInterface
        fun settings(): String = config.toString()
    }

    private inner class Requests : WebViewClient() {
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
            val path = request.url.encodedPath.orEmpty() + (request.url.encodedQuery?.let { "?$it" } ?: "")
            if (path == "/") return WebResourceResponse("text/html", "utf-8", assets.open("page.html"))
            return try {
                val range = request.requestHeaders.entries.firstOrNull { it.key.equals("Range", true) }?.value
                val answer = home.get(path, range)
                val headers = listOf("Content-Length", "Content-Range", "Accept-Ranges").mapNotNull { name -> answer.headers[name.lowercase()]?.let { name to it } }.toMap()
                WebResourceResponse(answer.headers["content-type"], null, answer.status, "OK", headers, PartOfFile.of(answer.body, answer.headers["content-range"]))
            } catch (problem: Exception) {
                Log.w(TAG, "$path failed", problem)
                WebResourceResponse("text/plain", "utf-8", 502, problem.javaClass.simpleName, emptyMap(), problem.toString().byteInputStream())
            }
        }
    }

    private companion object {
        const val TAG = "PhoneTrial"
        const val SITE = "https://viewer.onlyguarder.invalid"
        const val CABLE_PORT = 8941
    }
}
