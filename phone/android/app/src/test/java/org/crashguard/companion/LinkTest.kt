package org.crashguard.companion

import android.Manifest
import android.app.Application
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Looper
import android.os.ParcelUuid
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import java.time.Duration

@RunWith(RobolectricTestRunner::class)
@org.robolectric.annotation.GraphicsMode(org.robolectric.annotation.GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w360dp-h740dp-xhdpi")
class LinkTest {
    private val app: Application get() = RuntimeEnvironment.getApplication()
    private val bt: BluetoothAdapter get() = (app.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager).adapter
    private val main get() = shadowOf(Looper.getMainLooper())
    private val scans get() = shadowOf(bt.bluetoothLeScanner).activeScans

    private fun allow() = shadowOf(app).grantPermissions(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT,
        Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)

    private fun bluetooth(on: Boolean) {
        shadowOf(bt).setEnabled(on)
        app.sendBroadcast(Intent(BluetoothAdapter.ACTION_STATE_CHANGED)
            .putExtra(BluetoothAdapter.EXTRA_STATE, if (on) BluetoothAdapter.STATE_ON else BluetoothAdapter.STATE_OFF))
        main.idle()
    }

    /** Android 15 bans dataSync at boot, Android 14 needs a type for every foreground service. */
    @Test fun servicesDeclareTheRightTypes() {
        fun type(c: Class<*>) = app.packageManager.getServiceInfo(ComponentName(app, c), 0).foregroundServiceType
        assertEquals(ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE, type(AlertService::class.java))
        assertEquals(ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE or ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION, type(LinkService::class.java))
        val asked = app.packageManager.getPackageInfo(app.packageName, PackageManager.GET_PERMISSIONS).requestedPermissions.toSet()
        for (p in listOf("FOREGROUND_SERVICE_SPECIAL_USE", "FOREGROUND_SERVICE_CONNECTED_DEVICE", "FOREGROUND_SERVICE_LOCATION", "USE_FULL_SCREEN_INTENT"))
            assertTrue(p, "android.permission.$p" in asked)
    }

    @Test fun scanIsFilteredAndFollowsTheBluetoothSwitch() {
        allow()
        shadowOf(bt).setEnabled(true)
        val s = Robolectric.buildService(LinkService::class.java).create().startCommand(0, 1)
        main.idle()
        assertEquals(1, scans.size)
        assertEquals(ParcelUuid(LinkService.NUS), scans[0].scanFilters()!!.single().serviceUuid)
        bluetooth(false)
        assertEquals("Bluetooth is off", LinkService.status)
        bluetooth(true)
        main.idleFor(Duration.ofSeconds(10))                                  // the scan limit makes it wait first
        assertEquals("Looking for the board", LinkService.status)
        s.destroy()
        main.idleFor(Duration.ofMinutes(2))
        assertFalse(LinkService.running)
        assertEquals("Stopped", LinkService.status)                           // no reconnect after the user stops
    }

    @Test fun withoutBluetoothPermissionItStopsInsteadOfCrashing() {
        val s = Robolectric.buildService(LinkService::class.java).create().startCommand(0, 1)
        assertTrue(shadowOf(s.get()).isStoppedBySelf)
        assertFalse(LinkService.running)
        s.destroy()
    }

    /** Android 12+ ignores a request for precise location alone. */
    @Test fun asksForBothLocationPermissions() {
        val a = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        fun find(v: android.view.View): android.view.View? = if (v is android.widget.TextView && v.text.toString() == "Link to unit") v
            else (v as? android.view.ViewGroup)?.let { g -> (0 until g.childCount).firstNotNullOfOrNull { find(g.getChildAt(it)) } }
        find(a.findViewById(android.R.id.content))!!.performClick()
        val asked = shadowOf(a).lastRequestedPermission.requestedPermissions.toList()
        assertTrue(asked.containsAll(listOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)))
        shadowOf(app).denyPermissions(Manifest.permission.SEND_SMS)
        a.onRequestPermissionsResult(7, asked.toTypedArray(), IntArray(asked.size) { PackageManager.PERMISSION_DENIED })
        a.open("ride")
        fun scroll(v: android.view.View): android.widget.ScrollView? = if (v is android.widget.ScrollView && v !is AlertsScreen && v !is HardwareScreen) v
            else (v as? android.view.ViewGroup)?.let { g -> (0 until g.childCount).firstNotNullOfOrNull { scroll(g.getChildAt(it)) } }
        Shots.save(scroll(a.findViewById(android.R.id.content))!!.getChildAt(0), "ride_sms_blocked", tall = true)
    }
}
