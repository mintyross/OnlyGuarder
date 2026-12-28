package dev.onlyguarder.viewer

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream

/** Saves files in the phone's Downloads folder. A file that did not arrive completely is deleted. */
object Downloads {
    fun save(context: Context, name: String, type: String, source: InputStream, size: Long?, progress: (Long) -> Unit) {
        if (Build.VERSION.SDK_INT >= 29) {
            val files = context.contentResolver
            val target = files.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, type)
                put(MediaStore.Downloads.IS_PENDING, 1)
            }) ?: throw IOException("Android did not create the file")
            try {
                (files.openOutputStream(target) ?: throw IOException("Android did not open the file")).use { copy(source, it, size, progress) }
                files.update(target, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
            } catch (error: Exception) {
                files.delete(target, null, null)
                throw error
            }
        } else {
            @Suppress("DEPRECATION")
            val folder = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS).apply { mkdirs() }
            val file = freeName(folder, name)
            try {
                file.outputStream().use { copy(source, it, size, progress) }
            } catch (error: Exception) {
                file.delete()
                throw error
            }
            MediaScannerConnection.scanFile(context, arrayOf(file.path), arrayOf(type), null)
        }
    }

    private fun freeName(folder: File, name: String): File {
        val start = name.substringBeforeLast('.')
        val end = name.substringAfterLast('.', "").let { if (it.isEmpty()) "" else ".$it" }
        return generateSequence(0) { it + 1 }.map { File(folder, if (it == 0) name else "$start ($it)$end") }.first { !it.exists() }
    }

    private fun copy(source: InputStream, target: OutputStream, size: Long?, progress: (Long) -> Unit) {
        val buffer = ByteArray(64 * 1024)
        var done = 0L
        while (true) {
            val count = source.read(buffer)
            if (count < 0) break
            target.write(buffer, 0, count)
            done += count
            progress(done)
        }
        if (size != null && done != size) throw IOException("the connection ended too early")
    }
}
