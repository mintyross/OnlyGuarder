package dev.onlyguarder.guard

import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.InputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.SocketException
import kotlin.concurrent.thread

/** A small web server on this computer that answers every request with the status and text that [answer] returns. */
class FakeServer(private val answer: (Request) -> Pair<Int, String>) : Closeable {
    class Request(val method: String, val path: String, val body: ByteArray)

    val requests: MutableList<Request> = java.util.Collections.synchronizedList(mutableListOf())
    private val socket = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
    val config = GuardConfig("http://127.0.0.1:${socket.localPort}", "guard-1", "token")

    init {
        thread(isDaemon = true) {
            try {
                while (true) socket.accept().use { client ->
                    val input = client.getInputStream().buffered()
                    val (method, path) = readLine(input).split(" ")
                    var length = 0
                    while (true) {
                        val header = readLine(input)
                        if (header.isEmpty()) break
                        if (header.startsWith("Content-Length:", ignoreCase = true)) length = header.substringAfter(':').trim().toInt()
                    }
                    val request = Request(method, path, ByteArray(length).also { java.io.DataInputStream(input).readFully(it) })
                    requests.add(request)
                    val (status, text) = answer(request)
                    val body = text.toByteArray()
                    val head = "HTTP/1.1 $status Answer\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n"
                    client.getOutputStream().run { write(head.toByteArray()); write(body); flush() }
                }
            } catch (_: SocketException) {
                // The test is over
            }
        }
    }

    private fun readLine(input: InputStream): String {
        val line = ByteArrayOutputStream()
        while (true) {
            val next = input.read()
            if (next < 0 || next == '\n'.code) return line.toString("UTF-8").trimEnd('\r')
            line.write(next)
        }
    }

    override fun close() = socket.close()
}
