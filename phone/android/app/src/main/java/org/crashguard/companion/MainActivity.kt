package org.crashguard.companion

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** One screen: where alerts go, start/stop the link, what the board is doing, what happened. */
class MainActivity : Activity() {

    private val ink = Color.parseColor("#121212")
    private val ink2 = Color.parseColor("#55595e")
    private val red = Color.parseColor("#C8102E")
    private val okGreen = Color.parseColor("#0B6E3D")

    private lateinit var status: TextView
    private lateinit var board: TextView
    private lateinit var log: TextView
    private lateinit var url: EditText
    private lateinit var sms: EditText
    private lateinit var toggle: Button

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.WHITE
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
        val p = LinkService.prefs(this)

        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(28), dp(20), dp(28))
            setBackgroundColor(Color.WHITE)
        }
        col.addView(text("CrashGuard", 28f, ink, bold = true))
        col.addView(text("Keeps your phone linked to the crash unit on your vehicle. The phone gives the unit its " +
            "position and sends the alert if the unit detects a crash.", 15f, ink2, top = 6))

        status = text("Stopped", 20f, ink, bold = true, top = 24)
        board = text("Board: –", 15f, ink2, top = 4)
        col.addView(status)
        col.addView(board)

        toggle = Button(this).apply {
            textSize = 18f
            isAllCaps = false
            setTextColor(Color.WHITE)
            background = round(red)
            setPadding(0, dp(14), 0, dp(14))
            setOnClickListener { if (LinkService.running) stopLink() else startLink() }
        }
        col.addView(toggle, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(16) })

        col.addView(text("Where alerts go", 18f, ink, bold = true, top = 32))
        url = field("Dashboard address, e.g. http://192.168.1.20:8000", p.getString("url", "")!!, InputType.TYPE_TEXT_VARIATION_URI)
        sms = field("Control room SMS number (used when there is no data)", p.getString("sms", "")!!, InputType.TYPE_CLASS_PHONE)
        col.addView(label("Dashboard address"))
        col.addView(url)
        col.addView(label("SMS number"))
        col.addView(sms)
        col.addView(text("SMS goes out from your own SIM and may cost a normal text message.", 13f, ink2, top = 6))

        col.addView(text("What happened", 18f, ink, bold = true, top = 32))
        log = text("", 14f, ink2, top = 8).apply { typeface = Typeface.MONOSPACE }
        col.addView(log)

        setContentView(ScrollView(this).apply { addView(col); setBackgroundColor(Color.WHITE) })
        LinkService.onChange = { refresh() }
        refresh()
    }

    override fun onDestroy() {
        LinkService.onChange = null
        super.onDestroy()
    }

    override fun onPause() {
        save()
        super.onPause()
    }

    private fun save() {
        LinkService.prefs(this).edit()
            .putString("url", url.text.toString().trim())
            .putString("sms", sms.text.toString().trim()).apply()
    }

    private fun needed(): Array<String> {
        val l = mutableListOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.SEND_SMS)
        if (Build.VERSION.SDK_INT >= 31) l += listOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        if (Build.VERSION.SDK_INT >= 33) l += Manifest.permission.POST_NOTIFICATIONS
        return l.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }.toTypedArray()
    }

    private fun startLink() {
        save()
        val missing = needed()
        if (missing.isNotEmpty()) {
            requestPermissions(missing, 7)
            return
        }
        startForegroundService(Intent(this, LinkService::class.java))
        refresh()
    }

    private fun stopLink() {
        startService(Intent(this, LinkService::class.java).setAction("stop"))
        status.postDelayed({ refresh() }, 300)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, results: IntArray) {
        val essential = perms.indices.filter { perms[it] != Manifest.permission.SEND_SMS && perms[it] != Manifest.permission.POST_NOTIFICATIONS }
        if (essential.all { results[it] == PackageManager.PERMISSION_GRANTED }) {
            startForegroundService(Intent(this, LinkService::class.java))
        } else {
            LinkService.note("Bluetooth and location permission are needed to link to the board")
        }
        refresh()
    }

    private fun refresh() {
        val on = LinkService.running
        status.text = LinkService.status
        status.setTextColor(if (LinkService.status.startsWith("Linked")) okGreen else ink)
        board.text = "Board: ${LinkService.boardName ?: "not found yet"}, state ${pretty(LinkService.boardState)}"
        toggle.text = if (on) "Stop linking" else "Start linking"
        toggle.background = round(if (on) ink else red)
        log.text = synchronized(LinkService.log) { LinkService.log.joinToString("\n") }.ifEmpty { "Nothing yet." }
    }

    private fun pretty(s: String) = when (s) {
        "IDLE" -> "riding"
        "CHECKING" -> "checking a jolt"
        "CANCEL_WINDOW" -> "crash suspected: 15 s to cancel"
        "ALERT_SENT" -> "alert sent"
        "CANCELLED" -> "cancelled by rider"
        else -> s
    }

    private fun text(s: String, size: Float, color: Int, bold: Boolean = false, top: Int = 0) = TextView(this).apply {
        text = s
        textSize = size
        setTextColor(color)
        if (bold) setTypeface(typeface, Typeface.BOLD)
        setPadding(0, dp(top), 0, 0)
    }

    private fun label(s: String) = text(s, 14f, ink, top = 14)

    private fun field(hintText: String, value: String, type: Int) = EditText(this).apply {
        hint = hintText
        setText(value)
        inputType = InputType.TYPE_CLASS_TEXT or type
        if (type == InputType.TYPE_CLASS_PHONE) inputType = type
        textSize = 16f
        setTextColor(ink)
        setSingleLine()
        gravity = Gravity.CENTER_VERTICAL
    }

    private fun round(c: Int) = GradientDrawable().apply { setColor(c); cornerRadius = dp(12).toFloat() }
}
