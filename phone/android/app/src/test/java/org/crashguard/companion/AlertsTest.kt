package org.crashguard.companion

import android.app.Notification
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.TextView
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.annotation.Implementation
import org.robolectric.annotation.Implements
import org.robolectric.shadows.ShadowNotificationManager
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.concurrent.thread

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w360dp-h740dp-xhdpi")
class AlertsTest {
    private val ctx: Context get() = RuntimeEnvironment.getApplication()
    private val notes get() = shadowOf(ctx.getSystemService(NotificationManager::class.java))

    private fun line(id: String, kind: String, event: String = "ab12cd34", title: String = "Crash: SEVERE", time: Long = 1_800_000_000) =
        """{"id":"$id","time":$time,"event":"message","topic":"t","title":"$title","message":"m","click":"https://cg.example/track/$event?k=1","tags":["$kind","event_$event"]}"""

    /** A test's screen is never destroyed, so it would go on listening during the next test. */
    @org.junit.Before fun forgetOldScreens() { AlertService.onChange = null; LinkService.onChange = null; CrashActivity.current = null }

    @Test fun readsOnlyMessages() {
        assertNull(Alert.parse("""{"id":"x","time":1,"event":"keepalive","topic":"t"}"""))
        assertNull(Alert.parse("<html>"))
        val a = Alert.parse(line("m1", "crash"))!!
        assertEquals(listOf("crash", "ab12cd34", "https://cg.example/track/ab12cd34?k=1"), listOf(a.kind, a.event, a.link))
        assertEquals(a, Alert.parse(a.json().toString()))
    }

    @Test fun crashRingsOnceAndCancelReplacesIt() {
        assertTrue(AlertService.receive(ctx, Alert.parse(line("m1", "crash"))!!))
        assertFalse(AlertService.receive(ctx, Alert.parse(line("m1", "crash"))!!))        // sent again after a reconnect
        assertEquals(1, notes.size())
        val n = notes.getNotification("ab12cd34", 3)
        assertEquals("Crash: SEVERE", n.extras.getString(Notification.EXTRA_TITLE))
        val ch = ctx.getSystemService(NotificationManager::class.java).getNotificationChannel(n.channelId)
        assertEquals(NotificationManager.IMPORTANCE_HIGH, ch.importance)
        AlertService.receive(ctx, Alert.parse(line("m2", "cancelled", title = "Crash alert cancelled"))!!)
        assertEquals(1, notes.size())
        assertEquals("Crash alert cancelled", notes.getNotification("ab12cd34", 3).extras.getString(Notification.EXTRA_TITLE))
    }

    /** The real service against a local server that speaks ntfy's stream format and drops the first connection. */
    @Test fun serviceNotifiesAndReconnects() {
        val asked = CopyOnWriteArrayList<String>()
        val srv = ServerSocket(0, 5, InetAddress.getByName("127.0.0.1"))
        thread(isDaemon = true) {
            while (!srv.isClosed) {
                val s = try { srv.accept() } catch (e: java.io.IOException) { break }
                val r = s.getInputStream().bufferedReader()
                asked += r.readLine().split(" ")[1]
                while (r.readLine().isNotEmpty()) Unit
                val first = asked.size == 1
                val msg = if (first) line("m1", "crash", "one") else line("m2", "crash", "two", time = 1_800_000_050)
                s.getOutputStream().write("HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n$msg\n".toByteArray())
                if (first) s.close()                                                   // later connections stay open
            }
        }
        LinkService.prefs(ctx).edit().putString("alert_server", "http://127.0.0.1:${srv.localPort}").putString("alert_code", "cg-test-code").apply()
        val svc = Robolectric.buildService(AlertService::class.java).create().startCommand(0, 1)
        try {
            val end = System.currentTimeMillis() + 15_000
            while (System.currentTimeMillis() < end && notes.getNotification("two", 3) == null) Thread.sleep(50)
            assertEquals(listOf("two", "one"), AlertService.history(ctx).map { it.event })
            assertTrue(notes.getNotification("one", 3) != null && notes.getNotification("two", 3) != null)
            assertTrue(asked[0].startsWith("/cg-test-code/json?since="))
            assertEquals("/cg-test-code/json?since=1800000000", asked[1])                 // asks for what it missed
        } finally {
            svc.destroy()
            srv.close()
        }
    }

    @Test fun qrCodeFillsTheCodeButDoesNotTurnAlertsOn() {
        val i = Intent(Intent.ACTION_VIEW, Uri.parse("crashguard://alerts?code=cg-abcd-efgh-jkmn&server=https%3A%2F%2Fntfy.sh"))
        val a = Robolectric.buildActivity(MainActivity::class.java, i).setup().get()
        assertTrue(views(a.findViewById(android.R.id.content)).any { it is EditText && it.text.toString() == "cg-abcd-efgh-jkmn" })
        assertFalse(AlertService.enabled(ctx))
    }

