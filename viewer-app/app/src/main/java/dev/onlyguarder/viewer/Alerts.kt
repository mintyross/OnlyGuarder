package dev.onlyguarder.viewer

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.text.DateFormat
import java.util.Date
import java.util.concurrent.CompletableFuture
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/** Alerts on this phone: turning them on, showing and confirming them, and noticing when they no longer arrive. */
object Alerts {
    const val ALERT_ID = "alert"
    private const val TAG = "ViewerAlerts"
    private const val CHANNEL = "alerts"
    private const val PROBLEM = "problem"
    private const val PUSH_ADDRESS = "https://fcm.googleapis.com/fcm/send/"
    private const val DAILY_JOB = 3
    private const val HOUR_MS = 3_600_000L
    // Home sends a test every morning, so after this time at least one message is missing
    private const val SILENT_AFTER_MS = 36 * HOUR_MS
    private const val CONFIRM_S = 7L
    private const val CONNECT_S = 20L
    private const val ARRIVES_WITHIN_S = 30L
    // Home first waits for Google, and perhaps for an alert before this one
    private const val GOOGLE_ANSWERS_S = 40L

    // Turning on, turning off and the checks happen one after another
    private val changes = Any()

    /** The keys of an address that is being tried, and the sign that a message for it has arrived */
    @Volatile
    private var trying: Pair<PushKeys, CountDownLatch>? = null

    // Showing and confirming

    /** Reads a message of the push service. Returns what must still be done over the internet, if anything. */
    fun receive(context: Context, message: ByteArray): (() -> Unit)? {
        val home = HomeStore(context)
        val store = AlertStore(context)
        val (alert, keys) = AlertMessages.open(message, store.keys, home.key ?: return null, home.pairedId ?: return null) ?: run {
            Log.w(TAG, "a message that is not from home")
            return null
        }
        // Without permission nobody sees the alert, so home must use its other way
        val isShown = canShow(context)
        // This one was made hours ago, so it is no sign that home is there
        if (alert.kind == "silent") {
            if (isShown) Silence.arrived(context, alert)
            return { Silence.ask(context, CONFIRM_S) }
        }
        if (isShown && alert.kind != "test") show(context, alert.id, alert.title, alert.text, alert.sentAt, alert.id)
        store.heard(alert, isShown)
        trying?.let { (tried, arrived) -> if (tried.publicKey == keys.publicKey) arrived.countDown() }
        val mustConfirm = isShown && alert.wantsAnswer
        // Home speaks again, so the notification about its silence is out of date
        val mustCorrect = store.silence != 0L
        if (!mustConfirm && !mustCorrect) return null
        return {
            if (mustConfirm) confirm(context)
            if (mustCorrect) Silence.ask(context, CONFIRM_S)
        }
    }

    /** Tells home what was shown. What does not get through is told with the next alert or check. */
    fun confirm(context: Context, seconds: Long = CONFIRM_S) = talk(context) { confirmIn(context, it, seconds) }

    private fun confirmIn(context: Context, talk: HomeTalk, seconds: Long) {
        val store = AlertStore(context)
        val ids = store.unconfirmed
        if (ids.isEmpty() || talk.waitForHome(seconds) == null || !talk.say("shown", JSONObject().put("ids", JSONArray(ids)))) return
        // No answer is a good one. The introducer says at once when home is missing
        talk.answer("nothing", 1)
        store.confirmed(ids)
    }

    private fun channel(context: Context): NotificationManager {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Alerts from your home", NotificationManager.IMPORTANCE_HIGH))
        return manager
    }

    fun canShow(context: Context): Boolean = channel(context).run {
        areNotificationsEnabled() && getNotificationChannel(CHANNEL).importance != NotificationManager.IMPORTANCE_NONE
    }

    fun isShowing(context: Context, tag: String): Boolean = channel(context).activeNotifications.any { it.tag == tag }

