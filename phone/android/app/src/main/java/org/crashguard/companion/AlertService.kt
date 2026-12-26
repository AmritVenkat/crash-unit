package org.crashguard.companion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/** One message from the control room, as published by dashboard/notify.py. */
data class Alert(val id: String, val time: Long, val title: String, val text: String, val kind: String, val event: String,
                 val link: String?) {
    fun json(): JSONObject = JSONObject().put("id", id).put("time", time).put("title", title).put("message", text)
        .put("event", "message").put("click", link).put("tags", JSONArray(listOf(kind, "event_$event")))

    companion object {
        /** A line of the ntfy JSON stream. Null for keep-alives and anything that is not a message. */
        fun parse(line: String): Alert? {
            val o = try { JSONObject(line) } catch (e: org.json.JSONException) { return null }
            if (o.optString("event") != "message") return null
            val tags = o.optJSONArray("tags")?.let { a -> List(a.length()) { a.optString(it) } } ?: emptyList()
            val id = o.optString("id")
            return Alert(id, o.optLong("time"), o.optString("title", "CrashGuard"), o.optString("message"),
                listOf("crash", "cancelled", "test").firstOrNull { it in tags } ?: "other",
                tags.firstOrNull { it.startsWith("event_") }?.removePrefix("event_") ?: id,
                o.optString("click").takeIf { it.startsWith("http") })
        }
    }
}

/**
 * Shows a phone notification for every crash alert. It keeps one connection open to the ntfy server and asks for what
 * it missed after a break. Needs no Bluetooth or location, so it also works on a phone that never links to a unit.
 */
class AlertService : Service() {

