package dev.onlyguarder.guard

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.util.Log

/**
 * Plays the microphone through the phone speaker, for listening while the owner places the camera.
 * It is off by default. Recording keeps its own microphone use, and on some phones the microphone
 * cannot be shared, so [start] returns false and the screen says so. A speaker close to the microphone
 * can feed back, so headphones are the better choice while it is on.
 */
class LiveAudio {
    @Volatile var isRunning = false
        private set

    @Volatile private var wantRunning = false

    /** Returns false when the microphone or speaker cannot be opened. */
    @SuppressLint("MissingPermission")
    fun start(): Boolean {
        if (isRunning) return true
        val inputSize = AudioRecord.getMinBufferSize(RATE, CHANNEL_IN, ENCODING)
        val outputSize = AudioTrack.getMinBufferSize(RATE, CHANNEL_OUT, ENCODING)
        if (inputSize <= 0 || outputSize <= 0) return false

        val record = try {
            AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, CHANNEL_IN, ENCODING, inputSize * 2)
        } catch (e: IllegalArgumentException) {
            return false
        }
        if (record.state != AudioRecord.STATE_INITIALIZED) {
            record.release()
            return false
        }
        val track = AudioTrack(AudioManager.STREAM_MUSIC, RATE, CHANNEL_OUT, ENCODING, outputSize * 2, AudioTrack.MODE_STREAM)

        try {
            record.startRecording()
            track.play()
        } catch (e: IllegalStateException) {
            Log.w(TAG, "Live audio could not start, the microphone may be in use")
            record.release()
            track.release()
            return false
        }

        wantRunning = true
        isRunning = true
        Thread {
            val buffer = ByteArray(inputSize)
            try {
                while (wantRunning) {
                    val read = record.read(buffer, 0, buffer.size)
                    if (read > 0) track.write(buffer, 0, read)
                }
            } finally {
                record.stop()
                record.release()
                track.stop()
                track.release()
                isRunning = false
            }
        }.apply { name = "live-audio" }.start()
        return true
    }

    fun stop() {
        wantRunning = false
    }

    companion object {
        private const val TAG = "LiveAudio"
        private const val RATE = 16_000
        private const val CHANNEL_IN = AudioFormat.CHANNEL_IN_MONO
        private const val CHANNEL_OUT = AudioFormat.CHANNEL_OUT_MONO
        private const val ENCODING = AudioFormat.ENCODING_PCM_16BIT
    }
}
