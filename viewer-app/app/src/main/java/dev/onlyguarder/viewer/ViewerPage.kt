package dev.onlyguarder.viewer

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Color
import android.net.Uri
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.JsResult
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import org.json.JSONObject
import java.util.concurrent.ExecutorService

/** What the page needs from the app around it. All functions are called on the main thread. */
interface PageHost {
    fun pageShown()
    fun pageProblem(problem: HomeProblem)

    /** A request of the open page did not reach home from outside. */
    fun outsideProblem(problem: OutsideProblem)
    fun pageCrashed()
    fun openFullScreen(view: View, close: WebChromeClient.CustomViewCallback)
    fun closeFullScreen()
    fun download(path: String)
    fun openOutside(uri: Uri)
    fun openCloudflare(page: String)
    fun openTelegram(bot: String, code: String)
    fun openSettings()

    /** The theme that was chosen in the page, and whether the page has its bar on top. */
    fun lookOfPage(theme: String, hasBar: Boolean)
    fun ask(question: String, answer: (Boolean) -> Unit)
    fun pair(link: String)
    fun copy(text: String)
    fun print()

    /** Android asks for the finger. [answer] gets what the page hears, see Fingerprint. */
    fun askForFingerprint(name: String, challenge: String, answer: (JSONObject) -> Unit)
}

/** Shows the viewer page of the home server. The page has no network of its own: this class answers all its requests. */
@SuppressLint("ViewConstructor", "SetJavaScriptEnabled")
class ViewerPage(context: Context, private val server: HomeServer, private val workers: ExecutorService, private val host: PageHost) : WebView(context) {
    init {
        setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        setBackgroundColor(Color.TRANSPARENT)
        overScrollMode = OVER_SCROLL_NEVER
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        // The viewer starts the next recording by itself
        settings.mediaPlaybackRequiresUserGesture = false
        addJavascriptInterface(Bridge(), "OnlyGuarderApp")
        webViewClient = Requests()
        webChromeClient = Windows()
        setDownloadListener { url, _, _, _, _ -> if (isOurs(Uri.parse(url))) host.download(pathOf(Uri.parse(url))) }
    }

    private var leavesWithoutAsking = false

    /** Whether the page was loaded at least once, even if only to say that home does not answer */
    private var isLoaded = false

    /** The part of the viewer that is open, for example "/settings/security" */
    val openPart: String? get() = url?.let { Uri.parse(it).encodedFragment }

    /** Always loads the page from home. An address that differs only in its part would just move inside the open page. */
    fun open(part: String?) {
        if (!isLoaded) return loadUrl("$SITE/" + if (part.isNullOrEmpty()) "" else "#$part")
        leavesWithoutAsking = true
        evaluateJavascript("location.replace(${JSONObject.quote("#" + part.orEmpty())}); location.reload()", null)
    }

    /** Loads the page again in the same place. Changes that were not saved cannot be kept, so nobody is asked about them. */
    fun beginAgain() {
        leavesWithoutAsking = true
        reload()
    }

    /**
     * The page knows best what is open above it and where somebody came from. leave is called when nothing is left to go
     * back to, and also when the page does not answer, because the gesture must never do nothing.
     */
    fun back(leave: () -> Unit) {
        var isAnswered = false
        val answer = { stays: Boolean ->
            if (!isAnswered) {
                isAnswered = true
                if (!stays) leave()
            }
        }
        postDelayed({ answer(false) }, BACK_MS)
        // A viewer of an earlier version does not have this function
        evaluateJavascript("window.onlyGuarderBack ? onlyGuarderBack() : null") { said ->
            if (said == "null" && !isAnswered && canGoBack() && openPart != "/dashboard") {
                goBack()
                answer(true)
            } else answer(said == "true")
        }
    }

    /** The web view can keep the screen on after a video was paused, so the app decides this itself. */
    private fun holdScreen(hold: Boolean) {
        keepScreenOn = hold
        if (!hold) for (index in 0 until childCount) getChildAt(index).keepScreenOn = false
    }

    private fun tell(problem: Exception) {
        if (problem is WrongServer) post { host.pageProblem(problem) }
        if (problem is OutsideProblem) post { host.outsideProblem(problem) }
    }

    private fun isOurs(uri: Uri) = uri.scheme == "https" && uri.encodedAuthority == HOST

    private fun pathOf(uri: Uri): String = (uri.encodedPath?.ifEmpty { "/" } ?: "/") + (uri.encodedQuery?.let { "?$it" } ?: "")

    /** Page, pictures, videos and captions */
    private inner class Requests : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val uri = request.url
            if (isOurs(uri) && (uri.path.orEmpty() in listOf("", "/") || isDownload(uri))) return false
            if (uri.scheme == "otpauth") host.openOutside(uri)
            return true
        }

