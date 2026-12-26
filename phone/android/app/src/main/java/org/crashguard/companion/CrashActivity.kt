package org.crashguard.companion

import android.app.Activity
import android.app.KeyguardManager
import android.app.NotificationManager
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.WindowManager
import android.widget.LinearLayout
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Fills the screen when a crash alert arrives on a locked phone. Where Android refuses that, the notification stays. */
class CrashActivity : Activity() {

    companion object { var current: CrashActivity? = null }

    private var event = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT < 27) {       // the manifest's showWhenLocked and turnScreenOn need Android 8.1
            @Suppress("DEPRECATION")
            window.addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON)
        }
        event = intent.getStringExtra("event") ?: ""
        current = this
        refresh()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        event = intent.getStringExtra("event") ?: event
        refresh()
    }

    override fun onDestroy() {
        if (current === this) current = null
        super.onDestroy()
    }

    fun refresh() {
        val all = AlertService.history(this).filter { it.event == event }
        val a = all.firstOrNull { it.kind == "crash" } ?: return finish()
        val off = all.any { it.kind == "cancelled" }
        val ui = Ui(this)
        val back = if (off) ui.mask else ui.red
        val white = 0xFFFFFFFF.toInt()
        window.statusBarColor = back
        window.navigationBarColor = back
        setContentView(ui.col(24).apply {
            setBackgroundColor(back)
            gravity = Gravity.CENTER_VERTICAL
            addView(ui.title(if (off) "Crash alert cancelled" else a.title, 44f, white))
            addView(ui.body(SimpleDateFormat("d MMM, HH:mm:ss", Locale.getDefault()).format(Date(a.time * 1000)), white, 18f, 8))
            addView(ui.body(if (off) "The control room marked this alert as a false alarm." else a.text, white, 20f, 16))
            if (!off && a.link != null) addView(ui.button("Location and status", white, ui.ink) { openLink(a.link) }, ui.wide(32))
            addView(ui.button(if (off) "Close" else "Silence and close", back, white, white) { silence() },
                LinearLayout.LayoutParams(-1, -2).apply { topMargin = ui.dp(if (off || a.link == null) 32 else 12) })
        })
    }

    private fun silence() {
        getSystemService(NotificationManager::class.java).cancel(event, 3)
        finish()
    }

    private fun openLink(link: String) {
        getSystemService(KeyguardManager::class.java).requestDismissKeyguard(this, null)
        openFirst(Intent(Intent.ACTION_VIEW, Uri.parse(link)))
        silence()
    }
}
