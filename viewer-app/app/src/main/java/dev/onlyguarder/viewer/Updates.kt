package dev.onlyguarder.viewer

import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.os.Build
import android.util.Log
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * Finds, loads and installs new versions of this app. From Android 12 on, an app may update itself without a
 * question. This happens only while the app is closed, because the installation ends it.
 */
object Updates {
    private const val TAG = "ViewerUpdate"
    private const val DAILY_JOB = 1
    private const val INSTALL_JOB = 2
    private const val DAY_MS = 24 * 60 * 60 * 1000L
    // A short look at another app, for example for a login code, must not end this one
    private const val CLOSED_FOR_MS = 10 * 60 * 1000L
    // Google Play Protect sometimes refuses a new file at first and accepts it later
    private const val QUIET_TRIES = 3
    private const val NO_SESSION = -1
    const val ASKED = "asked"

    @Volatile
    var appIsOpen = false

    /** Told on any thread when an installation did not work */
    @Volatile
    var onProblem: ((String) -> Unit)? = null

    /** The installation that runs now. A new one ends an older one, whose late answer means nothing any more */
    @Volatile
    private var session = NO_SESSION

    private fun values(context: Context) = context.getSharedPreferences("updates", Context.MODE_PRIVATE)
    private fun file(context: Context) = File(context.filesDir, "update.apk")

    /**
     * Asks GitHub for a new version and loads it. Returns the version that is ready, or null. [progress] gets
     * the version that is being loaded and how many percent of it have arrived.
     */
    @Synchronized
    fun find(context: Context, progress: (String, Int) -> Unit = { _, _ -> }): String? {
        val release = ViewerRelease.newest(open(BuildConfig.RELEASES_URL).inputStream.bufferedReader().use { it.readText() }, BuildConfig.DOWNLOADS_URL)
        values(context).edit().putLong("checked_at", System.currentTimeMillis()).apply()
        val ready = readyVersion(context)
        if (release == null || release.versionCode <= installed(context).number || release.versionName == ready) return ready
        val part = File(context.filesDir, "update.part")
        try {
            val connection = open(release.apkUrl)
            val size = connection.contentLength
            connection.inputStream.use { source ->
                part.outputStream().use { target ->
                    val buffer = ByteArray(32 * 1024)
                    var done = 0L
                    while (true) {
                        val count = source.read(buffer)
                        if (count < 0) break
                        target.write(buffer, 0, count)
                        done += count
                        if (size > 0) progress(release.versionName, (done * 100 / size).toInt().coerceAtMost(100))
                    }
                }
            }
            if (!part.renameTo(file(context))) throw IOException("the file could not be kept")
        } finally {
            part.delete()
        }
        return readyVersion(context) ?: throw IOException("the file on GitHub is not a newer OnlyGuarder Viewer")
    }

    fun checkedRecently(context: Context): Boolean =
        System.currentTimeMillis() - values(context).getLong("checked_at", 0) in 0 until 60 * 60 * 1000L

    /** The version in the loaded file. A file that is no newer version of this app is deleted. */
    @Synchronized
    fun readyVersion(context: Context): String? {
        val file = file(context)
        if (!file.exists()) return null
        val found = context.packageManager.getPackageArchiveInfo(file.path, 0)
        if (ViewerRelease.isUpdate(found?.packageName, found?.number, context.packageName, installed(context).number)) return found?.versionName
        file.delete()
        return null
    }

    /** Says whether the update can be tried without a question. */
    private fun canInstallQuietly(context: Context): Boolean = Build.VERSION.SDK_INT >= 31 &&
        context.packageManager.canRequestPackageInstalls() && failures(context) < QUIET_TRIES

    /** Says whether the person should be offered the update, because it will not or did not work by itself. */
    fun needsTap(context: Context): Boolean = !canInstallQuietly(context) || failures(context) > 0

    /** How often the loaded version was refused */
    private fun failures(context: Context): Int =
        if (values(context).getString("failed_version", null) == readyVersion(context)) values(context).getInt("failures", 0) else 0

    fun failed(context: Context) {
        val failures = failures(context) + 1
        values(context).edit().putString("failed_version", readyVersion(context)).putInt("failures", failures).apply()
    }