    @Test fun turningOnNeedsACode() {
        val a = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        val all = views(a.findViewById(android.R.id.content))
        val on = all.first { it is TextView && it.text.toString() == "Turn on alerts" }
        on.performClick()
        assertFalse(AlertService.enabled(ctx))
        (all.first { it is EditText && it.hint.toString().startsWith("cg-") } as EditText).setText("cg-abcd-efgh-jkmn")
        on.performClick()
        assertTrue(AlertService.enabled(ctx))
        assertEquals(AlertService::class.java.name, shadowOf(a).nextStartedService.component!!.className)
    }

    @Config(shadows = [FullScreenShadow::class])
    @Test fun crashFillsTheLockedScreenAndCancelUpdatesIt() {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        FullScreenShadow.allowed = false
        AlertService.receive(ctx, Alert.parse(line("m9", "crash", "denied"))!!)
        assertNull(notes.getNotification("denied", 3).fullScreenIntent)                  // still a normal notification
        assertTrue(ringProblems(ctx).any { it.key == "screen" })
        FullScreenShadow.allowed = true
        AlertService.receive(ctx, Alert.parse(line("m1", "crash"))!!)
        assertEquals(CrashActivity::class.java.name,
            shadowOf(notes.getNotification("ab12cd34", 3).fullScreenIntent).savedIntent.component!!.className)
        assertFalse(ringProblems(ctx).any { it.key == "screen" })
        AlertService.receive(ctx, Alert.parse(line("m0", "crash", "old", time = 1_000_000_000))!!)
        assertNull(notes.getNotification("old", 3).fullScreenIntent)                     // fetched long after the crash
        val c = Robolectric.buildActivity(CrashActivity::class.java, Intent().putExtra("event", "ab12cd34")).setup().get()
        Shots.save(c.findViewById(android.R.id.content), "crash_full")
        AlertService.receive(ctx, Alert.parse(line("m2", "cancelled"))!!)
        shadowOf(android.os.Looper.getMainLooper()).idle()
        assertTrue(views(c.findViewById(android.R.id.content)).any { it is TextView && it.text.toString() == "Crash alert cancelled" })
    }

    @Test fun doNotDisturbAccessMovesTheAlarmToAChannelThatBypassesIt() {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        AlertService.channels(ctx)
        assertFalse(nm.getNotificationChannel(AlertService.crashChannel(nm)).canBypassDnd())
        assertTrue(ringProblems(ctx).any { it.key == "dnd" })
        notes.setNotificationPolicyAccessGranted(true)
        AlertService.channels(ctx)
        assertTrue(nm.getNotificationChannel(AlertService.crashChannel(nm)).canBypassDnd())
        assertNull(nm.getNotificationChannel("crash"))
        assertFalse(ringProblems(ctx).any { it.key == "dnd" })
        nm.setInterruptionFilter(NotificationManager.INTERRUPTION_FILTER_NONE)
        assertTrue(ringProblems(ctx).any { it.key == "silence" })
    }

    @Test fun drawAlerts() {
        val a = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        val root = a.findViewById<ViewGroup>(android.R.id.content)
        Shots.save(root, "alerts_off")
        LinkService.prefs(ctx).edit().putBoolean("alerts_on", true).putString("alert_code", "cg-abcd-efgh-jkmn").apply()
        AlertService.receive(ctx, Alert.parse(line("m1", "crash", "one", "Crash: MODERATE"))!!)
        AlertService.receive(ctx, Alert.parse(line("m2", "cancelled", "one", "Crash alert cancelled"))!!)
        AlertService.receive(ctx, Alert.parse(line("m3", "crash", "two", "SIMULATED crash: SEVERE"))!!)
        val screen = views(root).first { it is AlertsScreen } as AlertsScreen
        screen.refresh()
        assertTrue(views(screen).any { it is TextView && it.text.toString() == "Make sure it rings" })
        Shots.save(screen.getChildAt(0), "alerts_on", tall = true)
    }

    private fun views(v: View): List<View> = listOf(v) + if (v is ViewGroup) (0 until v.childCount).flatMap { views(v.getChildAt(it)) } else emptyList()
}

/** Robolectric cannot switch the full-screen right, so the test does. */
@Implements(NotificationManager::class)
class FullScreenShadow : ShadowNotificationManager() {
    companion object { var allowed = false }

    @Implementation fun canUseFullScreenIntent() = allowed
}

object Shots {
    fun save(v: View, name: String, tall: Boolean = false) {
        val w = 720
        v.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY), if (tall) 0 else View.MeasureSpec.makeMeasureSpec(1480, View.MeasureSpec.EXACTLY))
        v.layout(0, 0, w, v.measuredHeight)
        val bmp = android.graphics.Bitmap.createBitmap(w, v.measuredHeight, android.graphics.Bitmap.Config.ARGB_8888)
        android.graphics.Canvas(bmp).apply { drawColor(0xFFEEF2EA.toInt()) }.let { v.draw(it) }
        java.io.File("build/screens").apply { mkdirs() }.resolve("$name.png").outputStream().use { bmp.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
    }
}
