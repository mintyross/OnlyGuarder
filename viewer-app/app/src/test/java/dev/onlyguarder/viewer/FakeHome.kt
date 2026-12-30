package dev.onlyguarder.viewer

import java.io.File
import java.io.InputStream
import java.io.OutputStream
import java.net.ServerSocket
import java.net.Socket
import java.nio.ByteBuffer
import java.nio.file.Files
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import kotlin.concurrent.thread

/** A key of a home server with its own certificate, as the entrance of the real one has it. */
class HomeKey {
    val store: KeyStore = make()
    val text: String = P256.keyText(store.getCertificate("home").publicKey)

    fun sign(words: String): String = Signature.getInstance("SHA256withECDSA").run {
        initSign(store.getKey("home", WORD) as PrivateKey)
        update(words.toByteArray())
        P256.toText(P256.shortForm(sign()))
    }

    companion object {
        val WORD = "changeit".toCharArray()

        /** Java has no other way to make a certificate than its own tool. */
        private fun make(): KeyStore {
            val folder = Files.createTempDirectory("home-key").toFile()
            try {
                val file = File(folder, "keys")
                val tool = File(System.getProperty("java.home"), "bin/keytool").path
                val made = ProcessBuilder(
                    tool, "-genkeypair", "-alias", "home", "-keyalg", "EC", "-keysize", "256", "-dname", "CN=home", "-storetype", "PKCS12",
                    "-storepass", String(WORD), "-keystore", file.path,
                ).redirectErrorStream(true).start()
                val said = made.inputStream.bufferedReader().readText()
                check(made.waitFor(60, TimeUnit.SECONDS) && made.exitValue() == 0) { said }
                return KeyStore.getInstance("PKCS12").apply { file.inputStream().use { load(it, WORD) } }
            } finally {
                folder.deleteRecursively()
            }
        }

        // Making one takes a second, so the tests share them
        val HOME by lazy(::HomeKey)
        val OTHER by lazy(::HomeKey)
    }
}

class Asked(val method: String, val path: String, val headers: Map<String, String>, val body: String)

/** The web server of a home, with or without encryption. [reply] writes the whole answer, or nothing to end the connection. */
class FakeWeb(key: HomeKey?, private val reply: (Asked, OutputStream) -> Unit) : AutoCloseable {
    val asked = CopyOnWriteArrayList<Asked>()
    val connections = AtomicInteger()
    private val sockets = CopyOnWriteArrayList<Socket>()
    private val server: ServerSocket = if (key == null) ServerSocket(0) else {
        val keys = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply { init(key.store, HomeKey.WORD) }
        SSLContext.getInstance("TLS").apply { init(keys.keyManagers, null, null) }.serverSocketFactory.createServerSocket(0)
    }
    val port get() = server.localPort

    init {
        thread(isDaemon = true) {
            runCatching {
                while (true) {
                    val socket = server.accept()
                    connections.incrementAndGet()
                    sockets.add(socket)
                    thread(isDaemon = true) { runCatching { socket.use(::serve) } }
                }
            }
        }
    }

    private fun serve(socket: Socket) {
        val input = socket.getInputStream().buffered()
        while (true) {
            val (method, path) = line(input)?.split(' ') ?: return
            val headers = generateSequence { line(input) }.takeWhile { it.isNotEmpty() }
                .associate { it.substringBefore(':').lowercase() to it.substringAfter(':').trim() }
            val body = ByteArray(headers["content-length"]?.toInt() ?: 0).also { input.readNBytes(it, 0, it.size) }
            val question = Asked(method, path, headers, String(body)).also(asked::add)
            val counted = Counted(socket.getOutputStream())
            reply(question, counted)
            if (counted.count == 0) return
        }
    }

    private class Counted(private val below: OutputStream) : OutputStream() {
        var count = 0
        override fun write(byte: Int) = write(byteArrayOf(byte.toByte()), 0, 1)
        override fun write(data: ByteArray, from: Int, length: Int) { below.write(data, from, length); count += length }
    }

