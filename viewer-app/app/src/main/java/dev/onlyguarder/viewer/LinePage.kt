package dev.onlyguarder.viewer

import android.annotation.SuppressLint
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import org.json.JSONObject

/**
 * The direct connections in an invisible web view, because Android has WebRTC only there. assets/line.js is the other
 * side. The web view is never added to a window, and Android does not slow it down as it does with a hidden page.
 */
class LinePage(context: Context, private val events: Links.Events) : Links {
    private val main = Handler(Looper.getMainLooper())

    // All of these belong to the main thread
    private var page: WebView? = null
    private var isLoaded = false
    private var isClosed = false
    private val early = ArrayList<String>()

    init {
        val app = context.applicationContext
        main.post { if (!isClosed) load(app) }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun load(app: Context) {
        val program = app.assets.open("line.js").bufferedReader().use { it.readText() }
        page = WebView(app).apply {
            settings.javaScriptEnabled = true
            settings.blockNetworkLoads = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            addJavascriptInterface(Bridge(), "Line")
            webViewClient = object : WebViewClient() {
                override fun onPageFinished(view: WebView, url: String) {
                    if (isLoaded) return
                    isLoaded = true
                    view.evaluateJavascript(program, null)
                    for (script in early) view.evaluateJavascript(script, null)
                    early.clear()
                }

                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true

                override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                    destroy()
                    events.ended(0, true)
                    return true
                }
            }
            // An empty page needs no request, and everything it does is in the program
            loadUrl("about:blank")
        }
    }

    private fun run(script: String) {
        main.post {
            when {
                isClosed -> Unit
                isLoaded -> page?.evaluateJavascript(script, null)
                else -> early.add(script)
            }
        }
    }

    override fun offer(number: Int) = run("offer($number)")
    override fun accept(number: Int, answer: String) = run("accept($number, ${JSONObject.quote(answer)})")
    override fun put(message: ByteArray) = run("put(${JSONObject.quote(String(message, Charsets.ISO_8859_1))})")
    override fun close() { main.post { destroy() } }

    private fun destroy() {
        isClosed = true
        early.clear()
        page?.destroy()
        page = null
    }

    /** Called on another thread. */
    private inner class Bridge {
        @JavascriptInterface
        fun offered(number: Int, sdp: String) = events.offered(number, sdp)

        @JavascriptInterface
        fun opened(number: Int) = events.opened(number)

        @JavascriptInterface
        fun ended(number: Int, wasOpen: Boolean) = events.ended(number, wasOpen)

        @JavascriptInterface
        fun take(message: String) = events.took(message.toByteArray(Charsets.ISO_8859_1))
    }
}
