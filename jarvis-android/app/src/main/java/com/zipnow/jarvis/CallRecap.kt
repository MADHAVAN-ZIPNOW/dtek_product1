package com.zipnow.jarvis

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.provider.CallLog
import android.provider.Settings
import android.telephony.TelephonyManager
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject
import java.net.URLEncoder

/**
 * When a call rings (or you dial) and the number belongs to someone you have talked to before, a small card appears over the call screen: who they are, what is
 * still open, and a line to start with. Android only: it needs "Display over other apps" and the phone-state permission, both allowed by the person in Settings.
 */
class CallRecapReceiver : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        if (i.action != TelephonyManager.ACTION_PHONE_STATE_CHANGED) return
        // A call just ended: wake the upload even when the app is closed (this receiver runs without the app), so the notes start at once
        if (i.getStringExtra(TelephonyManager.EXTRA_STATE) == TelephonyManager.EXTRA_STATE_IDLE && Prefs.watching(c) && Prefs.token(c).isNotEmpty()) {
            try { Jobs.afterCall(c.applicationContext) } catch (e: Exception) { /* the 15-minute job is the backup */ }
        }
        if (!Prefs.recapOnCall(c) || Prefs.token(c).isEmpty() || !Settings.canDrawOverlays(c)) return
        val state = i.getStringExtra(TelephonyManager.EXTRA_STATE) ?: return
        @Suppress("DEPRECATION") val number = i.getStringExtra(TelephonyManager.EXTRA_INCOMING_NUMBER)
        when (state) {
            TelephonyManager.EXTRA_STATE_RINGING -> {
                last = "ringing"
                if (!number.isNullOrEmpty() && number != shownFor) { shownFor = number; lookup(c, number) }  // the number often arrives in a second broadcast
            }
            TelephonyManager.EXTRA_STATE_OFFHOOK -> {
                if (last != "ringing") outgoing(c)  // I dialled: the number is the newest outgoing entry of the call log
                last = "offhook"
            }
            TelephonyManager.EXTRA_STATE_IDLE -> { last = "idle"; shownFor = ""; RecapOverlay.hide(c.applicationContext) }
        }
    }

    private fun lookup(c: Context, number: String) {
        val app = c.applicationContext
        val pending = goAsync()
        Thread {
            try {
                val r = Api.request(app, "GET", "/api/app/pro/clients/lookup?fast=1&phone=" + URLEncoder.encode(number, "UTF-8"))
                if (r.status == 200) RecapOverlay.show(app, JSONObject(r.body))  // 404 = nobody you have talked to: nothing is shown
            } catch (e: Exception) { /* no pop-up this time */ } finally { pending.finish() }
        }.start()
    }

    private fun outgoing(c: Context) {
        val app = c.applicationContext
        if (!Uploader.has(app, android.Manifest.permission.READ_CALL_LOG)) return
        val pending = goAsync()
        Thread {
            try {
                Thread.sleep(1500)  // the call log entry is written a moment after dialling
                app.contentResolver.query(CallLog.Calls.CONTENT_URI, arrayOf(CallLog.Calls.NUMBER), "${CallLog.Calls.TYPE} = ? AND ${CallLog.Calls.DATE} > ?",
                    arrayOf(CallLog.Calls.OUTGOING_TYPE.toString(), (System.currentTimeMillis() - 20_000).toString()), "${CallLog.Calls.DATE} DESC LIMIT 1")?.use {
                    if (it.moveToFirst()) it.getString(0)?.takeIf { n -> n.isNotEmpty() }?.let { n -> if (n != shownFor) { shownFor = n; lookupNow(app, n) } }
                }
            } catch (e: Exception) { /* no pop-up this time */ } finally { pending.finish() }
        }.start()
    }

    private fun lookupNow(app: Context, number: String) {
        val r = Api.request(app, "GET", "/api/app/pro/clients/lookup?fast=1&phone=" + URLEncoder.encode(number, "UTF-8"))
        if (r.status == 200) RecapOverlay.show(app, JSONObject(r.body))
    }

    companion object {
        @Volatile var last = "idle"
        @Volatile var shownFor = ""
    }
}

object RecapOverlay {
    private var view: View? = null

    fun show(c: Context, j: JSONObject) {
        Handler(Looper.getMainLooper()).post {
            try {
                hide(c)
                val wm = c.getSystemService(Context.WINDOW_SERVICE) as WindowManager
                val d = c.resources.displayMetrics.density
                fun px(v: Int) = (v * d).toInt()
                fun text(t: String, size: Float, color: Int, bold: Boolean = false) = TextView(c).apply { this.text = t; textSize = size; setTextColor(color); if (bold) setTypeface(null, Typeface.BOLD); setPadding(0, px(2), 0, px(2)) }
                val recap = j.optJSONObject("recap") ?: JSONObject()
                val card = LinearLayout(c).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(px(16), px(14), px(16), px(12))
                    background = GradientDrawable().apply { setColor(Color.parseColor("#F2101A3A")); cornerRadius = px(18).toFloat() }
                }
                card.addView(text(j.optString("name"), 19f, Color.WHITE, true))
                recap.optString("headline").takeIf { it.isNotEmpty() }?.let { card.addView(text(it, 14f, Color.parseColor("#C8D4F0"))) }
                val open = recap.optJSONArray("open_items")
                if (open != null && open.length() > 0) {
                    card.addView(text("Still open", 12f, Color.parseColor("#FFB62E"), true))
                    for (n in 0 until minOf(3, open.length())) card.addView(text("• " + open.getString(n), 14f, Color.WHITE))
                }
                val promises = j.optJSONArray("promises")
                if (promises != null && promises.length() > 0 && (open == null || open.length() == 0)) {
                    card.addView(text("Promises not done", 12f, Color.parseColor("#FFB62E"), true))
                    for (n in 0 until minOf(3, promises.length())) card.addView(text("• " + promises.getJSONObject(n).optString("what"), 14f, Color.WHITE))
                }
                recap.optString("opening").takeIf { it.isNotEmpty() }?.let { card.addView(text("Start with: " + it, 13f, Color.parseColor("#9FD0FF"))) }
                val row = LinearLayout(c).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.END; setPadding(0, px(8), 0, 0) }
                row.addView(text("OPEN Iyampal", 13f, Color.parseColor("#6EA8FF"), true).apply {
                    setPadding(px(12), px(6), px(12), px(6))
                    setOnClickListener {
                        hide(c)
                        try { c.startActivity(Intent(c, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP).putExtra("open", "client:" + j.optString("key"))) } catch (e: Exception) { }
                    }
                })
                row.addView(text("CLOSE", 13f, Color.WHITE, true).apply { setPadding(px(12), px(6), px(12), px(6)); setOnClickListener { hide(c) } })
                card.addView(row)
                val lp = WindowManager.LayoutParams(
                    c.resources.displayMetrics.widthPixels - px(24), WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL, PixelFormat.TRANSLUCENT,
                ).apply { gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL; y = px(70) }
                wm.addView(card, lp)
                view = card
                card.postDelayed({ hide(c) }, 25_000)
            } catch (e: Exception) { android.util.Log.w("DTEK", "Could not show the call recap: ${e.message}") }
        }
    }

    fun hide(c: Context) {
        val v = view ?: return
        view = null
        try { (c.getSystemService(Context.WINDOW_SERVICE) as WindowManager).removeView(v) } catch (e: Exception) { }
    }
}