    /** With [isUpdate], a notification that is already there changes without a sound. */
    fun show(
        context: Context, tag: String, title: String, text: String, time: Long = System.currentTimeMillis(), alertId: String? = null,
        isUpdate: Boolean = false,
    ) {
        if (tag == alertId) AlertStore(context).keepText(tag, title, text)
        // The number keeps the intents of two notifications apart
        val open = PendingIntent.getActivity(
            context, tag.hashCode(), Intent(context, MainActivity::class.java).putExtra(ALERT_ID, alertId),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val build = {
            Notification.Builder(context, CHANNEL).setSmallIcon(R.drawable.ic_alert).setColor(context.getColor(R.color.accent))
                .setWhen(time).setShowWhen(true).setContentIntent(open).setAutoCancel(true)
                .setOnlyAlertOnce(isUpdate)
        }
        // On the lock screen, Android shows only the public one if the person has chosen to hide private texts
        val hidden = build().setContentTitle("Alert from your home").build()
        val full = build().setContentTitle(title).setContentText(text).setStyle(Notification.BigTextStyle().bigText(text))
        channel(context).notify(tag, 1, full.setVisibility(Notification.VISIBILITY_PRIVATE).setPublicVersion(hidden).build())
    }

    // Turning on and off. All of these take a while and end with an AlertProblem when something does not work

    fun turnOn(context: Context) = synchronized(changes) {
        if (!canShow(context)) throw AlertProblem("Notifications are not allowed for this app, so alerts cannot be shown.")
        val store = AlertStore(context)
        val wasOn = store.isOn
        talk(context) { talk ->
            waitForHome(talk)
            try {
                renew(context, talk)
            } catch (problem: Exception) {
                // Home must not rely on a phone that alerts have never reached
                if (!wasOn) {
                    runCatching { talk.say("off", JSONObject()) }
                    store.clear()
                }
                throw problem
            }
        }
        planChecks(context)
    }

    fun turnOff(context: Context) = synchronized(changes) {
        talk(context) { talk ->
            waitForHome(talk)
            talk.ask("off", JSONObject(), "saved")
        }
        forget(context)
    }

    private fun forget(context: Context) {
        AlertStore(context).clear()
        context.getSystemService(JobScheduler::class.java).cancel(DAILY_JOB)
        Silence.cancel(context)
    }

    private fun waitForHome(talk: HomeTalk) {
        val home = talk.waitForHome(CONNECT_S) ?: throw AlertProblem(HomeTalk.NO_CONNECTION, isPassing = true)
        if (home.optBoolean("silent")) throw AlertProblem(HomeTalk.HOME_MISSING, isPassing = true)
    }

    /** Home learns with every question that this app understands the offline alarm. */
    private fun askHome(context: Context, talk: HomeTalk): JSONObject =
        talk.ask("ask", JSONObject().put("alarm", true), "info").also { AlertStore(context).hasToldAboutAlarm = true }

    /** Gets a new address from Google, gives it to home, and waits until the first message has arrived there. */
    private fun renew(context: Context, talk: HomeTalk) {
        val info = askHome(context, talk)
        if (!info.getBoolean("wanted")) throw AlertProblem("Alerts go only to admins. This phone is paired with another account.")
        val store = AlertStore(context)
        repeat(2) {
            val token = register(context, info.getString("key"))
            val keys = PushKeys.create()
            store.addKeys(keys)
            val arrived = CountDownLatch(1)
            trying = keys to arrived
            try {
                val address = JSONObject().put("address", PUSH_ADDRESS + token).put("key", keys.publicKey).put("secret", keys.secret)
                if (talk.ask("on", address, "saved").has("refused")) throw AlertProblem("Your home did not accept this phone. Update the server and try again.")
                when (talk.answer("tested", GOOGLE_ANSWERS_S)?.optString("result")) {
                    "accepted" -> {
                        if (!arrived.await(ARRIVES_WITHIN_S, TimeUnit.SECONDS)) throw AlertProblem("The test alert did not arrive on this phone. Try again later.")
                        store.turnedOn(keys)
                        return
                    }
                    // Google gives out an address now and then that it does not accept itself. Another one works
                    "gone" -> Unit
                    else -> throw AlertProblem("Your home could not send the test alert through Google. Try again later.", isPassing = true)
                }
            } finally {
                trying = null
            }
        }
        throw AlertProblem("Google does not accept this phone at the moment. Try again later.")
    }

    private fun register(context: Context, serverKey: String): String {
        val answer = CompletableFuture<Pair<String?, String?>>()
        Handler(Looper.getMainLooper()).post { GoogleMessaging.register(context, serverKey) { token, error -> answer.complete(token to error) } }
        val (token, error) = runCatching { answer.get(15, TimeUnit.SECONDS) }.getOrDefault(null to "no answer")
        return token ?: throw AlertProblem("Google Play services gave this phone no address for alerts ($error).")
    }

    fun <T> talk(context: Context, block: (HomeTalk) -> T): T {
        val home = HomeStore(context)
        val key = home.pairedKey?.let(PhoneKey::load)
        val serverKey = home.key
        val id = home.pairedId
        if (key == null || serverKey == null || id == null) throw AlertProblem("Pair this phone with your home first.")
        val talk = HomeTalk(key, serverKey, id, HomeLine::send)
        val user = HomeLine.User(onMessage = talk::hear)
        HomeLine.enter(context, user)
        try {
            return block(talk)
        } finally {
            HomeLine.leave(user)
        }
    }

    // Noticing that alerts no longer arrive

    /** When the app is opened: tells home what is still missing, and gets a new address if home lost the old one. */
    fun checkNow(context: Context) = synchronized(changes) {
        if (!AlertStore(context).isOn) return@synchronized
        planChecks(context)
        talk(context) { talk ->
            try {
                waitForHome(talk)
                confirmIn(context, talk, 0)
                val info = askHome(context, talk)
                if (!info.getBoolean("wanted")) {
                    forget(context)
                    throw AlertProblem("Alerts are off on this phone, because they go only to admins.")
                }
                if (!info.getBoolean("on")) renew(context, talk)
            } catch (problem: AlertProblem) {
                // The app shows a missing connection already
                if (problem.isRemoved) forget(context)
                if (!problem.isPassing) throw problem
            }
        }
    }

    private fun planChecks(context: Context) {
        Silence.plan(context)
        val jobs = context.getSystemService(JobScheduler::class.java)
        if (jobs.getPendingJob(DAILY_JOB) != null) return
        jobs.schedule(
            JobInfo.Builder(DAILY_JOB, ComponentName(context, AlertJob::class.java))
                .setPeriodic(24 * HOUR_MS).setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build(),
        )
    }

    /** Once a day, also while the app is closed. The phone itself finds out why nothing has arrived. */
    fun dailyCheck(context: Context, isRemoved: Boolean = false) = synchronized(changes) {
        val store = AlertStore(context)
        if (!store.isOn) return@synchronized
        // After an update of the app this may be the first thing that runs
        planChecks(context)
        val isLate = System.currentTimeMillis() - store.heardAt > SILENT_AFTER_MS
        if (!isRemoved && !isLate && store.unconfirmed.isEmpty() && store.hasToldAboutAlarm) return@synchronized
        try {
            talk(context) { talk ->
                // Without internet, the next check tries again
                val home = talk.waitForHome(CONNECT_S) ?: return@talk
                if (home.optBoolean("silent")) {
                    if (isLate) show(context, PROBLEM, "Your home is silent", silentSince(home))
                    return@talk
                }
                confirmIn(context, talk, 0)
                if (isLate) renew(context, talk) else if (!store.hasToldAboutAlarm) askHome(context, talk)
            }
        } catch (problem: AlertProblem) {
            when {
                problem.isRemoved -> {
                    forget(context)
                    show(context, PROBLEM, "No more alerts on this phone", HomeConnection.REMOVED)
                }
                !problem.isPassing -> show(context, PROBLEM, "Alerts no longer reach this phone", problem.message.orEmpty())
            }
        }
    }

    private fun silentSince(home: JSONObject): String {
        if (home.isNull("since")) return "Your home has no connection to the outside."
        val since = DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT).format(Date(home.getLong("since")))
        return "Your home has been silent since $since. It may have no power or no internet."
    }

