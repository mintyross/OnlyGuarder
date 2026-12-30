package dev.onlyguarder.viewer

import android.annotation.SuppressLint
import java.io.Closeable
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.nio.ByteBuffer
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLEngine
import javax.net.ssl.SSLEngineResult.HandshakeStatus
import javax.net.ssl.SSLEngineResult.Status
import javax.net.ssl.SSLException
import javax.net.ssl.X509TrustManager

/**
 * The encryption of one stream, from this app to the home server. The invisible web view and the line service at home only
 * pass it on. It is driven here, because the ready-made sockets of older Android versions need a real connection below.
 */
class SecureStream(private val below: Tunnel.Stream, private val engine: SSLEngine) : Closeable {
    // From home and still encrypted, open for more
    private var arrived = ByteBuffer.allocate(maxOf(engine.session.packetBufferSize, LARGEST))

    // Decrypted and not read yet
    private var plain = ByteBuffer.allocate(maxOf(engine.session.applicationBufferSize, LARGEST)).apply { limit(0) }
    private var leaving = ByteBuffer.allocate(maxOf(engine.session.packetBufferSize, LARGEST))

    var timeoutMs: Long by below::timeoutMs

    /** Ends with an exception when the other end does not hold the key of the home. */
    fun begin() {
        engine.beginHandshake()
        goOn { throw IOException("home ended the connection") }
    }

    /** Does what the encryption itself needs, at the beginning and also later. */
    private inline fun goOn(ended: () -> Nothing) {
        while (true) when (engine.handshakeStatus) {
            HandshakeStatus.NEED_TASK -> generateSequence { engine.delegatedTask }.forEach(Runnable::run)
            HandshakeStatus.NEED_WRAP -> wrap(EMPTY.duplicate())
            HandshakeStatus.FINISHED, HandshakeStatus.NOT_HANDSHAKING, null -> return
            else -> if (!unwrap()) ended()
        }
    }

    private fun wrap(source: ByteBuffer) {
        while (true) {
            leaving.clear()
            val result = engine.wrap(source, leaving)
            if (result.status == Status.BUFFER_OVERFLOW) {
                leaving = ByteBuffer.allocate(leaving.capacity() * 2)
                continue
            }
            if (leaving.position() > 0) below.output.write(leaving.array(), 0, leaving.position())
            if (result.status == Status.CLOSED) throw SSLException("closed")
            if (!source.hasRemaining()) return
        }
    }

    /** Decrypts the next part, which can also be empty. Returns false at the end. */
    private fun unwrap(): Boolean {
        while (true) {
            arrived.flip()
            plain.clear()
            val result = try {
                engine.unwrap(arrived, plain)
            } finally {
                arrived.compact()
                plain.flip()
            }
            when (result.status!!) {
                Status.OK -> return true
                Status.CLOSED -> return false
                Status.BUFFER_OVERFLOW -> plain = ByteBuffer.allocate(plain.capacity() * 2).apply { limit(0) }
                Status.BUFFER_UNDERFLOW -> {
                    if (!arrived.hasRemaining()) throw SSLException("a part is too large")
                    val count = below.input.read(arrived.array(), arrived.position(), arrived.remaining())
                    if (count < 0) return false
                    arrived.position(arrived.position() + count)
                }
            }
        }
    }

    val input = object : InputStream() {
        override fun read(): Int = ByteArray(1).let { if (read(it, 0, 1) < 0) -1 else it[0].toInt() and 255 }

        override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
            if (length == 0) return 0
            while (!plain.hasRemaining()) {
                if (!unwrap()) return -1
                if (!plain.hasRemaining()) goOn { return -1 }
            }
            return minOf(length, plain.remaining()).also { plain.get(buffer, offset, it) }
        }

        override fun available(): Int = plain.remaining()

        override fun close() = this@SecureStream.close()
    }

    val output = object : OutputStream() {
        override fun write(byte: Int) = write(byteArrayOf(byte.toByte()), 0, 1)
        override fun write(buffer: ByteArray, offset: Int, length: Int) = wrap(ByteBuffer.wrap(buffer, offset, length))
        override fun close() = this@SecureStream.close()
    }

    /** From every thread. The lengths of HTTP show whether an answer was complete, so no goodbye is needed. */
    override fun close() = below.close()

    /** Accepts only the key that this phone knows from the pairing. Names, dates and signers do not matter. */
    @SuppressLint("CustomX509TrustManager")
    private class OnlyKnownKey(private val knownKey: String) : X509TrustManager {
        override fun checkServerTrusted(chain: Array<X509Certificate>, type: String) {
            val key = runCatching { P256.keyText(chain[0].publicKey) }.getOrNull()
            if (key == null || key != knownKey) throw CertificateException("another key")
        }

        override fun checkClientTrusted(chain: Array<X509Certificate>, type: String) = throw CertificateException("not used")
        override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
    }

    companion object {
        // A little more than the largest part that the encryption allows
        private const val LARGEST = 33_000
        private val EMPTY = ByteBuffer.allocate(0)

        /** One for each line, so that later streams begin faster. */
        fun contextFor(knownKey: String): SSLContext = SSLContext.getInstance("TLS").apply { init(null, arrayOf(OnlyKnownKey(knownKey)), null) }

        fun engineOf(context: SSLContext): SSLEngine = context.createSSLEngine("home", 443).apply { useClientMode = true }

        /** Whether the other end was refused because of its key. */
        fun isFalseKey(error: Throwable): Boolean = generateSequence(error) { it.cause }.take(10).any { it is CertificateException }
    }
}
