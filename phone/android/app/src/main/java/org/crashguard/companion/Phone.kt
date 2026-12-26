package org.crashguard.companion

import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings

/** Opens the first screen this phone has. Makers remove or rename settings pages, so each needs a fallback. */
fun Context.openFirst(vararg intents: Intent): Boolean = intents.any {
    try { startActivity(it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); true }
    catch (e: ActivityNotFoundException) { false } catch (e: SecurityException) { false }
}

fun Context.appInfo() = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null))
fun Context.notificationSettings() = Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName)

/** One reason a crash alert may not ring, and the settings screen that fixes it. */
class RingProblem(val key: String, val text: String, val button: String, val fix: (Context) -> Unit)

fun ringProblems(ctx: Context): List<RingProblem> = buildList {
    val nm = ctx.getSystemService(NotificationManager::class.java)
    val channel = nm.getNotificationChannel(AlertService.crashChannel(nm))
    if (!nm.areNotificationsEnabled() || (channel != null && channel.importance < NotificationManager.IMPORTANCE_HIGH)) {
        add(RingProblem("notifications", "Crash notifications are blocked or silenced.", "Allow notifications") {
            it.openFirst(it.notificationSettings(), it.appInfo())
        })
    }
    if (ctx.getSystemService(AudioManager::class.java).getStreamVolume(AudioManager.STREAM_ALARM) == 0) {
        add(RingProblem("volume", "The alarm volume is zero. Crash alerts use the alarm volume.", "Open sound settings") {
            it.openFirst(Intent(Settings.ACTION_SOUND_SETTINGS), Intent(Settings.ACTION_SETTINGS))
        })
    }
    if (nm.currentInterruptionFilter == NotificationManager.INTERRUPTION_FILTER_NONE) {
        add(RingProblem("silence", "Total silence is on. No app can ring until you turn it off.", "Open sound settings") {
            it.openFirst(Intent(Settings.ACTION_SOUND_SETTINGS), Intent(Settings.ACTION_SETTINGS))
        })
    } else if (!nm.isNotificationPolicyAccessGranted) {
        add(RingProblem("dnd", "Do Not Disturb may silence crash alerts, depending on your settings.", "Let alerts through") {
            it.openFirst(Intent(Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS), it.appInfo())
        })
    }
    if (!AlertService.canFillScreen(nm)) {
        add(RingProblem("screen", "Crash alerts cannot fill the screen while the phone is locked. They show as a normal notification.", "Allow full screen") {
            it.openFirst(Intent("android.settings.MANAGE_APP_USE_FULL_SCREEN_INTENT", Uri.fromParts("package", it.packageName, null)),
                it.notificationSettings(), it.appInfo())
        })
    }
    if (!ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(ctx.packageName)) {
        add(RingProblem("battery", "Battery saving can stop alerts. ${batteryHint(Build.MANUFACTURER)}", "Open battery settings") {
            it.openFirst(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS), it.appInfo())
        })
    }
}

fun batteryHint(maker: String) = when (maker.lowercase()) {
    "samsung" -> "Set CrashGuard to Unrestricted, and add it to Never sleeping apps."
    "xiaomi", "redmi", "poco" -> "Set CrashGuard to No restrictions, and turn on Autostart in App info."
    "oneplus", "oppo", "realme" -> "Set CrashGuard to Don't optimise, and allow auto-launch and background activity in App info."
    "vivo", "iqoo" -> "Allow high background power use and Autostart for CrashGuard."
    else -> "Set CrashGuard to Unrestricted or Not optimised."
}
