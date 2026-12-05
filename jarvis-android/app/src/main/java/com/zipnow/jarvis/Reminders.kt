package com.zipnow.jarvis

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import org.json.JSONObject

/**
 * Reminders on the phone (no server needed): a promise that is due, the follow-up to send within an hour of a call, the chase two days after a quote,
 * an appointment, the Monday summary. They survive a restart of the phone. Tapping one opens that call (or the weekly summary) in Talkwise.
 */
object Reminders {
    private fun all(c: Context): JSONObject = try { JSONObject(Prefs.remindersJson(c)) } catch (e: Exception) { JSONObject() }

    private fun intent(c: Context, id: String, r: JSONObject) = PendingIntent.getBroadcast(
        c, id.hashCode(), Intent(c, ReminderReceiver::class.java).putExtra("id", id).putExtra("title", r.optString("title")).putExtra("text", r.optString("text"))
            .putExtra("callId", r.optString("callId")).putExtra("open", r.optString("open")),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    /** Set (or replace) one reminder. A time in the past is ignored. */
    fun schedule(c: Context, id: String, title: String, text: String, atMs: Long, callId: String = "", open: String = "") {
        if (atMs <= System.currentTimeMillis() + 5_000) { cancel(c, id); return }
        val r = JSONObject().put("title", title).put("text", text).put("at", atMs).put("callId", callId).put("open", open)
        Prefs.setRemindersJson(c, all(c).put(id, r).toString())
        arm(c, id, r)
    }

    private fun arm(c: Context, id: String, r: JSONObject) {
        val am = c.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        try { am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, r.getLong("at"), intent(c, id, r)) } catch (e: Exception) { android.util.Log.w("DTEK", "Could not set a reminder: ${e.message}") }
    }

    fun cancel(c: Context, id: String) {
        val a = all(c)
        val r = a.optJSONObject(id) ?: JSONObject()
        a.remove(id)
        Prefs.setRemindersJson(c, a.toString())
        try { (c.getSystemService(Context.ALARM_SERVICE) as AlarmManager).cancel(intent(c, id, r)) } catch (e: Exception) { }
    }

    /** After the phone restarts every alarm is gone: set the ones still in the future again. */
    fun restoreAll(c: Context) {
        val a = all(c)
        val now = System.currentTimeMillis()
        val keys = a.keys().asSequence().toList()
        for (id in keys) {
            val r = a.optJSONObject(id) ?: continue
            if (r.optLong("at") > now) arm(c, id, r) else a.remove(id)
        }
        Prefs.setRemindersJson(c, a.toString())
    }
}

class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra("id") ?: return
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel("reminders", "Reminders", NotificationManager.IMPORTANCE_DEFAULT))
        val open = Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        intent.getStringExtra("callId")?.takeIf { it.isNotEmpty() }?.let { open.putExtra("callId", it) }
        intent.getStringExtra("open")?.takeIf { it.isNotEmpty() }?.let { open.putExtra("open", it) }
        val pi = PendingIntent.getActivity(context, id.hashCode(), open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(context, "reminders").setSmallIcon(android.R.drawable.ic_popup_reminder).setContentTitle(intent.getStringExtra("title") ?: "Talkwise reminder")
            .setContentText(intent.getStringExtra("text") ?: "").setStyle(Notification.BigTextStyle().bigText(intent.getStringExtra("text") ?: "")).setContentIntent(pi).setAutoCancel(true).build()
        nm.notify(id.hashCode(), n)
        val a = try { JSONObject(Prefs.remindersJson(context)) } catch (e: Exception) { JSONObject() }
        a.remove(id)
        Prefs.setRemindersJson(context, a.toString())
    }
}
