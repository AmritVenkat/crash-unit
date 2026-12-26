package org.crashguard.companion

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.view.MotionEvent
import android.view.View
import kotlin.math.hypot

/** Draws one part. Used on the board and, scaled, in the parts list. */
class PartArt(private val face: Typeface) {
    private val f = Paint(Paint.ANTI_ALIAS_FLAG)
    private val s = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = 2f }
    private val t = Paint(Paint.ANTI_ALIAS_FLAG).apply { typeface = face }
    private val ink = 0xFF12261F.toInt()
    private val gold = 0xFFD4A937.toInt()
    private val white = 0xFFFFFFFF.toInt()

    fun box(c: Canvas, l: Float, tp: Float, r: Float, b: Float, rad: Float, color: Int) {
        f.color = color; c.drawRoundRect(l, tp, r, b, rad, rad, f)
    }
    private fun box(c: Canvas, r: RectF, rad: Float, color: Int) = box(c, r.left, r.top, r.right, r.bottom, rad, color)
    fun text(c: Canvas, str: String, x: Float, y: Float, size: Float, color: Int, align: Paint.Align = Paint.Align.CENTER) {
        t.textSize = size; t.color = color; t.textAlign = align; c.drawText(str, x, y, t)
    }
    fun pad(c: Canvas, x: Float, y: Float, color: Int, big: Boolean = true) {
        f.color = gold; c.drawCircle(x, y, if (big) 5f else 3f, f)
        if (color != gold) { f.color = color; c.drawCircle(x, y, 3.4f, f) }
    }
    private fun pinL(c: Canvas, r: RectF, y: Float, name: String, color: Int = gold) {
        pad(c, r.left, y, color); text(c, name, r.left + 9, y + 4, 11f, white, Paint.Align.LEFT)
    }
    private fun chip(c: Canvas, cx: Float, cy: Float, half: Float) = box(c, cx - half, cy - half, cx + half, cy + half, 2f, 0xFF161A18.toInt())
    private fun hole(c: Canvas, x: Float, y: Float) { f.color = 0xFFEEF2EA.toInt(); c.drawCircle(x, y, 3.5f, f) }

    fun draw(c: Canvas, id: String, r: RectF, full: Boolean) {
        val cx = r.centerX(); val cy = r.centerY()
        val g = Net.GROUND.color
        when (id) {
            "esp32" -> esp(c, r, full)
            "mpu" -> {
                box(c, r, 5f, 0xFF2456A6.toInt())
                if (full) {
                    pinL(c, r, r.top + 16, "VCC", Net.V3.color); pinL(c, r, r.top + 32, "GND", g)
                    pinL(c, r, r.top + 52, "SCL"); pinL(c, r, r.top + 72, "SDA")
                } else {
                    val names = listOf("INT", "AD0", "XCL", "XDA", "SDA", "SCL", "GND", "VCC")
                    names.forEachIndexed { i, n ->
                        val y = r.top + 8 + 16 * i
                        if (i < 4) { pad(c, r.left, y, gold, false); text(c, n, r.left + 9, y + 4, 10f, 0xFFB9CBEA.toInt(), Paint.Align.LEFT) }
                        else pinL(c, r, y, n, if (n == "GND") g else if (n == "VCC") Net.V3.color else gold)
                    }
                }
                chip(c, cx + 18, cy, 12f)
                hole(c, r.right - 8, r.top + 8); hole(c, r.right - 8, r.bottom - 8)
            }
            "adxl" -> {
                box(c, r, 5f, 0xFF6B2C3B.toInt())
                pinL(c, r, r.top + 16, "VIN", Net.V3.color); pinL(c, r, r.top + 32, "GND", g)
                pinL(c, r, r.top + 52, "SDA"); pinL(c, r, r.top + 72, "SCL")
                chip(c, cx + 18, cy, 9f)
                hole(c, r.right - 8, r.top + 8); hole(c, r.right - 8, r.bottom - 8)
            }
            "gps" -> {
                box(c, r, 5f, 0xFF1D5C4A.toInt())
                pinL(c, r, r.top + 16, "VCC", Net.V3.color); pinL(c, r, r.top + 32, "GND", g)
                pinL(c, r, r.top + 52, "RX"); pinL(c, r, r.top + 72, "TX")
                box(c, cx - 6, cy - 23, cx + 40, cy + 23, 3f, 0xFFD9CDB4.toInt())
                box(c, cx + 3, cy - 14, cx + 31, cy + 14, 2f, 0xFFC4CBC7.toInt())
                f.color = 0xFF7C857F.toInt(); c.drawCircle(cx + 14, cy + 2, 2.5f, f)
            }
            "modem" -> {
                box(c, r, 6f, 0xFF1E3E63.toInt())
                val names = listOf("TXD" to 26f, "RXD" to 68f, "5 V" to 112f, "GND" to 150f, "PWRKEY" to 204f)
                names.forEach { (n, dx) ->
                    pad(c, r.left + dx, r.top, if (n == "5 V") Net.V5.color else if (n == "GND") g else gold)
                    text(c, n, r.left + dx, r.top + 17, 11f, white)
                }
                box(c, r.left + 14, r.top + 26, r.left + 128, r.bottom - 8, 3f, 0xFFC4CBC7.toInt())
                text(c, "A7670G", r.left + 71, r.top + 54, 15f, ink)
                box(c, r.left + 142, r.top + 26, r.left + 196, r.bottom - 8, 3f, 0xFFE4E7E2.toInt())
                text(c, "SIM", r.left + 169, r.top + 53, 13f, ink)
                f.color = gold; c.drawCircle(r.right - 20, r.bottom - 22, 7f, f)
                f.color = ink; c.drawCircle(r.right - 20, r.bottom - 22, 3f, f)
            }
            "cancel", "sos" -> {
                val col = if (id == "cancel") Net.CANCEL.color else Net.SOS.color
                box(c, r, 5f, 0xFF2B322F.toInt())
                f.color = 0xFFC4CBC7.toInt(); c.drawCircle(cx, cy, 16f, f)
                f.color = col; c.drawCircle(cx, cy, 12.5f, f)
                pad(c, r.left, cy, g); pad(c, r.right, cy, gold)
            }
            "led" -> {
                s.color = 0xFF7C857F.toInt(); c.drawLine(r.left, cy, r.right, cy, s)
                f.color = 0xFFD8332B.toInt(); c.drawCircle(r.left + 18, cy, 12f, f)
                f.color = 0x66FFFFFF; c.drawCircle(r.left + 14, cy - 4, 4f, f)
                box(c, r.right - 25, cy - 5, r.right - 5, cy + 5, 4f, 0xFFE2CDA0.toInt())
                f.color = 0xFFA3251F.toInt(); c.drawRect(r.right - 21, cy - 5, r.right - 18, cy + 5, f); c.drawRect(r.right - 16, cy - 5, r.right - 13, cy + 5, f)
                f.color = 0xFF6B3F1D.toInt(); c.drawRect(r.right - 11, cy - 5, r.right - 8, cy + 5, f)
                pad(c, r.left, cy, g); pad(c, r.right, cy, gold)
            }
            "buzzer" -> {
                f.color = 0xFF1B1F1D.toInt(); c.drawCircle(cx, cy, r.width() / 2, f)
                s.color = 0xFF4A524E.toInt(); c.drawCircle(cx, cy, r.width() / 2 - 5, s)
                f.color = 0xFFEEF2EA.toInt(); c.drawCircle(cx, cy, 3f, f)
                pad(c, r.left, cy, g); pad(c, r.right, cy, gold)
            }
            "bank" -> {
                box(c, r, 9f, 0xFF3A4541.toInt())
                box(c, cx - 9, r.top, cx + 9, r.top + 6, 2f, 0xFFC4CBC7.toInt())
                for (i in 0..3) { f.color = if (i < 3) 0xFF7BE0A5.toInt() else 0xFF66716C.toInt(); c.drawCircle(cx - 15 + i * 10, cy + 4, 2.5f, f) }
            }
            "power" -> {
                box(c, r, 5f, 0xFF2B322F.toInt())
                box(c, r.left + 10, cy - 13, r.left + 40, cy + 13, 3f, 0xFFB5202A.toInt()); text(c, "2 A", r.left + 25, cy + 5, 13f, white)
                box(c, r.left + 50, cy - 7, r.left + 72, cy + 7, 2f, 0xFF161A18.toInt()); f.color = 0xFFC4CBC7.toInt(); c.drawRect(r.left + 54, cy - 7, r.left + 57, cy + 7, f)
                box(c, r.left + 80, cy - 10, r.left + 98, cy + 10, 2f, 0xFF161A18.toInt()); f.color = 0xFFC4CBC7.toInt(); c.drawRect(r.left + 80, cy - 5, r.left + 98, cy - 2, f)
                pad(c, r.left, cy, Net.V12.color); pad(c, r.right, cy, Net.V12.color)
                pad(c, r.left + 20, r.bottom, g); tag(c, r.right - 24, r.top, "A")
            }
            "buck" -> {
                box(c, r, 5f, 0xFF1D5C4A.toInt())
                box(c, cx - 17, cy - 17, cx + 17, cy + 17, 4f, 0xFF4A524E.toInt()); text(c, "4R7", cx, cy + 4, 12f, white)
                f.color = 0xFFC4CBC7.toInt(); c.drawCircle(r.left + 18, cy, 9f, f); c.drawCircle(r.right - 18, cy, 9f, f)
                pad(c, r.left, cy, Net.V12.color); pad(c, r.right, cy, Net.V5.color); pad(c, r.left + 20, r.bottom, g)
            }
            "backup" -> {
                box(c, r, 5f, 0xFF2B322F.toInt())
                box(c, r.left + 12, r.top + 13, r.right - 14, r.top + 43, 12f, 0xFF3E7CB1.toInt())
                box(c, r.right - 14, r.top + 22, r.right - 9, r.top + 34, 1f, 0xFFC4CBC7.toInt())
                text(c, "18650", cx, r.top + 33, 14f, white)
                text(c, "5 V out", r.left + 36, r.bottom - 10, 11f, white)
                pad(c, r.left, cy, Net.V5.color); pad(c, r.left + 36, r.bottom, Net.V5.color); pad(c, r.left + 84, r.bottom, g)
                tag(c, r.right - 24, r.top, "B")
            }
            "antenna" -> {
                box(c, r.left + 10, cy + 4, r.left + 38, r.bottom - 4, 3f, 0xFFE4E7E2.toInt()); box(c, r.left + 17, cy + 11, r.left + 31, cy + 23, 2f, gold)
                box(c, cx + 14, r.top + 2, cx + 22, r.bottom - 14, 4f, 0xFF1B1F1D.toInt()); box(c, cx + 11, r.bottom - 16, cx + 25, r.bottom - 4, 2f, gold)
            }
            "case" -> {
                box(c, r, 8f, 0xFF7C857F.toInt()); box(c, r.left + 5, r.top + 5, r.right - 5, r.bottom - 5, 5f, 0xFFA9B2AC.toInt())
                for (x in listOf(r.left + 11, r.right - 11)) for (y in listOf(r.top + 11, r.bottom - 11)) { f.color = 0xFF4A524E.toInt(); c.drawCircle(x, y, 3f, f) }
                f.color = Net.CANCEL.color; c.drawCircle(cx - 14, cy, 7f, f); f.color = Net.SOS.color; c.drawCircle(cx + 14, cy, 7f, f)
            }
        }
    }

    /** A lettered flag: the same letter elsewhere is the same wire. */
    fun tag(c: Canvas, x: Float, y: Float, letter: String) {
        box(c, x - 9, y - 9, x + 9, y + 9, 3f, Net.SENSE.color); text(c, letter, x, y + 5, 13f, white)
    }

    private fun esp(c: Canvas, r: RectF, full: Boolean) {
        box(c, r, 7f, 0xFF1B2422.toInt())
        box(c, r.left + 20, r.top - 6, r.right - 20, r.top + 34, 2f, 0xFFC4CBC7.toInt())
        s.color = 0xFF7C857F.toInt(); val m = Path()
        var x = r.left + 28; m.moveTo(x, r.top + 6)
        while (x < r.right - 34) { m.lineTo(x, r.top - 1); m.lineTo(x + 5, r.top - 1); m.lineTo(x + 5, r.top + 6); m.lineTo(x + 10, r.top + 6); x += 10 }
        c.drawPath(m, s)
        val used = (if (full) Hardware.full else Hardware.starter).wires.map { it.from }.toSet() + (if (full) setOf("VIN") else emptySet())
        for (i in 0 until 15) {
            val y = Hardware.PIN_TOP + Hardware.PIN_STEP * i + r.top - 30
            for ((name, left) in listOf(Hardware.LEFT_PINS[i] to true, Hardware.RIGHT_PINS[i] to false)) {
                val on = name in used
                val col = when (name) { "GND" -> Net.GROUND.color; "3V3" -> Net.V3.color; "VIN" -> if (full) Net.V5.color else gold; else -> gold }
                pad(c, if (left) r.left else r.right, y, if (on) col else gold, on)
                text(c, name, if (left) r.left + 9 else r.right - 9, y + 4, if (on) 13f else 10.5f,
                    if (on) white else 0xFF8FA097.toInt(), if (left) Paint.Align.LEFT else Paint.Align.RIGHT)
            }
        }
        box(c, r.centerX() - 11, r.bottom - 8, r.centerX() + 11, r.bottom + 5, 2f, 0xFFC4CBC7.toInt())
        if (full) { tag(c, r.left - 16, 92f, "B"); tag(c, r.left - 16, 136f, "A") }
    }
}

