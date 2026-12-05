package com.zipnow.jarvis

import android.accessibilityservice.AccessibilityService
import android.app.Notification
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.content.ComponentName
import android.content.Context
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONArray
import org.json.JSONObject

/**
 * WhatsApp voice-message FILES have no name in them (PTT-20261205-WA0001.opus), but the notification WhatsApp shows when the message arrives carries the
 * chat's name exactly as the person saved it. This service remembers (name, time) for each WhatsApp notification that looks like a voice message,
 * and FolderWatcher matches the voice file to the closest one, so the voice message goes to that person's own Excel instead of "unknown".
 * Only the chat name and the time are kept (never the message text), only for WhatsApp, only on this phone, and only for a short while.
 */
class WaNotifications : NotificationListenerService() {
    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        val n = sbn ?: return
        if (n.packageName != "com.whatsapp" && n.packageName != "com.whatsapp.w4b") return
        if ((n.notification.flags and Notification.FLAG_GROUP_SUMMARY) != 0) return
        val ex = n.notification.extras ?: return
        val title = (ex.getCharSequence(Notification.EXTRA_CONVERSATION_TITLE) ?: ex.getCharSequence(Notification.EXTRA_TITLE))?.toString() ?: return
        val text = ex.getCharSequence(Notification.EXTRA_TEXT)?.toString() ?: ""
        if (!WaNames.looksLikeVoice(text)) return
        WaNames.remember(applicationContext, WaNames.cleanTitle(title), n.postTime)
    }
}

/** Sees which WhatsApp chat is open (the name at the top of the screen) and nothing else. A voice message you send is filed under the chat that was open when you sent it. */
class WaChatService : AccessibilityService() {
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        val pkg = event?.packageName?.toString() ?: return
        if (pkg != "com.whatsapp" && pkg != "com.whatsapp.w4b") return
        val root = rootInActiveWindow ?: return
        try {
            val nodes: List<AccessibilityNodeInfo> = root.findAccessibilityNodeInfosByViewId("$pkg:id/conversation_contact_name")
            val name = nodes.firstOrNull()?.text?.toString()?.trim().orEmpty()
            if (name.isNotEmpty()) WaNames.chatOpen(applicationContext, WaNames.cleanTitle(name), System.currentTimeMillis())
        } catch (e: Exception) { /* a screen that has no chat title (the chat list, settings): nothing to remember */ }
    }
    override fun onInterrupt() {}
}

object WaNames {
    private const val KEEP_MS = 3L * 60 * 60 * 1000  // a voice message is saved within minutes of its notification; older ones are forgotten
    private val LOCK = Any()

    /** Is notification access switched on for Talkwise? */
    fun allowed(c: Context): Boolean = try {
        Settings.Secure.getString(c.contentResolver, "enabled_notification_listeners")?.contains(ComponentName(c, WaNotifications::class.java).flattenToString()) == true
    } catch (e: Exception) { false }

    /** WhatsApp writes a voice message as "🎤 0:07" or "🎤 Voice message (0:07)" in every language; the microphone sign and the length are the same everywhere. */
    fun looksLikeVoice(text: String): Boolean =
        text.contains("🎤") || text.contains("voice message", true) || text.contains("audio", true) || Regex("""^\W*\(?\d{1,2}:\d{2}\)?\W*$""").containsMatchIn(text.trim())

    /** A group notification title can read "Family (3 messages)": keep only the chat's name. */
    fun cleanTitle(title: String): String = title.replace(Regex("""\s*\(\d+\s+[^)]*\)\s*$"""), "").trim().take(80)

    /** Is the "which chat is open" reader switched on? */
    fun chatAllowed(c: Context): Boolean = try {
        Settings.Secure.getString(c.contentResolver, "enabled_accessibility_services")?.contains(ComponentName(c, WaChatService::class.java).flattenToString()) == true
    } catch (e: Exception) { false }

    private val chats = ArrayList<Pair<Long, String>>()  // (when the chat title was seen, chat name), kept in memory only, last 2 hours

    fun chatOpen(c: Context, name: String, atMs: Long) = synchronized(LOCK) {
        chats.add(Pair(atMs, name))
        while (chats.size > 400 || (chats.isNotEmpty() && atMs - chats[0].first > 2 * 60 * 60_000L)) chats.removeAt(0)
    }

    /** The chat that was open at [fileMs]: the last title seen up to 3 seconds after the file was saved, if it was seen within 3 minutes before. "" when WhatsApp was not on screen. */
    fun chatAt(fileMs: Long): String = synchronized(LOCK) {
        val hit = chats.lastOrNull { it.first <= fileMs + 3_000 }
        if (hit != null && fileMs - hit.first <= 3 * 60_000L) hit.second else ""
    }

    private fun sp(c: Context) = c.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    private fun load(c: Context): JSONArray = try { JSONArray(sp(c).getString("waNames", "[]")) } catch (e: Exception) { JSONArray() }

    fun remember(c: Context, name: String, atMs: Long) {
        if (name.isEmpty()) return
        synchronized(LOCK) {
            val now = System.currentTimeMillis()
            val out = JSONArray()
            val old = load(c)
            for (i in 0 until old.length()) { val o = old.getJSONObject(i); if (now - o.getLong("t") < KEEP_MS) out.put(o) }
            out.put(JSONObject().put("t", atMs).put("n", name).put("u", false))
            sp(c).edit().putString("waNames", out.toString()).apply()
        }
    }

    /** True when there is a notification this voice file can be matched with (or when none could ever come because notification access is off, nothing is awaited). */
    fun awaiting(c: Context, fileMs: Long, sent: Boolean): Boolean {
        if (System.currentTimeMillis() - fileMs >= 20_000) return false
        if (sent) return false  // the open chat is already known
        return allowed(c) && chatAt(fileMs).isEmpty() && synchronized(LOCK) { closest(load(c), fileMs) < 0 }
    }

    private fun closest(arr: JSONArray, fileMs: Long): Int {
        var best = -1
        var gap = Long.MAX_VALUE
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            if (o.getBoolean("u")) continue
            val d = fileMs - o.getLong("t")
            if (d < -5_000 || d > 10 * 60_000L) continue
            if (Math.abs(d) < gap) { gap = Math.abs(d); best = i }
        }
        return best
    }

    /**
     * The chat name for a RECEIVED voice file saved at [fileMs]: the closest not-yet-used voice notification from up to 10 minutes before the file
     * was saved. Each notification is used once, so two voice messages from two people get two names. "" when there is none (then the owner picks the person later).
     */
    fun take(c: Context, fileMs: Long): String = synchronized(LOCK) {
        val arr = load(c)
        val best = closest(arr, fileMs)
        if (best < 0) return ""
        val o = arr.getJSONObject(best)
        o.put("u", true)
        sp(c).edit().putString("waNames", arr.toString()).apply()
        o.getString("n")
    }
}
