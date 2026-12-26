package org.crashguard.companion

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.ParcelUuid
import android.os.SystemClock
import android.telephony.SmsManager
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.Executors

/**
 * Keeps the phone linked to the CrashGuard board over Bluetooth LE (Nordic UART Service, text lines).
 *
 * board -> phone  S,<state>,<boot>,<pending>     A,<CS1 SMS text>
 * phone -> board  P,<epoch>,<lat>,<lon>,<acc_m>,<speed_kmh>     K,<event_id>
 *
 * The phone supplies what the starter board lacks (position, speed, real time) and delivers alerts:
 * the CS1 text goes to the dashboard's /api/sms over mobile data, and as a real SMS when that fails.
 */
@SuppressLint("MissingPermission")   // MainActivity asks for every permission before starting this service
class LinkService : Service() {

    companion object {
        val NUS: UUID = UUID.fromString("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
        val RX: UUID = UUID.fromString("6e400002-b5a3-f393-e0a9-e50e24dcca9e")   // phone writes
        val TX: UUID = UUID.fromString("6e400003-b5a3-f393-e0a9-e50e24dcca9e")   // board notifies
        val CCCD: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
        const val NAME_PREFIX = "CrashGuard-"
        private const val CH_LINK = "link"
        private const val CH_ALERT = "alert"
        private const val NOTE_ID = 1
        private const val SCAN_GAP_MS = 7_000L         // Android blocks an app that starts over 5 scans in 30 s

        private fun has(ctx: Context, p: String) = ctx.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED
        fun mayLocate(ctx: Context) = has(ctx, Manifest.permission.ACCESS_FINE_LOCATION) ||
            (Build.VERSION.SDK_INT >= 31 && has(ctx, Manifest.permission.ACCESS_COARSE_LOCATION))
        fun mayUseBluetooth(ctx: Context) = Build.VERSION.SDK_INT < 31 ||
            (has(ctx, Manifest.permission.BLUETOOTH_SCAN) && has(ctx, Manifest.permission.BLUETOOTH_CONNECT))

        @Volatile var running = false
        @Volatile var status = "Stopped"
        @Volatile var boardState = "–"
        @Volatile var boardName: String? = null
        val log = ArrayDeque<String>()
        var onChange: (() -> Unit)? = null

        fun note(text: String) {
            val t = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
            synchronized(log) {
                log.addFirst("$t  $text")
                while (log.size > 60) log.removeLast()
            }
            Handler(Looper.getMainLooper()).post { onChange?.invoke() }
        }

        fun prefs(ctx: Context) = ctx.getSharedPreferences("crashguard", Context.MODE_PRIVATE)
    }

    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var gatt: BluetoothGatt? = null
    private var rx: BluetoothGattCharacteristic? = null
    private var mtu = 23
    private val queue = ArrayDeque<ByteArray>()
    private var writing = false
    private val inbox = StringBuilder()
    private var lastFix: Location? = null
    private val delivered = mutableSetOf<String>()
    private val inFlight = mutableSetOf<String>()
    private var scanning = false
    private var lastScan = 0L
    private var board: BluetoothDevice? = null      // the unit this ride is linked to
    private var failures = 0
    private var located = false
    private val retry = Runnable { attempt() }

    private val btState = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, i: Intent) {
            when (i.getIntExtra(BluetoothAdapter.EXTRA_STATE, -1)) {
                BluetoothAdapter.STATE_ON -> { failures = 0; attempt() }
                BluetoothAdapter.STATE_TURNING_OFF, BluetoothAdapter.STATE_OFF -> {
                    main.removeCallbacks(retry)
                    scanning = false                 // the system has already stopped the scan
                    drop()
                    setStatus("Bluetooth is off")
                }
            }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        channels()
        if (!mayUseBluetooth(this) || !goForeground(linkNote(if (running) status else "Looking for the board"))) {
            note("Android stopped the link. Open the app and link again")
            stopSelf()
            return START_NOT_STICKY
        }
        if (!running) {
            running = true
            registerReceiver(btState, IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED))
            attempt()
            main.postDelayed(fixPump, 2000)
        }
        startLocation()
        return START_STICKY
    }

    override fun onDestroy() {
        if (running) unregisterReceiver(btState)
        running = false
        main.removeCallbacksAndMessages(null)
        stopScan()
        (getSystemService(LOCATION_SERVICE) as LocationManager).removeUpdates(locListener)
        drop()
        setStatus("Stopped")
        io.shutdown()
        super.onDestroy()
    }

    /**
     * Android 14 refuses the location type when it restarts this service in the background. The Bluetooth link still
     * works then; the position comes back when the app is opened (MainActivity starts the service again).
     */
    private fun goForeground(n: Notification): Boolean {
        if (Build.VERSION.SDK_INT < 29) { startForeground(NOTE_ID, n); return true }
        val ble = ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
        val types = if (mayLocate(this)) listOf(ble or ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION, ble) else listOf(ble)
        return types.any {
            try { startForeground(NOTE_ID, n, it); true }
            catch (e: SecurityException) { false } catch (e: IllegalStateException) { false }
        }
    }

    // ------------------------------------------------------------------ notifications
    private fun channels() {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_LINK, "Board link", NotificationManager.IMPORTANCE_LOW))
        nm.createNotificationChannel(NotificationChannel(CH_ALERT, "Crash alerts", NotificationManager.IMPORTANCE_HIGH))
    }

    private fun openApp(): PendingIntent = PendingIntent.getActivity(this, 0,
        Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)

    private fun linkNote(text: String): Notification = Notification.Builder(this, CH_LINK)
        .setSmallIcon(R.drawable.ic_launcher).setContentTitle("CrashGuard").setContentText(text)
        .setOngoing(true).setContentIntent(openApp()).build()

    private fun setStatus(s: String) {
        status = s
        if (running) getSystemService(NotificationManager::class.java).notify(NOTE_ID, linkNote(s))
        main.post { onChange?.invoke() }
    }

    private fun alertNote(title: String, text: String) {
        val n = Notification.Builder(this, CH_ALERT).setSmallIcon(R.drawable.ic_launcher)
            .setContentTitle(title).setContentText(text).setStyle(Notification.BigTextStyle().bigText(text))
            .setContentIntent(openApp()).setAutoCancel(true).build()
        getSystemService(NotificationManager::class.java).notify(System.currentTimeMillis().toInt(), n)
    }

    // ------------------------------------------------------------------ location
    private val locListener = LocationListener { loc ->
        val cur = lastFix
        if (cur == null || loc.time >= cur.time) lastFix = loc
    }

    private fun startLocation() {
        if (located || !mayLocate(this)) return
        located = true
        val lm = getSystemService(LOCATION_SERVICE) as LocationManager
        for (p in listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)) {
            if (p in lm.allProviders) lm.requestLocationUpdates(p, 2000L, 0f, locListener, Looper.getMainLooper())
        }
    }

    /** Every 2 s: send position, speed and time to the board while linked. */
    private val fixPump = object : Runnable {
        override fun run() {
            val loc = lastFix
            if (rx != null && loc != null && System.currentTimeMillis() - loc.time < 10_000) {
                val speed = if (loc.hasSpeed()) loc.speed * 3.6 else -1.0
                send(String.format(Locale.US, "P,%d,%.6f,%.6f,%.0f,%.1f\n", System.currentTimeMillis() / 1000,
                    loc.latitude, loc.longitude, loc.accuracy, speed))
            }
            if (running) main.postDelayed(this, 2000)
        }
    }

    // ------------------------------------------------------------------ Bluetooth
    private val scanCb = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            val name = result.scanRecord?.deviceName ?: result.device.name
            val hasNus = result.scanRecord?.serviceUuids?.contains(ParcelUuid(NUS)) == true
            if ((name != null && name.startsWith(NAME_PREFIX)) || (hasNus && name != null && name.contains("CrashGuard"))) {
                stopScan()
                boardName = name
                connect(result.device)
            }
        }

        override fun onScanFailed(errorCode: Int) {
            scanning = false
            setStatus("Bluetooth scan failed ($errorCode). Retrying")
            later()
        }
    }

    /** Try to reach the unit now: the one this ride is linked to, or else look for one. */
    private fun attempt() {
        main.removeCallbacks(retry)
        if (!running) return
        val bt = (getSystemService(BLUETOOTH_SERVICE) as BluetoothManager).adapter
        if (bt == null || !bt.isEnabled) return setStatus("Bluetooth is off")      // btState calls again when it is on
        val d = board
        // Quick tries first. After 3 failures let the phone wait for the unit: no time limit and little battery.
        if (d != null) connect(d, waiting = failures >= 3) else scan(bt)
    }

    private fun later() {
        main.removeCallbacks(retry)
        if (running) main.postDelayed(retry, minOf(2_000L shl minOf(failures, 5), 60_000L))
    }

    private fun scan(bt: BluetoothAdapter) {
        if (scanning) return
        val wait = lastScan + SCAN_GAP_MS - SystemClock.elapsedRealtime()
        if (lastScan != 0L && wait > 0) {
            main.postDelayed(retry, wait)
            return
        }
        val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
        // Android stops a scan without a filter when the screen turns off. The unit advertises this service.
        val filter = ScanFilter.Builder().setServiceUuid(ParcelUuid(NUS)).build()
        lastScan = SystemClock.elapsedRealtime()
        bt.bluetoothLeScanner?.startScan(listOf(filter), settings, scanCb) ?: return later()
        scanning = true
        setStatus("Looking for the board")
    }

    private fun stopScan() {
        if (!scanning) return
        scanning = false
        (getSystemService(BLUETOOTH_SERVICE) as BluetoothManager).adapter?.bluetoothLeScanner?.stopScan(scanCb)
    }

    private fun connect(d: BluetoothDevice, waiting: Boolean = false) {
        drop()
        board = d
        setStatus(if (waiting) "Board out of reach. Waiting for it" else "Connecting to ${boardName ?: d.address}")
        gatt = d.connectGatt(this, waiting, gattCb, BluetoothDevice.TRANSPORT_LE)
        if (gatt == null) { failures++; later() }
    }

    /** Every old connection must be closed: Android has few slots, and a leaked one blocks the next connect. */
    private fun drop() {
        rx = null
        gatt?.close()
        gatt = null
        synchronized(queue) { queue.clear(); writing = false }
        synchronized(inbox) { inbox.setLength(0) }
    }

    private fun relink() {
        drop()
        failures++
        if (running) {
            setStatus("Board out of reach. Trying again")
            later()
        }
    }

    private val gattCb = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, st: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                if (!g.requestMtu(247)) g.discoverServices()
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                main.post {
                    if (g !== gatt) return@post              // a late message from a connection already closed
                    note("Board disconnected (code $st)")
                    relink()
                }
            }
        }

        override fun onMtuChanged(g: BluetoothGatt, m: Int, st: Int) {
            mtu = if (st == BluetoothGatt.GATT_SUCCESS) m else 23
            g.discoverServices()
        }

        override fun onServicesDiscovered(g: BluetoothGatt, st: Int) {
            val svc = g.getService(NUS)
            val tx = svc?.getCharacteristic(TX)
            rx = svc?.getCharacteristic(RX)
            if (tx == null || rx == null) {
                note("This device has no CrashGuard service")
                g.disconnect()
                return
            }
            main.post { failures = 0 }
            synchronized(queue) { writing = true }           // one GATT operation at a time: hold back position lines
            g.setCharacteristicNotification(tx, true)
            val d = tx.getDescriptor(CCCD)
            if (Build.VERSION.SDK_INT >= 33) {
                g.writeDescriptor(d, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
            } else {
                @Suppress("DEPRECATION")
                d.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                @Suppress("DEPRECATION")
                g.writeDescriptor(d)
            }
            note("Linked to ${boardName ?: "board"}")
            setStatus("Linked to ${boardName ?: "board"}")
        }

        override fun onDescriptorWrite(g: BluetoothGatt, d: BluetoothGattDescriptor, st: Int) {
            synchronized(queue) { writing = false }
            pump()
        }

        override fun onCharacteristicWrite(g: BluetoothGatt, c: BluetoothGattCharacteristic, st: Int) {
            synchronized(queue) { writing = false }
            pump()
        }

        @Deprecated("Android 12 and older")
        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
            @Suppress("DEPRECATION")
            received(c.value ?: return)
        }

        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray) {
            received(value)
        }
    }

    /** Queue text for the board, split to the link's packet size. BLE allows one write in flight. */
    private fun send(text: String) {
        if (rx == null) return
        val bytes = text.toByteArray(Charsets.US_ASCII)
        val size = (mtu - 3).coerceAtLeast(20)
        synchronized(queue) {
            var i = 0
            while (i < bytes.size) {
                queue.addLast(bytes.copyOfRange(i, minOf(bytes.size, i + size)))
                i += size
            }
        }
        pump()
    }

    private fun pump() {
        val g = gatt ?: return
        val c = rx ?: return
        val chunk: ByteArray
        synchronized(queue) {
            if (writing || queue.isEmpty()) return
            chunk = queue.removeFirst()
            writing = true
        }
        val ok = if (Build.VERSION.SDK_INT >= 33) {
            g.writeCharacteristic(c, chunk, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT) == android.bluetooth.BluetoothStatusCodes.SUCCESS
        } else {
            @Suppress("DEPRECATION")
            c.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
            @Suppress("DEPRECATION")
            c.value = chunk
            @Suppress("DEPRECATION")
            g.writeCharacteristic(c)
        }
        if (!ok) synchronized(queue) { writing = false; queue.addFirst(chunk) }
    }

    private fun received(bytes: ByteArray) {
        val lines = mutableListOf<String>()
        synchronized(inbox) {
            inbox.append(String(bytes, Charsets.US_ASCII))
            while (true) {
                val i = inbox.indexOf("\n")
                if (i < 0) break
                lines.add(inbox.substring(0, i).trim())
                inbox.delete(0, i + 1)
            }
            if (inbox.length > 400) inbox.setLength(0)
        }
        lines.filter { it.isNotEmpty() }.forEach { handle(it) }
    }

    private fun handle(line: String) {
        when {
            line.startsWith("S,") -> {
                val p = line.split(",")
                boardState = p.getOrNull(1) ?: "–"
                main.post { onChange?.invoke() }
            }
            line.startsWith("A,") -> deliver(line.substring(2))
        }
    }

    // ------------------------------------------------------------------ delivery
    private fun deliver(cs1: String) {
        val eid = cs1.split(";").getOrNull(1)?.takeIf { it.length == 8 } ?: return
        synchronized(delivered) {
            if (eid in delivered) {
                main.post { send("K,$eid\n") }        // the board missed our ack: say it again
                return
            }
            if (!inFlight.add(eid)) return
        }
        note("Crash alert from the board: $eid")
        io.execute {
            val url = prefs(this).getString("url", "")!!.trimEnd('/')
            val number = prefs(this).getString("sms", "")!!.trim()
            var how: String? = null
            if (url.isNotEmpty() && postSms(url, cs1)) how = "mobile data"
            if (how == null && number.isNotEmpty()) how = sendSms(number, cs1)
            synchronized(delivered) {
                inFlight.remove(eid)
                if (how != null) delivered.add(eid)
            }
            if (how != null) {
                note("Alert $eid delivered by $how")
                alertNote("Crash alert sent", "The board detected a crash and nobody cancelled. Alert sent by $how.")
                main.post { send("K,$eid\n") }
            } else {
                note("Alert $eid NOT delivered: no data and no SMS number. The board will retry.")
                alertNote("Crash alert not sent", "No data connection and no SMS number set. Call 112.")
            }
        }
    }

    private fun postSms(base: String, cs1: String): Boolean = try {
        val c = URL("$base/api/sms").openConnection() as HttpURLConnection
        c.requestMethod = "POST"
        c.connectTimeout = 5000
        c.readTimeout = 5000
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/json")
        c.outputStream.use { it.write("{\"text\":\"$cs1\"}".toByteArray()) }   // CS1 has no quotes or backslashes
        val code = c.responseCode
        c.disconnect()
        code in 200..299
    } catch (e: Exception) {
        note("Dashboard unreachable: ${e.javaClass.simpleName}")
        false
    }

    private fun sendSms(number: String, text: String): String? = try {
        val sms = if (Build.VERSION.SDK_INT >= 31) getSystemService(SmsManager::class.java)
        else @Suppress("DEPRECATION") SmsManager.getDefault()
        sms.sendTextMessage(number, null, text, null, null)
        "SMS"
    } catch (e: Exception) {
        note("SMS failed: ${e.javaClass.simpleName}")
        null
    }
}
