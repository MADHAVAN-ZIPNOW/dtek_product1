package com.zipnow.jarvis

import android.content.Context
import android.content.Intent
import android.net.Uri
import org.json.JSONObject

/**
 * The app tells people when a newer version exists, and opens the download. It does NOT install anything itself: Google Play Protect
 * blocks apps that download and install APKs on their own ("Harmful app blocked"). The person opens the downloaded file as with the first install.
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

    /** Opens the APK link in the browser, which downloads it. */
    fun openDownload(c: Context, url: String) {
        if (!(url.startsWith("https://") || url.startsWith("http://"))) throw IllegalArgumentException("Bad link")
        c.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
}
