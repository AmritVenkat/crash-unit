package org.crashguard.companion

import android.content.Context
import android.content.res.ColorStateList
import android.view.Gravity
import android.view.View
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** All the hardware on one page: picture, selected part, wiring checklist, every part, build steps, warnings. */
class HardwareScreen(private val ui: Ui) : ScrollView(ui.ctx) {
    private val prefs = ui.ctx.getSharedPreferences("hardware", Context.MODE_PRIVATE)
    private var build = Hardware.builds.firstOrNull { it.key == prefs.getString("build", null) } ?: Hardware.starter

    private val tabs = ui.row()
    private val summary = ui.body("", ui.silk)
    private val cost = ui.title("", 20f, ui.gold, 8)
    private val board = BoardView(ui.ctx, ui.head) { select(it) }
    private val padNote = ui.body("", size = 14f)
    private val detail = ui.col()
    private val wiring = ui.col()
    private val parts = ui.col()
    private val steps = ui.col()
    private val progress = ui.body("")

    init {
        setBackgroundColor(ui.silk)
        isFillViewport = true
        val page = ui.col()
        page.addView(ui.col(20).apply {
            setBackgroundColor(ui.mask)
            addView(ui.title("Hardware", 34f, ui.silk))
            addView(tabs, ui.wide(12))
            addView(summary, ui.wide(14))
            addView(cost)
        })
        page.addView(board, ui.wide(16))
        page.addView(ui.col(20).apply {
            addView(padNote)
            addView(detail, ui.wide(16))
            addView(ui.title("Wiring", 26f, top = 32))
            addView(progress, ui.wide(4))
            addView(wiring, ui.wide(8))
            addView(ui.title("Parts", 26f, top = 32))
            addView(parts, ui.wide(8))
            addView(ui.title("Build and test", 26f, top = 32))
            addView(steps)
        })
        addView(page)
        show(build)
    }

    fun show(b: Build) {
        build = b
        prefs.edit().putString("build", b.key).apply()
        tabs.removeAllViews()
        for (x in Hardware.builds) {
            val on = x === b
            tabs.addView(ui.button(x.name, if (on) ui.gold else ui.mask, if (on) ui.ink else ui.silk, ui.gold) { show(x) }
                .apply { isSelected = on }, LinearLayout.LayoutParams(0, -2, 1f).apply { if (x !== Hardware.builds[0]) marginStart = ui.dp(8) })
        }
        summary.text = b.summary
        cost.text = b.cost
        padNote.text = "Tap a part to see what it does and which pins it uses. ${b.padNote ?: ""}"
        board.build = b
        fillWiring(); fillSteps()
        select(if (board.selected in b.partIds) board.selected else "esp32")
    }

    fun select(id: String) {
        board.selected = id
        val p = Hardware.parts.getValue(id)
        detail.removeAllViews()
        detail.background = ui.fill(ui.sheet, 8, ui.line)
        detail.setPadding(ui.dp(16), ui.dp(16), ui.dp(16), ui.dp(20))
        detail.addView(ui.row().apply {
            addView(PartView(ui.ctx, ui.head, id, build), LinearLayout.LayoutParams(ui.dp(96), ui.dp(96)).apply { marginEnd = ui.dp(16) })
            addView(ui.col().apply {
                addView(ui.title(p.name, 24f))
                p.price?.let { addView(ui.body("About $it", ui.ink)) }
            }, LinearLayout.LayoutParams(0, -2, 1f))
        })
        detail.addView(ui.body(p.job, ui.ink, 17f, 12))
        section("How it works", p.how)
        val wires = build.wires.filter { it.part == id }
        if (wires.isNotEmpty()) {
            detail.addView(ui.title("Connections", 19f, top = 16))
            wires.forEach { detail.addView(wireLabel(it), ui.wide(6)) }
        }
        section("Without it", p.without)
        section("Before you buy or wire it", p.care)
        fillParts()
    }

