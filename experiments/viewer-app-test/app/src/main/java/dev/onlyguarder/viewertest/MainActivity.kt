package dev.onlyguarder.viewertest

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ContentValues
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import android.util.Log
import android.view.View
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.URLUtil
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

/** Shows the unchanged viewer page inside the app. The app answers every request of the page itself. */
class MainActivity : Activity() {
    private val server = HomeServer("http://127.0.0.1:8797")
    private val workers = Executors.newFixedThreadPool(4)
    private lateinit var frame: FrameLayout
    private lateinit var web: WebView
    private var fullScreen: View? = null
    private var leaveFullScreen: WebChromeClient.CustomViewCallback? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WebView.setWebContentsDebuggingEnabled(true)
        web = WebView(this)
        web.setBackgroundColor(Color.BLACK)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.allowFileAccess = false
        web.settings.allowContentAccess = false
        web.addJavascriptInterface(Bridge(), "OnlyGuarderApp")
        web.webViewClient = Requests()
        web.webChromeClient = FullScreen()
        web.setDownloadListener { url, _, disposition, type, _ -> workers.execute { download(url, disposition, type) } }
        frame = FrameLayout(this)
        frame.fitsSystemWindows = true
        frame.addView(web)
        setContentView(frame)
        web.loadUrl("$SITE/")
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        when {
            fullScreen != null -> leaveFullScreen?.onCustomViewHidden()
            web.canGoBack() -> web.goBack()
            else -> @Suppress("DEPRECATION") super.onBackPressed()
        }
    }

    private fun pathOf(uri: Uri): String = (uri.encodedPath ?: "/") + (uri.encodedQuery?.let { "?$it" } ?: "")

    /** Page, pictures, videos and captions */
    private inner class Requests : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
            !request.url.toString().startsWith("$SITE/")

        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
            if (!request.url.toString().startsWith("$SITE/") || request.method != "GET") return refused(403, "Not allowed")
            val range = request.requestHeaders.entries.firstOrNull { it.key.equals("Range", ignoreCase = true) }?.value
            val path = pathOf(request.url)
            return try {
                val answer = server.request("GET", path, range = range)
                val part = answer.header("Content-Range")
                Log.d(TAG, "$path range=$range -> ${answer.status} ${part.orEmpty()}")
                val type = answer.header("Content-Type").orEmpty()
                val mime = type.substringBefore(';').trim().ifEmpty { "application/octet-stream" }
                if (path == "/") return page(answer)
                WebResourceResponse(mime, if (mime.startsWith("text/")) "utf-8" else null, answer.status, answer.reason, answer.headers, PartOfFile.of(answer.body, part))
            } catch (error: Exception) {
                Log.w(TAG, "$path failed", error)
                refused(502, "Home does not answer")
            }
        }

        private fun page(answer: Answer): WebResourceResponse {
            val html = answer.body.bufferedReader().use { it.readText() }.replaceFirst("<head>", "<head><script>$REQUESTS_THROUGH_APP</script>")
            return WebResourceResponse("text/html", "utf-8", html.byteInputStream())
        }

        private fun refused(status: Int, reason: String) =
            WebResourceResponse("text/plain", "utf-8", status, reason, emptyMap(), "".byteInputStream())
    }

    /** All other requests. Android does not show the app the body of a request, so the page hands it over here. */
    private inner class Bridge {
        @JavascriptInterface
        fun request(id: Int, method: String, path: String, body: String?) {
            workers.execute {
                val (status, text) = try {
                    val answer = server.request(method, path, body)
                    answer.status to answer.body.bufferedReader().use { it.readText() }
                } catch (error: Exception) {
                    Log.w(TAG, "$method $path failed", error)
                    0 to ""
                }
                runOnUiThread { web.evaluateJavascript("onlyGuarderAnswer($id, $status, ${JSONObject.quote(text)})", null) }
            }
        }
    }

    private inner class FullScreen : WebChromeClient() {
        override fun onShowCustomView(view: View, callback: CustomViewCallback) {
            fullScreen = view
            leaveFullScreen = callback
            frame.addView(view, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
            web.visibility = View.INVISIBLE
            Log.d(TAG, "full screen on")
        }

        override fun onHideCustomView() {
            frame.removeView(fullScreen)
            fullScreen = null
            web.visibility = View.VISIBLE
            Log.d(TAG, "full screen off")
        }
    }

    private fun download(url: String, disposition: String?, type: String?) {
        if (!url.startsWith("$SITE/")) return
        val name = URLUtil.guessFileName(url, disposition, type)
        try {
            val answer = server.request("GET", pathOf(Uri.parse(url)))
            check(answer.status == 200) { "status ${answer.status}" }
            val size = answer.body.use { source ->
                if (Build.VERSION.SDK_INT >= 29) {
                    val target = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                        put(MediaStore.Downloads.DISPLAY_NAME, name)
                        put(MediaStore.Downloads.MIME_TYPE, type)
                    })!!
                    contentResolver.openOutputStream(target)!!.use { source.copyTo(it) }
                } else {
                    File(getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), name).outputStream().use { source.copyTo(it) }
                }
            }
            Log.d(TAG, "downloaded $name, $size bytes")
        } catch (error: Exception) {
            Log.w(TAG, "download of $name failed", error)
        }
    }

    companion object {
        private const val TAG = "ViewerTest"
        // Never resolved on the network, because the app answers every request to it
        private const val SITE = "https://viewer.onlyguarder.invalid"
        private val REQUESTS_THROUGH_APP = """
            (() => {
              const waiting = new Map();
              let last = 0;
              window.fetch = (path, options = {}) => new Promise((resolve, reject) => {
                waiting.set(++last, { resolve, reject });
                OnlyGuarderApp.request(last, options.method || "GET", path, options.body === undefined ? null : options.body);
              });
              window.onlyGuarderAnswer = (id, status, text) => {
                const { resolve, reject } = waiting.get(id);
                waiting.delete(id);
                if (status) resolve(new Response([204, 205, 304].includes(status) ? null : text, { status }));
                else reject(new TypeError("Home does not answer"));
              };
            })();
        """.trimIndent()
    }
}