    /** The state for the app settings. */
    fun describe(context: Context): String {
        val store = AlertStore(context)
        if (!store.isOn) return "Alerts are off on this phone."
        if (!canShow(context)) return "Alerts are on, but notifications are not allowed for this app, so nothing is shown."
        return "Alerts are on. The last message from your home came ${DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT).format(Date(store.heardAt))}."
    }
}

/** Gets the encrypted messages from Google Play services. */
class AlertReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val message = intent.getByteArrayExtra("rawData") ?: return
        val app = context.applicationContext
        val awake = app.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "OnlyGuarder:alert")
        awake.acquire(AWAKE_MS)
        val stillToDo = runCatching { Alerts.receive(app, message) }.onFailure { Log.w("ViewerAlerts", "an alert was not shown", it) }.getOrNull()
        val pending = goAsync()
        val isFinished = AtomicBoolean()
        val finish = {
            if (isFinished.compareAndSet(false, true)) {
                pending.finish()
                if (awake.isHeld) awake.release()
            }
        }
        // Android gives a receiver ten seconds
        Handler(Looper.getMainLooper()).postDelayed(finish, 9_000)
        val left = CountDownLatch(2)
        GoogleMessaging.confirm(app, intent.extras ?: Bundle()) { left.countDown() }
        thread(name = "alert") {
            try {
                stillToDo?.invoke()
            } catch (error: Exception) {
                Log.w("ViewerAlerts", "home was not told: ${error.message}")
            }
            left.countDown()
            left.await(2, TimeUnit.SECONDS)
            finish()
        }
    }

    private companion object {
        const val AWAKE_MS = 12_000L
    }
}

class AlertJob : JobService() {
    override fun onStartJob(job: JobParameters): Boolean {
        thread {
            runCatching { Alerts.dailyCheck(applicationContext) }.onFailure { Log.w("ViewerAlerts", "the daily check failed", it) }
            jobFinished(job, false)
        }
        return true
    }

    override fun onStopJob(job: JobParameters): Boolean = false
}