    private fun line(input: InputStream): String? {
        val line = StringBuilder()
        while (true) {
            val byte = input.read()
            if (byte < 0) return null
            if (byte == 10) return line.trimEnd('\r').toString()
            line.append(byte.toChar())
        }
    }

    /** Without the usual farewell, which would wait for an answer that nobody reads any more. */
    fun endConnections() = sockets.forEach { runCatching { it.setSoLinger(true, 0); it.close() } }

    override fun close() {
        server.close()
        endConnections()
    }

    companion object {
        fun answer(out: OutputStream, body: ByteArray, status: String = "200 OK", vararg headers: String) =
            out.write((listOf("HTTP/1.1 $status", "Content-Length: ${body.size}") + headers + listOf("", "")).joinToString("\r\n").toByteArray() + body)
    }
}

/**
 * The line service at home: every stream becomes a connection to [port]. Pieces that wait together leave in the wrong order,
 * as they do over several connections.
 */
class FakeLine(private val port: Int) {
    lateinit var tunnel: Tunnel

    /** Where the messages for the phone go */
    var toPhone: (ByteArray) -> Unit = { tunnel.take(it) }
    val closed = CopyOnWriteArrayList<Int>()

    // The bytes that home sends before the phone allows more
    private val ahead = 1_000_000
    val sentPieces = AtomicInteger()

    /** After this many pieces to the phone, nothing more arrives */
    @Volatile
    var cutAfter = Int.MAX_VALUE

    private class End(val socket: Socket) {
        val lock = Object()
        var allowed = 0
        val early = HashMap<Int, ByteArray>()
        var next = 0
    }

    private val ends = ConcurrentHashMap<Int, End>()

    @Synchronized
    fun put(message: ByteArray) {
        val head = ByteBuffer.wrap(message)
        val kind = head.get().toInt()
        val id = head.getInt()
        val number = head.getInt()
        val data = message.copyOfRange(Tunnel.HEAD, message.size)
        when (kind) {
            Tunnel.DATA -> {
                val end = ends.getOrPut(id) { End(Socket("127.0.0.1", port)).also { begin(id, it) } }
                end.early[number] = data
                while (true) runCatching { end.socket.getOutputStream().write(end.early.remove(end.next) ?: return) }.also { end.next++ }
            }
            Tunnel.CLOSE -> { closed.add(id); ends[id]?.run { socket.close(); synchronized(lock) { lock.notifyAll() } } }
            Tunnel.ALLOW -> ends[id]?.run { synchronized(lock) { allowed += ByteBuffer.wrap(data).getInt(); lock.notifyAll() } }
        }
    }

    private fun begin(id: Int, end: End) {
        end.allowed = ahead
        thread(isDaemon = true) {
            var number = 0
            val waiting = ArrayList<ByteArray>()
            fun flush() {
                waiting.shuffled().forEach { if (sentPieces.incrementAndGet() <= cutAfter) toPhone(it) }
                waiting.clear()
            }
            val input = end.socket.getInputStream()
            val buffer = ByteArray(Tunnel.PIECE)
            while (true) {
                val count = runCatching { input.read(buffer) }.getOrDefault(-1)
                if (count < 0) break
                synchronized(end.lock) {
                    while (end.allowed < count && !end.socket.isClosed) { flush(); end.lock.wait(5_000) }
                    end.allowed -= count
                }
                waiting.add(message(Tunnel.DATA, id, number++, buffer.copyOf(count)))
                if (waiting.size == 8 || input.available() == 0) flush()
            }
            waiting.add(message(Tunnel.CLOSE, id, number))
            flush()
        }
    }

    companion object {
        fun message(kind: Int, id: Int, number: Int, data: ByteArray = ByteArray(0)): ByteArray =
            ByteBuffer.allocate(Tunnel.HEAD + data.size).put(kind.toByte()).putInt(id).putInt(number).put(data).array()
    }
}