/** The wired unit as a picture. Tap a part to select it: its wires stay bright and the rest fade. */
class BoardView(ctx: Context, private val face: Typeface, private val onPick: (String) -> Unit) : View(ctx) {
    var build: Build = Hardware.starter
        set(v) { field = v; requestLayout(); invalidate(); describe() }
    var selected = "esp32"
        set(v) { field = v; invalidate(); describe() }

    private val art = PartArt(face)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; strokeJoin = Paint.Join.ROUND; strokeCap = Paint.Cap.ROUND
    }
    private val dot = Paint(Paint.ANTI_ALIAS_FLAG)
    private val scale get() = width / 400f

    init { isClickable = true; describe() }

    private fun describe() {
        contentDescription = "Picture of the ${build.name} wired up. ${Hardware.parts[selected]?.name} is selected. The parts list below selects the same parts."
    }

    override fun onMeasure(w: Int, h: Int) {
        val width = MeasureSpec.getSize(w)
        setMeasuredDimension(width, (width * build.height / 400f).toInt())
    }

    override fun onDraw(c: Canvas) {
        c.save(); c.scale(scale, scale)
        val all = selected == "esp32"
        for (pass in 0..1) for (w in build.wires) {
            val path = w.path ?: continue
            val on = all || w.part == selected
            if (on != (pass == 1)) continue
            line.color = w.net.color
            line.alpha = if (on) 255 else 60
            line.strokeWidth = if (on && !all) 4.5f else 3f
            val p = Path().apply { moveTo(path[0], path[1]); for (i in 2 until path.size step 2) lineTo(path[i], path[i + 1]) }
            c.drawPath(p, line)
            // a route that starts or ends on another route is a joint
            dot.color = w.net.color; dot.alpha = line.alpha
            if (path[0] != 150f && path[0] != 250f && build === Hardware.full && w.net in listOf(Net.SCL, Net.SDA)) c.drawCircle(path[0], path[1], 4.5f, dot)
            if (path[path.size - 2] == 14f) c.drawCircle(14f, path.last(), 4.5f, dot)
        }
        for ((id, r) in build.places) {
            art.draw(c, id, r, build === Hardware.full)
            label(id)?.let { art.text(c, it, r.centerX(), r.top - (if (id == "power" || id == "backup") 13 else 9), 13.5f, 0xFF12261F.toInt()) }
            if (id == selected) {
                line.color = 0xFFB8860B.toInt(); line.strokeWidth = 3f
                c.drawRoundRect(r.left - 5, r.top - 5, r.right + 5, r.bottom + 5, 9f, 9f, line)
            }
        }
        c.restore()
    }

    private fun label(id: String) = when (id) {
        "esp32" -> null
        "mpu" -> "MPU6050"; "adxl" -> "ADXL375"; "gps" -> "GPS"; "modem" -> null
        "led" -> "LED"; "buzzer" -> "Buzzer"; "cancel" -> "CANCEL"; "sos" -> "SOS"
        "bank" -> null; "power" -> "12 V in"; "buck" -> "12 V to 5 V"; "backup" -> "Backup"
        else -> null
    }

    /** The part under a touch, or the nearest one within a finger's width. */
    fun partAt(x: Float, y: Float): String? = build.places.minByOrNull { gap(it.value, x, y) }?.takeIf { gap(it.value, x, y) <= 20f }?.key

    private fun gap(r: RectF, x: Float, y: Float) =
        hypot(maxOf(r.left - x, 0f, x - r.right).toDouble(), maxOf(r.top - y, 0f, y - r.bottom).toDouble()).toFloat()

    private var downX = 0f
    private var downY = 0f
    override fun onTouchEvent(e: MotionEvent): Boolean {
        if (e.actionMasked == MotionEvent.ACTION_DOWN) { downX = e.x; downY = e.y }
        return super.onTouchEvent(e)
    }

    override fun performClick(): Boolean {
        super.performClick()
        partAt(downX / scale, downY / scale)?.let(onPick)
        return true
    }
}

/** One part on its own, for the list and the detail panel. */
class PartView(ctx: Context, face: Typeface, private val id: String, private val build: Build) : View(ctx) {
    private val art = PartArt(face)
    private val natural: RectF = build.places[id] ?: RectF(0f, 0f, 92f, 64f)

    init { importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO }

    override fun onDraw(c: Canvas) {
        val m = 14f
        val k = minOf(width / (natural.width() + m), height / (natural.height() + m))
        c.save()
        c.translate(width / 2f - natural.centerX() * k, height / 2f - natural.centerY() * k)
        c.scale(k, k)
        art.draw(c, id, natural, build === Hardware.full)
        c.restore()
    }
}