    private fun section(t: String, s: String) {
        detail.addView(ui.title(t, 19f, top = 16)); detail.addView(ui.body(s, top = 2))
    }

    private fun wireText(w: Wire) = "${w.from} to ${w.to}"

    private fun wireLabel(w: Wire): View = ui.row().apply {
        addView(swatch(w)); addView(ui.body(wireText(w), ui.ink), LinearLayout.LayoutParams(0, -2, 1f))
    }

    private fun swatch(w: Wire) = View(ui.ctx).apply {
        background = ui.fill(w.net.color, 3)
        layoutParams = LinearLayout.LayoutParams(ui.dp(24), ui.dp(6)).apply { marginEnd = ui.dp(12) }
    }

    private fun key(w: Wire) = "wired.${build.key}.${w.from}.${w.to}"

    private fun fillWiring() {
        wiring.removeAllViews()
        for (w in build.wires) wiring.addView(ui.row().apply {
            addView(swatch(w))
            addView(CheckBox(ui.ctx).apply {
                text = wireText(w); textSize = 16f; setTextColor(ui.ink); minHeight = ui.dp(48)
                buttonTintList = ColorStateList.valueOf(ui.mask)
                isChecked = prefs.getBoolean(key(w), false)
                setOnCheckedChangeListener { _, on -> prefs.edit().putBoolean(key(w), on).apply(); count() }
            }, LinearLayout.LayoutParams(0, -2, 1f))
        })
        count()
    }

    private fun count() {
        val done = build.wires.count { prefs.getBoolean(key(it), false) }
        progress.text = if (done == build.wires.size) "All ${build.wires.size} connections ticked. Check 3V3 and GND once more before you power it."
            else "Tick each connection as you make it. $done of ${build.wires.size} done."
    }

    private fun fillParts() {
        parts.removeAllViews()
        for (id in build.partIds) {
            val p = Hardware.parts.getValue(id)
            parts.addView(ui.row().apply {
                minimumHeight = ui.dp(76)
                setPadding(0, ui.dp(8), 0, ui.dp(8))
                background = ui.pressable(if (id == board.selected) 0xFFE3E9DA.toInt() else ui.silk, 6)
                isClickable = true; isFocusable = true; accessibilityDelegate = ui.asButton
                setOnClickListener { select(id); smoothScrollTo(0, board.top + board.height - ui.dp(40)) }
                addView(PartView(ui.ctx, ui.head, id, build), LinearLayout.LayoutParams(ui.dp(72), ui.dp(60)).apply { marginEnd = ui.dp(14) })
                addView(ui.col().apply {
                    addView(TextView(ui.ctx).apply { text = p.name; textSize = 19f; typeface = ui.head; setTextColor(ui.ink) })
                    addView(ui.body(p.job, size = 15f))
                    p.price?.let { addView(ui.body(it, ui.ink, 15f)) }
                }, LinearLayout.LayoutParams(0, -2, 1f))
            })
            parts.addView(View(ui.ctx).apply { setBackgroundColor(ui.line) }, LinearLayout.LayoutParams(-1, ui.dp(1)))
        }
    }

    private fun fillSteps() {
        steps.removeAllViews()
        build.steps.forEachIndexed { i, s ->
            steps.addView(ui.row().apply {
                gravity = Gravity.TOP
                addView(ui.title("${i + 1}", 22f, 0xFF7A5C0C.toInt()), LinearLayout.LayoutParams(ui.dp(32), -2))
                addView(ui.col().apply { addView(ui.title(s.title, 20f)); addView(ui.body(s.body)) }, LinearLayout.LayoutParams(0, -2, 1f))
            }, ui.wide(14))
        }
        steps.addView(ui.title("Know the limits", 26f, top = 32))
        build.warnings.forEach { steps.addView(ui.body(it, ui.ink, top = 8)) }
    }
}