        // Called on other threads
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
            val uri = request.url
            if (!isOurs(uri) || request.method != "GET") return refused(403, "Not allowed")
            // The app loads downloads itself. This only makes the page hand them over
            if (isDownload(uri)) return WebResourceResponse(
                "application/octet-stream", null, 200, "OK", mapOf("Content-Disposition" to "attachment"), "".byteInputStream(),
            )
            val path = pathOf(uri)
            return try {
                if (request.isForMainFrame) {
                    if (path == "/") screens() else refused(403, "Not allowed")
                } else {
                    val range = request.requestHeaders.entries.firstOrNull { it.key.equals("Range", ignoreCase = true) }?.value
                    media(server.request("GET", path, range = range))
                }
            } catch (problem: HomeProblem) {
                if (request.isForMainFrame) post { host.pageProblem(problem) } else tell(problem)
                refused(502, "Home does not answer")
            }
        }

        private fun screens(): WebResourceResponse {
            val page = server.screens().toString(Charsets.UTF_8)
            val headers = mapOf("Content-Security-Policy" to "frame-src 'none'; object-src 'none'; base-uri 'none'", "Cache-Control" to "no-store")
            val html = page.replaceFirst("<head>", "<head><script>$THROUGH_THE_APP</script>")
            return WebResourceResponse("text/html", "utf-8", 200, "OK", headers, html.byteInputStream())
        }

        /** Only pictures, videos and captions, so that no answer can bring a script into the signed page */
        private fun media(answer: Answer): WebResourceResponse {
            val type = answer.header("Content-Type").orEmpty().substringBefore(';').trim().lowercase()
            val isMedia = (type.startsWith("image/") && type != "image/svg+xml") || type.startsWith("video/") || type.startsWith("audio/") || type == "text/vtt"
            if (answer.status !in 200..299 || !isMedia) {
                answer.body.close()
                return refused(if (answer.status >= 400) answer.status else 502, answer.reason)
            }
            val headers = listOf("Content-Length", "Content-Range", "Accept-Ranges", "Cache-Control")
                .mapNotNull { name -> answer.header(name)?.let { name to it } }.toMap()
            return WebResourceResponse(
                type, if (type == "text/vtt") "utf-8" else null, answer.status, answer.reason, headers,
                PartOfFile.of(answer.body, answer.header("Content-Range")),
            )
        }

        private fun refused(status: Int, reason: String) =
            WebResourceResponse("text/plain", "utf-8", status, reason, emptyMap(), "".byteInputStream())

        private fun isDownload(uri: Uri) = uri.getQueryParameter("download") == "1"

        override fun onPageCommitVisible(view: WebView, url: String) {
            leavesWithoutAsking = false
            isLoaded = true
            host.pageShown()
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            host.pageCrashed()
            return true
        }
    }

    /** All other requests, and what a browser does for a page. Called on another thread. */
    private inner class Bridge {
        @JavascriptInterface
        fun request(id: Int, method: String, path: String, body: String?) {
            workers.execute {
                val (status, text) = try {
                    server.request(method, path, body).let { it.status to it.text() }
                } catch (problem: Exception) {
                    tell(problem)
                    0 to ""
                }
                post { evaluateJavascript("onlyGuarderAnswer($id, $status, ${JSONObject.quote(text)})", null) }
            }
        }

        @JavascriptInterface
        fun homeAddress(): String = server.currentAddress()

        @JavascriptInterface
        fun openSettings() { post { host.openSettings() } }

        @JavascriptInterface
        fun look(theme: String, hasBar: Boolean) { post { host.lookOfPage(theme, hasBar) } }

        @JavascriptInterface
        fun pair(link: String) { post { host.pair(link) } }

        @JavascriptInterface
        fun openCloudflare(page: String) { post { host.openCloudflare(page) } }

        @JavascriptInterface
        fun openTelegram(bot: String, code: String) { post { host.openTelegram(bot, code) } }

        @JavascriptInterface
        fun copy(text: String) { post { host.copy(text) } }

        @JavascriptInterface
        fun playing(isPlaying: Boolean) { post { holdScreen(isPlaying) } }

        @JavascriptInterface
        fun print() { post { host.print() } }

        @JavascriptInterface
        fun fingerprint(): String = Fingerprint.state(context)

        @JavascriptInterface
        fun askForFingerprint(id: Int, name: String, challenge: String) {
            post { host.askForFingerprint(name, challenge) { answer -> evaluateJavascript("onlyGuarderFingerprint($id, $answer)", null) } }
        }

        @JavascriptInterface
        fun forgetFingerprint() = Fingerprint.forget()
    }

    private inner class Windows : WebChromeClient() {
        override fun onShowCustomView(view: View, callback: CustomViewCallback) = host.openFullScreen(view, callback)

        override fun onHideCustomView() = host.closeFullScreen()

        override fun onJsBeforeUnload(view: WebView, url: String, message: String, result: JsResult): Boolean {
            if (leavesWithoutAsking) result.confirm()
            return leavesWithoutAsking
        }

        // Without this, Android names an address that does not exist above the question
        override fun onJsConfirm(view: WebView, url: String, message: String, result: JsResult): Boolean {
            host.ask(message) { isSure -> if (isSure) result.confirm() else result.cancel() }
            return true
        }
    }

    private companion object {
        // Never looked up on the network, because the app answers every request to it. Its ending is reserved for homes, so it
        // belongs to nobody, and it is a public suffix: password managers such as Bitwarden find no entry without one
        const val HOST = "viewer.onlyguarder.home.arpa"
        const val SITE = "https://$HOST"
        const val BACK_MS = 1_000L
        val THROUGH_THE_APP = """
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
                else reject(new TypeError("Your home does not answer"));
              };
              const tellPlaying = () => OnlyGuarderApp.playing([...document.querySelectorAll("video")].some((video) => !video.paused && !video.ended));
              for (const type of ["playing", "pause", "ended", "emptied"]) document.addEventListener(type, tellPlaying, true);
              // A video that is taken off the page tells nobody that it stopped
              window.addEventListener("hashchange", () => setTimeout(tellPlaying, 1000));
              window.print = () => OnlyGuarderApp.print();
              Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => OnlyGuarderApp.copy(text) } });
            })();
        """.trimIndent()
    }
}
