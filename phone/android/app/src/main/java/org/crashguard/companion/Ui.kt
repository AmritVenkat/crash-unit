package org.crashguard.companion

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView

/** Colours, type and small view builders. The palette is a circuit board: solder mask, silkscreen, gold pads. */
class Ui(val ctx: Context) {
    val mask = 0xFF0F3A2C.toInt()
    val silk = 0xFFEEF2EA.toInt()
    val sheet = 0xFFFBFCF9.toInt()
    val gold = 0xFFD4A937.toInt()
    val ink = 0xFF12261F.toInt()
    val ink2 = 0xFF4A5C53.toInt()
    val line = 0xFFCDD6CD.toInt()
    val red = 0xFFB5202A.toInt()

    val head: Typeface = ctx.resources.getFont(R.font.barlow_condensed_semibold)
    val headMedium: Typeface = ctx.resources.getFont(R.font.barlow_condensed_medium)

    fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), ctx.resources.displayMetrics).toInt()

    fun col(pad: Int = 0) = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(pad), dp(pad), dp(pad), dp(pad)) }
    fun row() = LinearLayout(ctx).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }

    fun body(s: String, color: Int = ink2, size: Float = 16f, top: Int = 0) = TextView(ctx).apply {
        text = s; textSize = size; setTextColor(color); setLineSpacing(0f, 1.15f); setPadding(0, dp(top), 0, 0)
    }
    fun title(s: String, size: Float, color: Int = ink, top: Int = 0) = TextView(ctx).apply {
        text = s; textSize = size; typeface = head; setTextColor(color); setPadding(0, dp(top), 0, 0)
        if (android.os.Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
    }

    fun fill(color: Int, radius: Int = 0, stroke: Int? = null) = GradientDrawable().apply {
        setColor(color); cornerRadius = dp(radius).toFloat(); stroke?.let { setStroke(dp(1), it) }
    }
    fun pressable(color: Int, radius: Int = 0, stroke: Int? = null) =
        RippleDrawable(ColorStateList.valueOf(0x33D4A937), fill(color, radius, stroke), fill(-1, radius))

    /** A text button that says what it does. At least 48 dp tall. */
    fun button(s: String, bg: Int, fg: Int, stroke: Int? = null, onClick: () -> Unit) = TextView(ctx).apply {
        text = s; textSize = 20f; typeface = head; setTextColor(fg); gravity = Gravity.CENTER
        minHeight = dp(52); setPadding(dp(16), dp(8), dp(16), dp(8))
        background = pressable(bg, 6, stroke)
        isClickable = true; isFocusable = true
        accessibilityDelegate = asButton
        setOnClickListener { onClick() }
    }

    val asButton = object : View.AccessibilityDelegate() {
        override fun onInitializeAccessibilityNodeInfo(host: View, info: android.view.accessibility.AccessibilityNodeInfo) {
            super.onInitializeAccessibilityNodeInfo(host, info)
            info.className = "android.widget.Button"
        }
    }

    fun wide(top: Int = 0, height: Int = -2) = LinearLayout.LayoutParams(-1, height).apply { topMargin = dp(top) }
}