    companion object {
        const val DEFAULT_SERVER = "https://ntfy.sh"
        private const val CH_WATCH = "watch"
        // Android keeps a channel's Do Not Disturb setting from when it was made, so each state has its own channel.
        private const val CH_CRASH = "crash"
        private const val CH_CRASH_DND = "crash_dnd"
        private const val FRESH_S = 600L        // an alert older than this still notifies, but does not fill the screen
        private const val CH_INFO = "info"
        private const val NOTE_ID = 2
        private const val READ_TIMEOUT_MS = 90_000      // ntfy sends a keep-alive every 45 s
        private val CODE = Regex("[A-Za-z0-9_-]{6,64}")

        @Volatile var running = false
        @Volatile var status = "Off"
        var onChange: (() -> Unit)? = null

        fun validCode(s: String) = CODE.matches(s)
        fun enabled(ctx: Context) = LinkService.prefs(ctx).getBoolean("alerts_on", false)
        fun code(ctx: Context) = LinkService.prefs(ctx).getString("alert_code", "")!!
        fun server(ctx: Context) = LinkService.prefs(ctx).getString("alert_server", DEFAULT_SERVER)!!.trimEnd('/')

        fun start(ctx: Context) {
            LinkService.prefs(ctx).edit().putBoolean("alerts_on", true).apply()
            try {
                ctx.startForegroundService(Intent(ctx, AlertService::class.java))
            } catch (e: IllegalStateException) {     // Android 12+: not allowed from the background. Opening the app starts it.
                status = "Stopped by Android. Open the app to start it again"
            }
        }

        fun stop(ctx: Context) {
            LinkService.prefs(ctx).edit().putBoolean("alerts_on", false).apply()
            ctx.stopService(Intent(ctx, AlertService::class.java))
        }

        fun history(ctx: Context): List<Alert> {
            val a = JSONArray(LinkService.prefs(ctx).getString("alerts", "[]"))
            return List(a.length()) { Alert.parse(a.getString(it)) }.filterNotNull()
        }

        /** Store and show one alert. False if this phone already has it. */
        fun receive(ctx: Context, a: Alert): Boolean {
            val old = history(ctx)
            if (old.any { it.id == a.id }) return false
            val all = JSONArray((listOf(a) + old).take(30).map { it.json().toString() })
            LinkService.prefs(ctx).edit().putString("alerts", all.toString())
                .putLong("alerts_since", maxOf(a.time, LinkService.prefs(ctx).getLong("alerts_since", 0))).apply()
            show(ctx, a)
            changed()
            return true
        }

        private fun changed() { Handler(Looper.getMainLooper()).post { onChange?.invoke(); CrashActivity.current?.refresh() } }

        fun crashChannel(nm: NotificationManager) = if (nm.isNotificationPolicyAccessGranted) CH_CRASH_DND else CH_CRASH

        /** Not a runtime permission: checkSelfPermission always says yes, only this call knows. */
        fun canFillScreen(nm: NotificationManager) = Build.VERSION.SDK_INT < 34 || nm.canUseFullScreenIntent()

        fun channels(ctx: Context) {
            val nm = ctx.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(NotificationChannel(CH_WATCH, "Waiting for alerts", NotificationManager.IMPORTANCE_LOW))
            nm.createNotificationChannel(NotificationChannel(CH_INFO, "Cancelled and test alerts", NotificationManager.IMPORTANCE_HIGH))
            val dnd = nm.isNotificationPolicyAccessGranted
            nm.deleteNotificationChannel(if (dnd) CH_CRASH else CH_CRASH_DND)
            nm.createNotificationChannel(NotificationChannel(crashChannel(nm), "Crash alarm", NotificationManager.IMPORTANCE_HIGH).apply {
                setBypassDnd(dnd)
                setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM),
                    AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build())
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 700, 300, 700, 300, 700)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            })
        }

        /** A cancel uses the same event, so it replaces the crash notification instead of adding one. */
        private fun show(ctx: Context, a: Alert) {
            channels(ctx)
            val nm = ctx.getSystemService(NotificationManager::class.java)
            val app = Intent(ctx, MainActivity::class.java).putExtra("page", "alerts")
            val open = PendingIntent.getActivity(ctx, a.event.hashCode(), app, PendingIntent.FLAG_IMMUTABLE)
            val crash = a.kind == "crash"
            val n = Notification.Builder(ctx, if (crash) crashChannel(nm) else CH_INFO).setSmallIcon(R.drawable.ic_launcher)
                .setContentTitle(a.title).setContentText(a.text).setStyle(Notification.BigTextStyle().bigText(a.text))
                .setWhen(a.time * 1000).setShowWhen(true).setAutoCancel(true).setContentIntent(open)
                .setCategory(if (crash) Notification.CATEGORY_ALARM else Notification.CATEGORY_STATUS)
            if (crash && a.link != null) {
                val view = PendingIntent.getActivity(ctx, a.event.hashCode(), Intent(Intent.ACTION_VIEW, Uri.parse(a.link)), PendingIntent.FLAG_IMMUTABLE)
                n.addAction(Notification.Action.Builder(null, "Location and status", view).build())
            }
            if (crash && canFillScreen(nm) && System.currentTimeMillis() / 1000 - a.time < FRESH_S) {
                val full = Intent(ctx, CrashActivity::class.java).putExtra("event", a.event)
                n.setFullScreenIntent(PendingIntent.getActivity(ctx, a.event.hashCode(), full,
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT), true)
            }
            nm.notify(a.event, 3, n.build())
        }
    }

    private var worker: Thread? = null
    @Volatile private var conn: HttpURLConnection? = null
    @Volatile private var alive = false
    private val wake = Object()

    private val network = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(n: Network) { synchronized(wake) { wake.notifyAll() } }   // do not wait out the pause
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        channels(this)
        try {
            val n = watchNote(if (alive) status else "Connecting")
            if (Build.VERSION.SDK_INT >= 34) startForeground(NOTE_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            else startForeground(NOTE_ID, n)
        } catch (e: IllegalStateException) {     // restarted by Android while the app may not run in the background
            stopSelf()
            return START_NOT_STICKY
        }
        if (!validCode(code(this))) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (!alive) {
            alive = true
            running = true
            getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(network)
            worker = thread(name = "alerts") { listen() }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        if (alive) getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(network)
        alive = false
        running = false
        status = "Off"
        synchronized(wake) { wake.notifyAll() }
        conn?.let { c -> thread { c.disconnect() } }        // closing a socket is network work: not on the main thread
        changed()
        super.onDestroy()
    }

    private fun listen() {
        val p = LinkService.prefs(this)
        if (p.getLong("alerts_since", 0) == 0L) p.edit().putLong("alerts_since", System.currentTimeMillis() / 1000).apply()
        var pause = 2_000L
        while (alive) {
            try {
                val c = URL("${server(this)}/${code(this)}/json?since=${p.getLong("alerts_since", 0)}").openConnection() as HttpURLConnection
                conn = c
                c.connectTimeout = 15_000
                c.readTimeout = READ_TIMEOUT_MS
                if (c.responseCode != 200) throw java.io.IOException("server answered ${c.responseCode}")
                c.inputStream.bufferedReader().use { r ->
                    setStatus("Waiting for crash alerts")
                    pause = 2_000L
                    while (alive) {
                        val line = r.readLine() ?: break
                        Alert.parse(line)?.let { receive(this, it) }
                    }
                }
            } catch (e: Exception) {
                if (alive) setStatus("No connection. Trying again")
            } finally {
                conn?.disconnect()
                conn = null
            }
            if (alive) synchronized(wake) { wake.wait(pause) }
            pause = minOf(pause * 2, 60_000L)
        }
    }

    private fun setStatus(s: String) {
        if (!alive || s == status) return
        status = s
        getSystemService(NotificationManager::class.java).notify(NOTE_ID, watchNote(s))
        changed()
    }

    private fun watchNote(text: String): Notification = Notification.Builder(this, CH_WATCH)
        .setSmallIcon(R.drawable.ic_launcher).setContentTitle("CrashGuard alerts").setContentText(text).setOngoing(true)
        .setContentIntent(PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java).putExtra("page", "alerts"), PendingIntent.FLAG_IMMUTABLE))
        .build()
}

/** Turns alerts back on after a phone restart or an app update. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action in listOf(Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED) && AlertService.enabled(ctx)) AlertService.start(ctx)
    }
}
