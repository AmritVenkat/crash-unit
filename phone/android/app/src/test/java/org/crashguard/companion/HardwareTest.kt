package org.crashguard.companion

import android.graphics.Bitmap
import android.graphics.Canvas
import android.view.View
import android.view.ViewGroup
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w360dp-h740dp-xhdpi")
class HardwareTest {
    /** The app must never show a pin the firmware does not use. */
    @Test fun pinsMatchFirmware() {
        val pins = Regex("""constexpr int (PIN_\w+) = (\d+);""")
            .findAll(File("../../../firmware/include/hw_pins.h").readText()).associate { it.groupValues[1] to it.groupValues[2].toInt() }
        val want = mapOf(
            "SCL" to "PIN_I2C_SCL", "SDA" to "PIN_I2C_SDA", "GPS TX" to "PIN_GPS_RX", "GPS RX" to "PIN_GPS_TX",
            "modem TXD" to "PIN_MODEM_RX", "modem RXD" to "PIN_MODEM_TX", "PWRKEY" to "PIN_MODEM_PWRKEY",
            "buzzer +" to "PIN_BUZZER", "resistor" to "PIN_LED", "CANCEL, one" to "PIN_BTN_CANCEL",
            "SOS, one" to "PIN_BTN_SOS", "12 V sense" to "PIN_EXT_SENSE", "battery sense" to "PIN_BATT_SENSE")
        val silk = mapOf("RX2" to 16, "TX2" to 17, "VP" to 39)
        for (b in Hardware.builds) {
            for (w in b.wires.filter { it.gpio != null }) {
                val name = want.entries.first { it.key in w.to }.value
                assertEquals("${b.key}: ${w.to}", pins[name], w.gpio)
                assertEquals("label ${w.from}", w.gpio, silk[w.from] ?: w.from.removePrefix("D").toInt())
            }
        }
        assertEquals(pins.keys, Hardware.full.wires.filter { it.gpio != null }
            .map { w -> want.entries.first { it.key in w.to }.value }.toSet())
    }

    /** Drawn wires must touch the pad of the pin they name. */
    @Test fun wiresStartAtTheirPin() {
        for (b in Hardware.builds) for (w in b.wires) {
            val path = w.path ?: continue
            val ends = listOf(path[0] to path[1], path[path.size - 2] to path.last()).filter { it.first == 150f || it.first == 250f }
            val rows = listOf(Hardware.LEFT_PINS.indexOf(w.from).takeIf { it >= 0 }?.let { 150f to 70f + 22 * it },
                Hardware.RIGHT_PINS.indexOf(w.from).takeIf { it >= 0 }?.let { 250f to 70f + 22 * it }).filterNotNull()
            if (rows.isEmpty()) continue
            ends.filter { it.second < 400f }.forEach { assertTrue("${b.key} ${w.from} ${w.to} $it", it in rows) }
        }
    }

    @Test fun everyPartIsDescribedAndSelectable() {
        val ctx = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        for (b in Hardware.builds) {
            val v = BoardView(ctx, Ui(ctx).head) {}.apply { build = b }
            b.partIds.forEach { assertTrue(it, it in Hardware.parts) }
            b.places.forEach { (id, r) -> assertEquals(id, v.partAt(r.centerX(), r.centerY())) }
        }
    }

    @Test fun drawScreens() {
        val a = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        val root = a.findViewById<ViewGroup>(android.R.id.content)
        shot(root, "hardware_first", root.width, root.height)
        val hw = find(root)!!
        for ((b, part) in listOf(Hardware.starter to "esp32", Hardware.starter to "mpu", Hardware.full to "esp32", Hardware.full to "modem")) {
            hw.show(b); hw.select(part)
            long(hw.getChildAt(0), "${b.key}_$part")
        }
        a.open("ride")
        shot(root, "ride", root.width, root.height)
    }

    private fun find(v: View): HardwareScreen? = when (v) {
        is HardwareScreen -> v
        is ViewGroup -> (0 until v.childCount).firstNotNullOfOrNull { find(v.getChildAt(it)) }
        else -> null
    }

    private fun long(v: View, name: String) {
        v.measure(View.MeasureSpec.makeMeasureSpec(720, View.MeasureSpec.EXACTLY), 0)
        v.layout(0, 0, 720, v.measuredHeight)
        shot(v, name, 720, v.measuredHeight)
    }

    private fun shot(v: View, name: String, w: Int, h: Int) {
        v.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.EXACTLY))
        v.layout(0, 0, w, h)
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        Canvas(bmp).apply { drawColor(0xFFEEF2EA.toInt()) }.let { v.draw(it) }
        File("build/screens").apply { mkdirs() }.resolve("$name.png").outputStream().use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }
}
