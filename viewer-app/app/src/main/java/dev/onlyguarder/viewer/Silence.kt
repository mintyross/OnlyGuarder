package dev.onlyguarder.viewer

import android.app.AlarmManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import org.json.JSONObject
import java.text.DateFormat
import java.util.Date
import kotlin.concurrent.thread

/**
 * The offline alarm on this phone. The introducer sends it through Google when home has gone silent. The app also asks
 * the introducer by itself about every quarter of an hour, so a silent home is noticed without Google too. Both ways use the
 * same notification.
 */
object Silence {
    /** What to do with the notification after the introducer has said how home is. */
    enum class Step { NOTHING, SHOW, ADD_TIME, HOME_IS_BACK }

    private const val TAG = "silence"
    private const val TITLE = "Your home has gone silent"
    private const val CAUSES = "The power, the internet or the server is off."
    private const val QUESTION_JOB = 4
    private const val QUARTER_HOUR_MS = 15 * 60_000L
    private const val CONNECT_S = 15L

    /** In place of the time, while only the alarm from Google is known */
    const val TIME_UNKNOWN = -1L

    private val lock = Any()

    /**
     * [told] is the beginning of the silence that this phone has shown, [TIME_UNKNOWN], or 0 when it has shown none.
     * The introducer says "alarm" only when the waiting time is over and nobody has paused the alarm.
     */
    fun next(home: JSONObject, told: Long): Step {
        if (!home.optBoolean("silent")) return if (told == 0L) Step.NOTHING else Step.HOME_IS_BACK
        if (!home.optBoolean("alarm")) return Step.NOTHING
        return when (told) {
            TIME_UNKNOWN -> Step.ADD_TIME
            home.optLong("since", TIME_UNKNOWN) -> Step.NOTHING
            else -> Step.SHOW
        }
    }

    /** The sealed alarm has arrived. When home prepared it is not when home went silent, so no time is shown yet. */
    fun arrived(context: Context, alert: Alert) {
        AlertStore(context).silence = TIME_UNKNOWN
        Alerts.show(context, TAG, alert.title, alert.text, alertId = TAG)
    }

    /** Asks the introducer how home is, and tells it when the person can see the alarm. */
    fun ask(context: Context, seconds: Long = CONNECT_S) = synchronized(lock) {
        Alerts.talk(context) { talk ->
            val home = talk.waitForHome(seconds) ?: return@talk
            val store = AlertStore(context)
            val since = home.optLong("since", TIME_UNKNOWN)
            when (next(home, store.silence)) {
                Step.NOTHING -> Unit
                Step.SHOW -> Alerts.show(context, TAG, TITLE, words(since), alertId = TAG)
                Step.ADD_TIME -> if (Alerts.isShowing(context, TAG)) Alerts.show(context, TAG, TITLE, words(since), alertId = TAG, isUpdate = true)
                Step.HOME_IS_BACK -> if (Alerts.isShowing(context, TAG)) {
                    Alerts.show(context, TAG, "Your home was silent", "It is back now.", alertId = TAG, isUpdate = true)
                }
            }
            when {
                !home.optBoolean("silent") -> store.silence = 0
                home.optBoolean("alarm") -> {
                    store.silence = since
                    // Without permission nobody sees it, so the introducer must go on
                    if (Alerts.canShow(context)) HomeLine.tell(JSONObject().put("type", "alarm_shown"))
                }
            }
        }
    }

    private fun words(since: Long): String {
        if (since == TIME_UNKNOWN) return CAUSES
        return "Silent since ${DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT).format(Date(since))}. $CAUSES"
    }

    // The question every quarter of an hour. A job survives a restart of the phone, but Android runs none in deep sleep.
    // There, only an alarm wakes the app, and only an app with the exemption then gets internet

    fun plan(context: Context) {
        planWhileAsleep(context)
        val jobs = context.getSystemService(JobScheduler::class.java)
        if (jobs.getPendingJob(QUESTION_JOB) != null) return
        jobs.schedule(
            JobInfo.Builder(QUESTION_JOB, ComponentName(context, SilenceJob::class.java))
                .setPeriodic(QUARTER_HOUR_MS).setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build(),
        )
    }

    /** Every question moves the alarm, so there is always one. In deep sleep, Android lets it go off some minutes later. */
    private fun planWhileAsleep(context: Context) {
        if (!mayAskWhileAsleep(context)) return
        val at = SystemClock.elapsedRealtime() + QUARTER_HOUR_MS
        context.getSystemService(AlarmManager::class.java).setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, wakeUp(context))
    }

    private fun wakeUp(context: Context) =
        PendingIntent.getBroadcast(context, 0, Intent(context, SilenceReceiver::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    fun cancel(context: Context) {
        context.getSystemService(JobScheduler::class.java).cancel(QUESTION_JOB)
        context.getSystemService(AlarmManager::class.java).cancel(wakeUp(context))
    }

    /** Whether the person has exempted the app from battery saving. */
    fun mayAskWhileAsleep(context: Context): Boolean =
        context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName)

    fun quarterHourly(context: Context, seconds: Long = CONNECT_S) {
        if (!AlertStore(context).isOn) return cancel(context)
        plan(context)
        try {
            ask(context, seconds)
        } catch (problem: AlertProblem) {
            // The daily check says so, and also ends this question
            if (!problem.isRemoved) throw problem
            Alerts.dailyCheck(context, isRemoved = true)
        }
    }
}

class SilenceReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext
        val awake = app.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "OnlyGuarder:silence")
        awake.acquire(10_000)
        val pending = goAsync()
        thread(name = "silence") {
            // Android gives a receiver ten seconds
            runCatching { Silence.quarterHourly(app, seconds = 7) }.onFailure { Log.w("ViewerAlerts", "home was not looked for", it) }
            pending.finish()
            if (awake.isHeld) awake.release()
        }
    }
}

class SilenceJob : JobService() {
    override fun onStartJob(job: JobParameters): Boolean {
        thread {
            runCatching { Silence.quarterHourly(applicationContext) }.onFailure { Log.w("ViewerAlerts", "home was not looked for", it) }
            jobFinished(job, false)
        }
        return true
    }

    override fun onStopJob(job: JobParameters): Boolean = false
}