    fun isOutdated(result: Intent): Boolean =
        session != NO_SESSION && result.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, session) != session

    /**
     * Installs the loaded version. After a tap ([asked]), Android always puts its own question. Without it, some
     * phones hold the installation for more than a minute and then refuse it, while the person is waiting.
     */
    @Synchronized
    fun install(context: Context, asked: Boolean) {
        val version = readyVersion(context) ?: throw IOException("the new version must be loaded again")
        val installer = context.packageManager.packageInstaller
        installer.mySessions.forEach { runCatching { installer.abandonSession(it.sessionId) } }
        val wishes = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        wishes.setAppPackageName(context.packageName)
        if (Build.VERSION.SDK_INT >= 31) wishes.setRequireUserAction(
            if (asked) PackageInstaller.SessionParams.USER_ACTION_REQUIRED
            else PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED,
        )
        val id = installer.createSession(wishes)
        session = id
        installer.openSession(id).use { open ->
            val file = file(context)
            open.openWrite("app", 0, file.length()).use { target ->
                file.inputStream().use { it.copyTo(target) }
                open.fsync(target)
            }
            // Android adds the result to this message, so it must be changeable
            val changeable = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            val result = PendingIntent.getBroadcast(
                context, 0, Intent(context, InstallResult::class.java).putExtra(ASKED, asked), PendingIntent.FLAG_UPDATE_CURRENT or changeable,
            )
            Log.i(TAG, "installing $version")
            open.commit(result.intentSender)
        }
    }

    fun planDailyCheck(context: Context) {
        val jobs = context.getSystemService(JobScheduler::class.java)
        if (jobs.getPendingJob(DAILY_JOB) != null) return
        jobs.schedule(
            JobInfo.Builder(DAILY_JOB, ComponentName(context, UpdateJob::class.java))
                .setPeriodic(DAY_MS).setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED).build(),
        )
    }

    fun planInstallation(context: Context) {
        context.getSystemService(JobScheduler::class.java).schedule(
            JobInfo.Builder(INSTALL_JOB, ComponentName(context, UpdateJob::class.java)).setMinimumLatency(CLOSED_FOR_MS).build(),
        )
    }

    fun runJob(context: Context, id: Int) {
        try {
            if (id == DAILY_JOB) find(context)
            if (!appIsOpen && readyVersion(context) != null && canInstallQuietly(context)) install(context, asked = false)
        } catch (error: Exception) {
            Log.w(TAG, "update failed", error)
        }
    }

    private fun installed(context: Context): PackageInfo = context.packageManager.getPackageInfo(context.packageName, 0)

    private val PackageInfo.number: Long
        get() = if (Build.VERSION.SDK_INT >= 28) longVersionCode else @Suppress("DEPRECATION") versionCode.toLong()

    private fun open(address: String): HttpURLConnection {
        val connection = URL(address).openConnection() as HttpURLConnection
        connection.connectTimeout = 10_000
        connection.readTimeout = 30_000
        connection.setRequestProperty("User-Agent", "OnlyGuarderViewer")
        if (connection.responseCode != 200) throw IOException("GitHub answered ${connection.responseCode}")
        return connection
    }
}

class UpdateJob : JobService() {
    override fun onStartJob(job: JobParameters): Boolean {
        thread {
            Updates.runJob(applicationContext, job.jobId)
            jobFinished(job, false)
        }
        return true
    }

    override fun onStopJob(job: JobParameters): Boolean = false
}

/** Receives Android's answer to an installation. After a success, the new version runs already. */
class InstallResult : BroadcastReceiver() {
    override fun onReceive(context: Context, result: Intent) {
        if (Updates.isOutdated(result)) return
        when (val status = result.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_SUCCESS -> Log.i("ViewerUpdate", "installed")
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val question = result.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                // A closed app may not open Android's question, so the app offers the update when it is opened
                if (Updates.appIsOpen && question != null) context.startActivity(question.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                else {
                    Log.i("ViewerUpdate", "Android asks for a tap")
                    Updates.failed(context)
                }
            }
            else -> {
                val reason = result.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
                Log.w("ViewerUpdate", "not installed: $status $reason")
                val isCancelled = status == PackageInstaller.STATUS_FAILURE_ABORTED
                // Cancel in Android's question says nothing about whether the update would work
                if (!isCancelled || !result.getBooleanExtra(Updates.ASKED, false)) Updates.failed(context)
                Updates.onProblem?.invoke("The update was not installed." + if (isCancelled) "" else " ${reason.orEmpty()}")
            }
        }
    }
}
