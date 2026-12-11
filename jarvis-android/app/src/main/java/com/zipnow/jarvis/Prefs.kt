package com.zipnow.jarvis

import android.content.Context
import android.content.SharedPreferences

/** Everything the app remembers on this phone. Nothing here leaves the phone except what you send to your own server. */
object Prefs {
    private fun sp(c: Context): SharedPreferences = c.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    fun server(c: Context): String = sp(c).getString("server", null) ?: BuildConfig.DEFAULT_SERVER
    fun setServer(c: Context, url: String) = sp(c).edit().putString("server", url.trim().trimEnd('/')).apply()

    fun token(c: Context): String = sp(c).getString("token", "") ?: ""
    fun user(c: Context): String = sp(c).getString("user", "") ?: ""
    fun setSession(c: Context, token: String, userJson: String) = sp(c).edit().putString("token", token).putString("user", userJson).apply()
    fun signOut(c: Context) = sp(c).edit().remove("token").remove("user").remove("pending").apply()

    /** The folder the person linked (any Drive, OneDrive, Dropbox or phone folder they picked) for the Excel, Word and PowerPoint files. */
    fun folder(c: Context): String = sp(c).getString("folder", "") ?: ""
    fun setFolder(c: Context, uri: String) = sp(c).edit().putString("folder", uri).apply()

    fun autoSave(c: Context): Boolean = sp(c).getBoolean("autoSave", true)
    fun setAutoSave(c: Context, on: Boolean) = sp(c).edit().putBoolean("autoSave", on).apply()

    /** Watch for new call recordings. Off until the person finishes setup, and they can turn it off any time. */
    /** The recap card over the call screen when a known person rings (needs two permissions the person allows in Settings). */
    fun recapOnCall(c: Context): Boolean = sp(c).getBoolean("recapOnCall", false)
    fun setRecapOnCall(c: Context, on: Boolean) = sp(c).edit().putBoolean("recapOnCall", on).apply()

    /** Reminders set from the call cards (id -> title, text, time), kept so they can be set again after a restart of the phone. */
    fun remindersJson(c: Context): String = sp(c).getString("reminders", "{}") ?: "{}"
    fun setRemindersJson(c: Context, json: String) = sp(c).edit().putString("reminders", json).apply()

    /** The newest version the server last said it has (so the app can show "update ready" the moment it opens), and the version already announced in a notification. */
    fun updInfo(c: Context): String = sp(c).getString("updInfo", "") ?: ""
    fun setUpdInfo(c: Context, json: String) = sp(c).edit().putString("updInfo", json).apply()
    fun updNotified(c: Context): Int = sp(c).getInt("updNotified", 0)
    fun setUpdNotified(c: Context, code: Int) = sp(c).edit().putInt("updNotified", code).apply()

    /** Hands-free Talkwise ("Hi Talkwise"): is it on, and what was said last. */
    fun assist(c: Context): Boolean = sp(c).getBoolean("assist", false)
    fun setAssist(c: Context, on: Boolean) = sp(c).edit().putBoolean("assist", on).apply()
    fun assistTamil(c: Context): Boolean = sp(c).getBoolean("assistTamil", true)
    fun setAssistTamil(c: Context, ok: Boolean) = sp(c).edit().putBoolean("assistTamil", ok).apply()
    fun assistLast(c: Context): String = sp(c).getString("assistLast", "") ?: ""
    fun setAssistLast(c: Context, text: String) = sp(c).edit().putString("assistLast", text).apply()

    /** Waiter mode: is a shift on (the phone listens for orders), what it heard last, and the Bluetooth printer. */
    fun shift(c: Context): Boolean = sp(c).getBoolean("shift", false)
    fun setShift(c: Context, on: Boolean) = sp(c).edit().putBoolean("shift", on).apply()
    fun shiftLast(c: Context): String = sp(c).getString("shiftLast", "") ?: ""
    fun shiftLastAt(c: Context): Long = sp(c).getLong("shiftLastAt", 0L)
    fun setShiftLast(c: Context, text: String) = sp(c).edit().putString("shiftLast", text).putLong("shiftLastAt", System.currentTimeMillis()).apply()
    fun printerName(c: Context): String = sp(c).getString("printerName", "") ?: ""
    fun printerAddress(c: Context): String = sp(c).getString("printerAddress", "") ?: ""
    fun setPrinter(c: Context, name: String, address: String) = sp(c).edit().putString("printerName", name).putString("printerAddress", address).apply()

