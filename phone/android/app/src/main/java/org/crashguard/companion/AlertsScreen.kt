package org.crashguard.companion

import android.content.Intent
import android.net.Uri
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.concurrent.thread

/** Alerts page: turn phone notifications for crashes on, check that they work, and see past ones. */
class AlertsScreen(private val ui: Ui, private val code: EditText, codeLabel: View, private val turnOn: () -> Unit) : ScrollView(ui.ctx) {

    private val status = ui.title("", 34f, ui.silk).apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
    private val detail = ui.body("", ui.silk, 17f, 4)
    private val toggle = ui.button("", ui.gold, ui.ink) { if (AlertService.enabled(ctx())) AlertService.stop(ctx()) else turnOn(); refresh() }
    private val test = ui.button("Send a test alert", ui.sheet, ui.ink, ui.line) { sendTest() }
    private val testResult = ui.body("", ui.ink, 16f, 8).apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
    private val checks = ui.col()
    private val list = ui.col()

    init {
        setBackgroundColor(ui.silk)
        addView(ui.col().apply {
            addView(ui.col(20).apply {
                setBackgroundColor(ui.mask)
                addView(status); addView(detail); addView(toggle, ui.wide(20))
            })
            addView(ui.col(20).apply {
                addView(codeLabel); addView(code)
                addView(ui.body("Find the code on the dashboard under Phone alerts, or scan the QR code there with your camera.", size = 15f, top = 4))
                addView(test, ui.wide(20)); addView(testResult)
                addView(checks)
                addView(ui.title("Alerts on this phone", 26f, top = 28)); addView(list)
            })
        })
        refresh()
    }

    private fun ctx() = ui.ctx

    fun refresh() {
        val on = AlertService.enabled(ctx())
        val problems = ringProblems(ctx())
        val blocked = problems.any { it.key == "notifications" }
        status.text = if (!on) "Alerts are off" else if (blocked) "Notifications are blocked" else "Alerts are on"
        detail.text = when {
            !on -> "Turn on alerts to make this phone ring when a unit reports a crash."
            blocked -> "This phone stays silent until you allow them below."
            else -> "${if (AlertService.running) AlertService.status else "Starting"}. You can close the app."
        }
        toggle.text = if (on) "Turn off alerts" else "Turn on alerts"
        test.visibility = if (on) View.VISIBLE else View.GONE
        testResult.visibility = test.visibility

        checks.removeAllViews()
        if (on) {
            checks.addView(ui.title("Make sure it rings", 26f, top = 28))
            if (problems.isEmpty()) checks.addView(ui.body("Nothing on this phone is set to silence a crash alert.", top = 4))
            problems.forEach { p ->
                checks.addView(ui.body(p.text, ui.ink, top = 12))
                checks.addView(ui.button(p.button, ui.sheet, ui.ink, ui.line) { p.fix(ctx()) }, ui.wide(8))
            }
        }

        list.removeAllViews()
        val all = AlertService.history(ctx())
        if (all.isEmpty()) list.addView(ui.body("None yet.", top = 8))
        val cancelled = all.filter { it.kind == "cancelled" }.map { it.event }.toSet()
        all.filter { it.kind != "cancelled" || all.none { o -> o.kind == "crash" && o.event == it.event } }.forEach { a ->
            val live = a.kind == "crash" && a.event !in cancelled
            list.addView(ui.col().apply {
                setPadding(0, ui.dp(12), 0, ui.dp(12))
                addView(ui.title(a.title + if (a.kind == "crash" && !live) " (cancelled)" else "", 20f, if (live) ui.red else ui.ink))
                addView(ui.body(SimpleDateFormat("d MMM, HH:mm:ss", Locale.getDefault()).format(Date(a.time * 1000)), size = 15f))
                if (live && a.link != null) addView(ui.button("Location and status", ui.sheet, ui.ink, ui.line) {
                    ctx().openFirst(Intent(Intent.ACTION_VIEW, Uri.parse(a.link)))
                }, ui.wide(8))
            })
            list.addView(View(ctx()).apply { setBackgroundColor(ui.line) }, LinearLayout.LayoutParams(-1, ui.dp(1)))
        }
    }

    /** Goes out to the server and back, so it proves the whole path a real alert takes to this phone. */
    private fun sendTest() {
        testResult.text = "Sending."
        val url = AlertService.server(ctx())
        val body = org.json.JSONObject().put("topic", AlertService.code(ctx())).put("title", "Test alert")
            .put("message", "Crash alerts reach this phone.").put("priority", 4)
            .put("tags", org.json.JSONArray(listOf("test", "event_test-${System.currentTimeMillis()}"))).toString()
        thread {
            val said = try {
                val c = URL("$url/").openConnection() as HttpURLConnection
                c.requestMethod = "POST"; c.connectTimeout = 10_000; c.readTimeout = 10_000; c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.outputStream.use { it.write(body.toByteArray()) }
                val ok = c.responseCode == 200
                c.disconnect()
                if (ok) "Sent. A notification should appear within a few seconds." else "The server refused it (${c.responseCode})."
            } catch (e: java.io.IOException) {
                "Not sent. Check this phone's internet connection."
            }
            post { testResult.text = said }
        }
    }
}
