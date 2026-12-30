package dev.onlyguarder.trial

import android.annotation.SuppressLint
import android.util.Log
import java.io.BufferedInputStream
import java.io.FilterInputStream
import java.io.InputStream
import java.net.Socket
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

class Answer(val status: Int, val headers: Map<String, String>, val body: InputStream)

/** HTTPS to the home server. It accepts only the key that the phone knows, here from run.py and later from the pairing. */
class Home(private val connect: () -> Socket, private val knownKey: String) {
    private val tls = SSLContext.getInstance("TLS").apply { init(null, arrayOf(OnlyKnownKey()), null) }

    fun get(path: String, range: String? = null): Answer {
        val socket = tls.socketFactory.createSocket(connect(), "home", 443, true) as SSLSocket
        try {
            socket.startHandshake()
            val asked = "GET $path HTTP/1.1\r\nHost: home\r\nConnection: close\r\n" + (range?.let { "Range: $it\r\n" } ?: "") + "\r\n"
            socket.outputStream.write(asked.toByteArray())
            val body = BufferedInputStream(socket.inputStream, 32_768)
            val lines = generateSequence { line(body).ifEmpty { null } }.toList()
            val headers = lines.drop(1).associate { it.substringBefore(':').lowercase() to it.substringAfter(':').trim() }
            return Answer(lines.first().split(' ')[1].toInt(), headers, object : FilterInputStream(body) {
                override fun read(buffer: ByteArray, offset: Int, length: Int): Int = try {
                    super.read(buffer, offset, length)
                } catch (problem: Exception) {
                    // The web view does not say why a request ended
                    Log.w("PhoneTrial", "$path ended early", problem)
                    throw problem
                }

                override fun close() = socket.close()
            })
        } catch (problem: Exception) {
            socket.close()
            throw problem
        }
    }

    private fun line(input: InputStream) = StringBuilder().apply {
        while (true) when (val byte = input.read()) { -1, 10 -> break; 13 -> {} else -> append(byte.toChar()) }
    }.toString()

    @SuppressLint("CustomX509TrustManager")
    private inner class OnlyKnownKey : X509TrustManager {
        override fun checkServerTrusted(chain: Array<X509Certificate>, type: String) {
            val key = MessageDigest.getInstance("SHA-256").digest(chain[0].publicKey.encoded).joinToString("") { "%02x".format(it) }
            if (key != knownKey) throw CertificateException("another key")
        }

        override fun checkClientTrusted(chain: Array<X509Certificate>, type: String) = throw CertificateException("not used")
        override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
    }
}