    /** Sharing location with the people the owner connected with (each person can also be paused one by one). */
    fun sharing(c: Context): Boolean = sp(c).getBoolean("sharing", false)
    fun setSharing(c: Context, on: Boolean) = sp(c).edit().putBoolean("sharing", on).apply()

    fun watching(c: Context): Boolean = sp(c).getBoolean("watching", false)
    fun setWatching(c: Context, on: Boolean) = sp(c).edit().putBoolean("watching", on).apply()

    /** Only recordings that appear AFTER this moment (seconds) are sent: old recordings are never uploaded behind your back. */
    fun lastSeen(c: Context): Long = sp(c).getLong("lastSeen", 0L)
    fun setLastSeen(c: Context, seconds: Long) = sp(c).edit().putLong("lastSeen", seconds).apply()

    /** What the last automatic check did, shown in Troubleshoot. */
    fun lastRun(c: Context): String = sp(c).getString("lastRun", "") ?: ""
    fun setLastRun(c: Context, text: String) = sp(c).edit().putString("lastRun", text).apply()

    /** Off by default. When on, every new audio file counts as a call (for phones whose recorder saves under an unusual name). */
    fun allAudio(c: Context): Boolean = sp(c).getBoolean("allAudio", false)
    fun setAllAudio(c: Context, on: Boolean) = sp(c).edit().putBoolean("allAudio", on).apply()

    /** The folder where THIS phone's call recorder saves recordings, chosen by the person (it differs by phone). */
    fun recFolder(c: Context): String = sp(c).getString("recFolder", "") ?: ""
    fun setRecFolder(c: Context, uri: String) = sp(c).edit().putString("recFolder", uri).putLong("recBaseline", System.currentTimeMillis() / 1000).apply()
    /** Only files modified after this moment (seconds) are sent: recordings that were already there are never uploaded. */
    fun recBaseline(c: Context): Long = sp(c).getLong("recBaseline", 0L)

    /** The folder where WhatsApp saves voice notes (received and sent). Chosen once by the person. */
    fun waFolder(c: Context): String = sp(c).getString("waFolder", "") ?: ""
    fun setWaFolder(c: Context, uri: String) = sp(c).edit().putString("waFolder", uri).putLong("waBaseline", System.currentTimeMillis() / 1000).apply()
    /** Automatic WhatsApp pick-up (all-files access): only voice messages that arrive after this moment (seconds) are sent. */
    fun waAutoBaseline(c: Context): Long = sp(c).getLong("waAutoBaseline", 0L)
    fun setWaAutoBaseline(c: Context, sec: Long) = sp(c).edit().putLong("waAutoBaseline", sec).apply()
    fun waBaseline(c: Context): Long = sp(c).getLong("waBaseline", 0L)

    /** Look at that folder every few seconds (a small always-on notification, and a little more battery). */
    fun recWatch(c: Context): Boolean = sp(c).getBoolean("recWatch", true)
    fun setRecWatch(c: Context, on: Boolean) = sp(c).edit().putBoolean("recWatch", on).apply()

    fun sentNames(c: Context): Set<String> = set(c, "sentNames")
    fun addSentName(c: Context, key: String) = putSet(c, "sentNames", set(c, "sentNames").also { it.add(key) })

    fun uploadedDocs(c: Context): Set<String> = set(c, "uploadedDocs")
    fun addUploadedDoc(c: Context, key: String) = putSet(c, "uploadedDocs", set(c, "uploadedDocs").also { it.add(key) })

    private fun set(c: Context, key: String): MutableSet<String> = HashSet(sp(c).getStringSet(key, emptySet()) ?: emptySet())
    private fun putSet(c: Context, key: String, v: Set<String>) = sp(c).edit().putStringSet(key, v).apply()

    fun uploaded(c: Context): Set<String> = set(c, "uploaded")
    fun addUploaded(c: Context, id: String) = putSet(c, "uploaded", set(c, "uploaded").also { it.add(id) })

    /** Where each sent-but-unfinished recording came from (call id -> file address, name, type, details, tries), so it can be sent again if the server restarts while making its notes. */
    fun sources(c: Context): String = sp(c).getString("pendingSrc", "{}") ?: "{}"
    fun setSources(c: Context, json: String) = sp(c).edit().putString("pendingSrc", json).apply()

    /** Calls sent but not finished yet; the app tells you when each one is ready. */
    fun pending(c: Context): Set<String> = set(c, "pending")
    fun addPending(c: Context, callId: String) = putSet(c, "pending", set(c, "pending").also { it.add(callId) })
    fun removePending(c: Context, callId: String) = putSet(c, "pending", set(c, "pending").also { it.remove(callId) })
}
