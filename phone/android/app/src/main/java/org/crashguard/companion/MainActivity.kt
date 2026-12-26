package org.crashguard.companion

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** Three pages: Alerts (crash notifications), Ride (link the phone to the unit) and Hardware (build the unit). */
class MainActivity : Activity() {

    private lateinit var ui: Ui
    private lateinit var status: TextView
    private lateinit var board: TextView
    private lateinit var log: TextView
    private lateinit var url: EditText
    private lateinit var sms: EditText
    private lateinit var toggle: TextView
    private lateinit var code: EditText
    private lateinit var alerts: AlertsScreen
    private lateinit var smsHelp: View
    private var asked = false
    private lateinit var pages: Map<String, View>
    private lateinit var tabs: Map<String, TextView>

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ui = Ui(this)
        window.statusBarColor = ui.mask
        window.navigationBarColor = ui.mask

        code = field("cg-xxxx-xxxx-xxxx", AlertService.code(this), InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD)   // no autocorrect
        alerts = AlertsScreen(ui, code, label("Alert code", code), ::startAlerts)
        pages = mapOf("alerts" to alerts, "ride" to ride(), "hardware" to HardwareScreen(ui))
        val nav = ui.row().apply { setBackgroundColor(ui.mask) }
        tabs = mapOf("alerts" to "Alerts", "ride" to "Ride", "hardware" to "Hardware").mapValues { (key, name) ->
            ui.button(name, ui.mask, ui.silk) { open(key) }.also { nav.addView(it, LinearLayout.LayoutParams(0, ui.dp(56), 1f)) }
        }
        val frame = FrameLayout(this)
        pages.values.forEach { frame.addView(it, FrameLayout.LayoutParams(-1, -1)) }
        setContentView(ui.col().apply {
            addView(frame, LinearLayout.LayoutParams(-1, 0, 1f))
            addView(nav, LinearLayout.LayoutParams(-1, -2))
        })
        open(LinkService.prefs(this).getString("page", "alerts")!!)
        LinkService.onChange = { refresh() }
        AlertService.onChange = { alerts.refresh() }
        refresh()
        fromLink(intent)
    }

    fun open(key: String) {
        pages.forEach { (k, v) -> v.visibility = if (k == key) View.VISIBLE else View.GONE }
        tabs.forEach { (k, v) -> v.isSelected = k == key; v.setTextColor(if (k == key) ui.gold else ui.silk) }
        LinkService.prefs(this).edit().putString("page", key).apply()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        fromLink(intent)
    }

    override fun onResume() {
        super.onResume()
        // Android may have stopped the service, or the user may have come back from the settings
        if (AlertService.enabled(this) && !AlertService.running) AlertService.start(this)
        // gives the service its location access back if Android had restarted it in the background
        if (LinkService.running && canLink()) startForegroundService(Intent(this, LinkService::class.java))
        AlertService.channels(this)
        refresh()
        alerts.refresh()
    }

    /** A tapped notification, or the dashboard's QR code. The code is only filled in: the user turns alerts on. */
    private fun fromLink(i: Intent?) {
        i?.getStringExtra("page")?.takeIf { it in pages }?.let { open(it) }
        val uri = i?.data?.takeIf { it.scheme == "crashguard" && it.isHierarchical } ?: return
        val c = uri.getQueryParameter("code") ?: return
        if (!AlertService.validCode(c)) return
        if (c != AlertService.code(this)) AlertService.stop(this)
        val server = uri.getQueryParameter("server")?.takeIf { it.startsWith("https://") || it.startsWith("http://") }
        LinkService.prefs(this).edit().putString("alert_server", server ?: AlertService.DEFAULT_SERVER).putLong("alerts_since", 0).apply()
        code.setText(c)
        open("alerts")
        alerts.refresh()
    }

    private fun startAlerts() {
        val c = code.text.toString().trim().lowercase()
        if (!AlertService.validCode(c)) {
            code.error = "Enter the alert code from the dashboard's Phone alerts page"
            code.requestFocus()
            return
        }
        code.error = null
        val p = LinkService.prefs(this)
        if (c != AlertService.code(this)) p.edit().putLong("alerts_since", 0).apply()      // new code: no old alerts
        p.edit().putString("alert_code", c).apply()
        if (android.os.Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 8)
        }
        AlertService.start(this)
    }

    private fun ride(): View {
        val p = LinkService.prefs(this)
        status = ui.title("", 34f, ui.silk)
        status.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        board = ui.body("", ui.silk, 17f, 4)
        toggle = ui.button("", ui.gold, ui.ink) { if (LinkService.running) stopLink() else startLink() }
        log = ui.body("", ui.ink, 15f, 8)
        url = field("http://192.168.1.20:8000", p.getString("url", "")!!, InputType.TYPE_TEXT_VARIATION_URI)
        sms = field("+91", p.getString("sms", "")!!, InputType.TYPE_CLASS_PHONE)

        smsHelp = ui.col().apply {
            addView(ui.title("SMS is not allowed", 22f, top = 20))
            addView(ui.body("Without it, an alert cannot leave this phone when there is no data. Android can block SMS for apps installed from a file. To allow it:\n1. Open App info with the button below.\n2. Tap the three dots at the top right, then Allow restricted settings. If it is not there, skip this step.\n3. Tap Permissions, SMS, Allow.", ui.ink))
            addView(ui.button("Open App info", ui.sheet, ui.ink, ui.line) { openFirst(appInfo()) }, ui.wide(12))
        }

        val page = ui.col()
        page.addView(ui.col(20).apply {
            setBackgroundColor(ui.mask)
            addView(status); addView(board); addView(toggle, ui.wide(20))
        })
        page.addView(ui.col(20).apply {
            addView(ui.button("Call 112", ui.red, 0xFFFFFFFF.toInt()) { openFirst(Intent(Intent.ACTION_DIAL, Uri.parse("tel:112"))) })
            addView(ui.title("Where alerts go", 26f, top = 28))
            addView(ui.body("With the starter kit, this phone gives the unit its location and forwards the alert if Wi-Fi fails. The full unit does this by itself."))
            addView(label("Dashboard address", url)); addView(url)
            addView(label("Control room SMS number", sms)); addView(sms)
            addView(ui.body("Used when there is no data. The SMS goes out from your SIM at your normal rate.", size = 15f, top = 4))
            addView(smsHelp)
            addView(ui.title("What happened", 26f, top = 28)); addView(log)
        })
        return ScrollView(this).apply { setBackgroundColor(ui.silk); addView(page) }
    }

    override fun onDestroy() {
        LinkService.onChange = null
        AlertService.onChange = null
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
        // Android 12+ ignores a request for precise location that does not also ask for approximate
        val l = mutableListOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.SEND_SMS)
        if (android.os.Build.VERSION.SDK_INT >= 31) l += listOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        if (android.os.Build.VERSION.SDK_INT >= 33) l += Manifest.permission.POST_NOTIFICATIONS
        return l.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }.toTypedArray()
    }

    private fun canLink() = LinkService.mayUseBluetooth(this) && LinkService.mayLocate(this)

    private fun startLink() {
        save()
        val missing = needed()
        // SMS and precise location are optional: ask once per visit, then link without them
        if (missing.isNotEmpty() && !(asked && canLink())) {
            asked = true
            requestPermissions(missing, 7)
            return
        }
        startForegroundService(Intent(this, LinkService::class.java))
        refresh()
    }

    private fun stopLink() {
        stopService(Intent(this, LinkService::class.java))
        status.postDelayed({ refresh() }, 300)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, results: IntArray) {
        if (code == 8) return alerts.refresh()
        if (Manifest.permission.SEND_SMS in perms) LinkService.prefs(this).edit().putBoolean("sms_asked", true).apply()
        if (canLink()) startForegroundService(Intent(this, LinkService::class.java))
        else LinkService.note("Bluetooth and location permission are needed to link to the board. Allow them in App info")
        refresh()
    }

    private fun refresh() {
        val on = LinkService.running
        smsHelp.visibility = if (LinkService.prefs(this).getBoolean("sms_asked", false) &&
            checkSelfPermission(Manifest.permission.SEND_SMS) != PackageManager.PERMISSION_GRANTED) View.VISIBLE else View.GONE
        status.text = if (on) LinkService.status else "Not linked"
        board.text = when {
            !on -> "Link the phone before you ride with the starter kit."
            LinkService.status.startsWith("Linked") -> "The unit is ${pretty(LinkService.boardState)}."
            else -> "Keep the unit switched on and within a few metres."
        }
        toggle.text = if (on) "Stop link" else "Link to unit"
        log.text = synchronized(LinkService.log) { LinkService.log.joinToString("\n") }.ifEmpty { "Nothing yet. Links and alerts will be listed here." }
    }

    private fun pretty(s: String) = when (s) {
        "IDLE" -> "watching for a crash"
        "CHECKING" -> "checking a jolt"
        "CANCEL_WINDOW" -> "about to send an alert. Press CANCEL on the unit within 15 seconds if you are safe"
        "ALERT_SENT" -> "sending or has sent an alert"
        "CANCELLED" -> "standing down after CANCEL"
        else -> "connected"
    }

    private fun label(s: String, forField: View) = ui.body(s, ui.ink, 16f, 16).apply {
        forField.id = View.generateViewId(); labelFor = forField.id
    }

    private fun field(hintText: String, value: String, type: Int) = EditText(this).apply {
        hint = hintText
        setText(value)
        inputType = if (type == InputType.TYPE_CLASS_PHONE) type else InputType.TYPE_CLASS_TEXT or type
        textSize = 17f
        minHeight = ui.dp(48)
        setTextColor(ui.ink); setHintTextColor(ui.ink2)
        backgroundTintList = ColorStateList.valueOf(ui.mask)
        setSingleLine()
    }
}
