package com.zipnow.jarvis

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

/**
 * The app tells people when a newer version exists, and opens the download. It does NOT install anything itself: Google Play Protect
 * blocks apps that download and install APKs on their own ("Harmful app blocked"). The person opens the downloaded file as with the first install.
 */
object Updater {
    /** {available, versionName, notes, mandatory, url} for the screen. */
    fun check(c: Context): JSONObject {
        val r = Api.request(c, "GET", "/api/app/version")
        val out = JSONObject().put("available", false).put("current", BuildConfig.VERSION_NAME).put("ok", r.status == 200)  // ok=false: the server did not answer (it may be waking up), so the screen tries again soon
        if (r.status != 200) return out
        val v = JSONObject(r.body)
        if (v.optBoolean("available")) Prefs.setUpdInfo(c, r.body) else Prefs.setUpdInfo(c, "")  // remembered, so the next start shows it with no waiting
        return fromServer(v, out)
    }

    private fun fromServer(v: JSONObject, out: JSONObject): JSONObject {
        if (v.optBoolean("available") && v.optInt("versionCode") > BuildConfig.VERSION_CODE) {
            out.put("available", true).put("versionName", v.optString("versionName")).put("notes", v.optString("notes"))
                .put("mandatory", v.optBoolean("mandatory")).put("url", v.optString("url")).put("versionCode", v.optInt("versionCode"))
        }
        return out
    }

    /** What the server said last time, with no network: {available, versionName, ...}. Already-installed versions are never offered again. */
    fun cached(c: Context): JSONObject {
        val out = JSONObject().put("available", false).put("current", BuildConfig.VERSION_NAME).put("ok", true)
        val raw = Prefs.updInfo(c)
        if (raw.isEmpty()) return out
        return try { fromServer(JSONObject(raw), out) } catch (e: Exception) { out }
    }

    /** Called by the background job (every ~15 minutes): when a new version exists, a notification says so, once for each version. */
    fun notifyIfNew(c: Context) {
        try {
            val u = check(c)
            val code = u.optInt("versionCode")
            if (!u.optBoolean("available") || code <= Prefs.updNotified(c)) return
            val nm = c.getSystemService(Context.NOTIFICATION_SERVICE) as android.app.NotificationManager
            if (!nm.areNotificationsEnabled()) return
            nm.createNotificationChannel(android.app.NotificationChannel("update", "App updates", android.app.NotificationManager.IMPORTANCE_DEFAULT))
            val open = android.app.PendingIntent.getActivity(c, 7, Intent(c, MainActivity::class.java).putExtra("update", true).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                android.app.PendingIntent.FLAG_IMMUTABLE or android.app.PendingIntent.FLAG_UPDATE_CURRENT)
            val n = android.app.Notification.Builder(c, "update").setSmallIcon(android.R.drawable.stat_sys_download_done).setContentTitle("A new version of Talkwise is ready")
                .setContentText("Version " + u.optString("versionName") + ". Tap to update.").setContentIntent(open).setAutoCancel(true).build()
            nm.notify(1810, n)
            Prefs.setUpdNotified(c, code)
        } catch (e: Exception) { /* the next run tries again */ }
    }

    /** Downloads the update inside the app (progress goes to onProgress), then opens the system installer. Returns "ok" or "permission". */
    fun downloadAndInstall(c: Context, url: String, onProgress: (Int) -> Unit): String {
        if (!(url.startsWith("https://") || url.startsWith("http://"))) throw IllegalArgumentException("Bad link")
        if (Build.VERSION.SDK_INT >= 26 && !c.packageManager.canRequestPackageInstalls()) {
            c.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + c.packageName)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return "permission"
        }
        val dir = File(c.cacheDir, "updates").also { it.mkdirs(); it.listFiles()?.forEach { f -> f.delete() } }
        val file = File(dir, "DTEK.apk")
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 20000; conn.readTimeout = 60000
        if (conn.responseCode != 200) throw IllegalStateException("The download failed (" + conn.responseCode + "). Try again in a minute.")
        val total = conn.contentLength.toLong()
        var done = 0L; var last = -1
        conn.inputStream.use { ins -> file.outputStream().use { out ->
            val buf = ByteArray(32768)
            while (true) {
                val n = ins.read(buf); if (n < 0) break
                out.write(buf, 0, n); done += n
                if (total > 0) { val pct = (done * 100 / total).toInt(); if (pct != last) { last = pct; onProgress(pct) } }
            }
        } }
        val uri = Uri.parse("content://" + c.packageName + ".updates/DTEK.apk")
        c.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
        return "ok"
    }
}
