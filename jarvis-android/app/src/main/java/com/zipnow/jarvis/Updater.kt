package com.zipnow.jarvis

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * The app updates itself. It asks the server "is there a newer version?", shows a pop-up, downloads the new APK and hands it to Android,
 * which asks for one tap to install it over the old one. The new APK must be signed with the same key, so only we can update the app.
 */
object Updater {
    /** {available, versionName, notes, mandatory, url} for the screen. */
    fun check(c: Context): JSONObject {
        val r = Api.request(c, "GET", "/api/app/version")
        val out = JSONObject().put("available", false).put("current", BuildConfig.VERSION_NAME)
        if (r.status != 200) return out
        val v = JSONObject(r.body)
        if (v.optBoolean("available") && v.optInt("versionCode") > BuildConfig.VERSION_CODE) {
            out.put("available", true).put("versionName", v.optString("versionName")).put("notes", v.optString("notes"))
                .put("mandatory", v.optBoolean("mandatory")).put("url", v.optString("url"))
        }
        return out
    }

    /** Downloads the new APK (reporting percent) and starts the Android installer. Returns "started" or "needs_permission". */
    fun install(c: Context, url: String, progress: (Int) -> Unit): String {
        if (Build.VERSION.SDK_INT >= 26 && !c.packageManager.canRequestPackageInstalls()) {
            // one-time switch in Android's settings: allow DTEK to install updates
            c.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${c.packageName}")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return "needs_permission"
        }
        val file = File(c.cacheDir, "update.apk")
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 20_000
        conn.readTimeout = 60_000
        if (conn.responseCode != 200) throw IllegalStateException("The update could not be downloaded (${conn.responseCode}).")
        val total = conn.contentLengthLong
        file.outputStream().use { out ->
            conn.inputStream.use { input ->
                val buf = ByteArray(64 * 1024)
                var done = 0L
                var last = -1
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    done += n
                    if (total > 0) { val pct = (done * 100 / total).toInt(); if (pct != last) { last = pct; progress(pct) } }
                }
            }
        }
        if (file.length() < 100_000) throw IllegalStateException("The downloaded update looks incomplete. Please try again.")

        val installer = c.packageManager.packageInstaller
        val id = installer.createSession(PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL))
        installer.openSession(id).use { session ->
            session.openWrite("dtek", 0, file.length()).use { out ->
                file.inputStream().use { it.copyTo(out) }
                session.fsync(out)
            }
            val cb = Intent(c, InstallReceiver::class.java).setAction("com.dtek.app.INSTALL_RESULT")
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
            session.commit(PendingIntent.getBroadcast(c, id, cb, flags).intentSender)
        }
        return "started"
    }
}

/** Android tells us how the install went; when it needs the person's tap, we show its confirmation screen. */
class InstallReceiver : BroadcastReceiver() {
    @Suppress("DEPRECATION")
    override fun onReceive(context: Context, intent: Intent) {
        when (val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -1)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
                context.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
            PackageInstaller.STATUS_SUCCESS -> { /* Android replaces the app: nothing to show */ }
            else -> {
                // Android refused or the person cancelled: say why, so the pop-up does not just sit there
                val why = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "code $status"
                MainActivity.current?.tellUpdateResult("Android did not install the update: $why")
            }
        }
    }
}
