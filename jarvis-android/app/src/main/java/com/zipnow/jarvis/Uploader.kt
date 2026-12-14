package com.zipnow.jarvis

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.CallLog
import android.provider.MediaStore
import org.json.JSONObject

/**
 * The automatic part. It looks for new call recordings (the ones the phone's own call recorder saved), sends each to the server, and
 * when the notes are ready it tells the person and saves the Excel, Word and PowerPoint files to their linked folder.
 *
 * Only recordings that appear AFTER the person switched this on are sent, and only audio files that look like call recordings.
 */
object Uploader {
    private const val CHANNEL = "notes"
    private val HINTS = listOf("call", "callrec", "call_rec", "callrecord", "phonerecord", "phone_record")

    class Rec(val id: Long, val uri: Uri, val name: String, val addedSec: Long, val mime: String)
    class CallInfo(val phone: String, val name: String, val direction: String, val duration: Int, val startedSec: Long = 0L)
    class Parsed(val name: String, val phone: String, val startedSec: Long)

    fun has(c: Context, p: String) = c.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED
    fun audioPermission() = if (Build.VERSION.SDK_INT >= 33) Manifest.permission.READ_MEDIA_AUDIO else Manifest.permission.READ_EXTERNAL_STORAGE

    /** One pass: send new recordings, then check the calls still being processed. Returns a short sentence for the screen. */
    fun run(c: Context, force: Boolean = false): String {
        val msg = runOnce(c, force)
        Prefs.setLastRun(c, java.text.SimpleDateFormat("d MMM HH:mm", java.util.Locale.getDefault()).format(java.util.Date()) + " - " + msg)
        return msg
    }

    private fun runOnce(c: Context, force: Boolean): String {
        if (Prefs.token(c).isEmpty()) return "Sign in first."
        if (!force && !Prefs.watching(c)) return "Automatic notes are switched off."
        if (!has(c, audioPermission())) return "Allow access to audio files so Iyampal can find your call recordings."
        val sent = scanAndSend(c)
        val ready = checkPending(c)
        return when {
            sent > 0 -> "Sent $sent call recording${if (sent == 1) "" else "s"}."
            ready > 0 -> "$ready call note${if (ready == 1) " is" else "s are"} ready."
            else -> "No new call recordings."
        }
    }

    /** Looks for new call recordings in the phone's audio library and sends them. Fast and cheap: the service runs it every few seconds. */
    fun scanAndSend(c: Context): Int {
        if (Prefs.token(c).isEmpty() || !has(c, audioPermission())) return 0
        if (Prefs.lastSeen(c) == 0L) { Prefs.setLastSeen(c, System.currentTimeMillis() / 1000); return 0 }  // first time: only recordings from NOW on, never old ones
        var sent = 0
        val scan = newRecordings(c)
        for (rec in scan.recs) {
            if (upload(c, rec)) {
                sent++
                Prefs.setLastRun(c, "Sent " + rec.name)
            }
        }
        // Move the mark past everything we are sure about. A file we are still unsure about (a call-log entry that is not written yet) stays,
        // so it is looked at again a few seconds later instead of being lost.
        val limit = if (scan.holdFrom == Long.MAX_VALUE) scan.examinedMax else minOf(scan.examinedMax, scan.holdFrom - 1)
        Prefs.setLastSeen(c, maxOf(Prefs.lastSeen(c), limit))
        return sent
    }

    fun looksLikeCall(c: Context, path: String, name: String): Boolean {
        if (Prefs.allAudio(c)) return true
        // phones record calls in voice codecs (AWB, AMR, 3GP); music and voice memos use other formats
        if (name.substringAfterLast('.', "").lowercase() in setOf("awb", "amr", "3gp", "3gpp")) return true
        val s = (path + "/" + name).lowercase()
        return HINTS.any { s.contains(it) }
    }

    class Scan(val recs: List<Rec>, val examinedMax: Long, val holdFrom: Long)

    /** Recent calls from the phone's call log: (start second, length in seconds). */
    private fun recentCalls(c: Context): List<Pair<Long, Int>> {
        if (!has(c, Manifest.permission.READ_CALL_LOG)) return emptyList()
        val out = ArrayList<Pair<Long, Int>>()
        try {
            c.contentResolver.query(
                CallLog.Calls.CONTENT_URI, arrayOf(CallLog.Calls.DATE, CallLog.Calls.DURATION),
                "${CallLog.Calls.DATE} > ? AND ${CallLog.Calls.DURATION} > 0", arrayOf((System.currentTimeMillis() - 3 * 3600 * 1000L).toString()), null,
            )?.use { cur -> while (cur.moveToNext()) out.add(Pair(cur.getLong(0) / 1000, cur.getInt(1))) }
        } catch (e: SecurityException) { /* permission taken back */ }
        return out
    }

    /**
     * True when this audio file belongs to one of those calls: it was saved when the call ended (or started), and it is about as long as the call.
     * This works for ANY folder, name or format, and a voice memo you record on your own never matches a call.
     */
    fun matchesCall(calls: List<Pair<Long, Int>>, addedSec: Long, modifiedSec: Long, fileSec: Long): Boolean {
        val fileEnd = maxOf(addedSec, modifiedSec)
        return calls.any { (start, dur) ->
            val timeOk = Math.abs(fileEnd - (start + dur)) <= 240 || Math.abs(addedSec - start) <= 120
            val lengthOk = fileSec <= 0 || Math.abs(fileSec - dur) <= maxOf(25L, (dur * 0.35).toLong())
            dur >= 5 && timeOk && lengthOk
        }
    }

    private fun newRecordings(c: Context): Scan {
        val out = ArrayList<Rec>()
        val proj = ArrayList(listOf(MediaStore.Audio.Media._ID, MediaStore.Audio.Media.DISPLAY_NAME, MediaStore.Audio.Media.DATE_ADDED,
            MediaStore.Audio.Media.SIZE, MediaStore.Audio.Media.MIME_TYPE, MediaStore.Audio.Media.DATE_MODIFIED, MediaStore.Audio.Media.DURATION))
        if (Build.VERSION.SDK_INT >= 29) { proj.add(MediaStore.Audio.Media.RELATIVE_PATH); proj.add(MediaStore.Audio.Media.IS_PENDING) }
        else proj.add(MediaStore.Audio.Media.DATA)
        val nowSec = System.currentTimeMillis() / 1000
        val calls = recentCalls(c)
        var examinedMax = Prefs.lastSeen(c)
        var holdFrom = Long.MAX_VALUE
        c.contentResolver.query(
            MediaStore.Audio.Media.EXTERNAL_CONTENT_URI, proj.toTypedArray(),
            "${MediaStore.Audio.Media.DATE_ADDED} > ?", arrayOf(Prefs.lastSeen(c).toString()),
            "${MediaStore.Audio.Media.DATE_ADDED} ASC",
        )?.use { cur ->
            val done = Prefs.uploaded(c)
            while (cur.moveToNext()) {
                val id = cur.getLong(0)
                val name = cur.getString(1) ?: "recording"
                val added = cur.getLong(2)
                val size = cur.getLong(3)
                val mime = cur.getString(4) ?: "audio/mp4"
                val modified = cur.getLong(5)
                val fileSec = cur.getLong(6) / 1000
                val path = cur.getString(7) ?: ""
                val pending = Build.VERSION.SDK_INT >= 29 && cur.getInt(8) == 1
                if (done.contains(id.toString())) { examinedMax = maxOf(examinedMax, added); continue }  // already sent
                if (pending || size <= 0 || nowSec - maxOf(added, modified) < 3) { holdFrom = minOf(holdFrom, added); continue }  // still being written
                val isCall = looksLikeCall(c, path, name) || matchesCall(calls, added, modified, fileSec)
                if (!isCall) {
                    if (nowSec - added < 150) holdFrom = minOf(holdFrom, added) else examinedMax = maxOf(examinedMax, added)  // the call log may not be written yet: look again soon
                    continue
                }
                examinedMax = maxOf(examinedMax, added)
                out.add(Rec(id, Uri.withAppendedPath(MediaStore.Audio.Media.EXTERNAL_CONTENT_URI, id.toString()), name, added, mime))
            }
        }
        return Scan(out, examinedMax, holdFrom)
    }

    /**
     * Phones put the contact's name and the time in the recording's file name: "Dhamu Anna -2611281807.awb" (name, then YYMMDDHHMM), or
     * "Call recording Dhamu Anna_261128_180700.m4a". A file named only with a number gives the phone number.
     */
    fun parseFileName(file: String): Parsed {
        var base = file.substringBeforeLast('.').trim()
        base = base.replace(Regex("(?i)^(call recording|call with|call record|recording of|recording)\\s*[-_:]?\\s*"), "")
        var started = 0L
        var name = base
        val a = Regex("^(.*?)[\\s_-]*(\\d{2})(\\d{2})(\\d{2})(\\d{2})(\\d{2})$").find(base)          // ...YYMMDDHHMM
        val b = Regex("^(.*?)[\\s_-]+(\\d{2})(\\d{2})(\\d{2})[_-](\\d{2})(\\d{2})(\\d{2})?$").find(base)  // ..._YYMMDD_HHMM(SS)
        val m = a ?: b
        if (m != null) {
            name = m.groupValues[1]
            try {
                val g = m.groupValues
                started = java.time.LocalDateTime.of(2000 + g[2].toInt(), g[3].toInt(), g[4].toInt(), g[5].toInt(), g[6].toInt())
                    .atZone(java.time.ZoneId.systemDefault()).toEpochSecond()
            } catch (e: Exception) { started = 0L }
        }
        name = name.replace('_', ' ').trim().trim('-', ' ', ':')
        val digits = name.replace(Regex("[\\s()-]"), "")
        if (digits.length >= 7 && digits.removePrefix("+").all { it.isDigit() }) return Parsed("", digits, started)
        return Parsed(if (name.any { it.isLetter() }) name else "", "", started)
    }

    /** Who the call was with, from the phone's call log (when allowed), else from digits in the recording's name. */
    fun callInfo(c: Context, fileName: String, addedSec: Long): CallInfo {
        var best: CallInfo? = null
        if (has(c, Manifest.permission.READ_CALL_LOG)) {
            try {
                c.contentResolver.query(
                    CallLog.Calls.CONTENT_URI,
                    arrayOf(CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME, CallLog.Calls.TYPE, CallLog.Calls.DATE, CallLog.Calls.DURATION),
                    "${CallLog.Calls.DATE} > ?", arrayOf(((addedSec - 6 * 3600) * 1000).toString()), "${CallLog.Calls.DATE} DESC",
                )?.use { cur ->
                    var bestGap = Long.MAX_VALUE
                    while (cur.moveToNext()) {
                        val endSec = cur.getLong(3) / 1000 + cur.getLong(4)
                        val gap = Math.abs(endSec - addedSec)
                        if (gap < bestGap && gap < 240) {
                            bestGap = gap
                            val dir = when (cur.getInt(2)) { CallLog.Calls.INCOMING_TYPE -> "incoming"; CallLog.Calls.OUTGOING_TYPE -> "outgoing"; else -> "call" }
                            best = CallInfo(cur.getString(0) ?: "", cur.getString(1) ?: "", dir, cur.getInt(4))
                        }
                    }
                }
            } catch (e: SecurityException) { /* permission taken back */ }
        }
        val parsed = parseFileName(fileName)
        val b = best
        val name = (b?.name ?: "").ifEmpty { parsed.name }
        var phone = (b?.phone ?: "").ifEmpty { parsed.phone }
        if (phone.isEmpty()) phone = lookupPhone(c, name, parsed.startedSec)   // a saved contact puts only the NAME in the file name: the number is found in the call log
        return CallInfo(phone, name, b?.direction ?: "", b?.duration ?: 0, parsed.startedSec)
    }

    /** The phone number for a recording that only has a name: the call-log entry at the time the call started, else the newest call-log entry with that saved name. Needs the call-log permission; "" when it is not found. */
    fun lookupPhone(c: Context, name: String, startedSec: Long): String {
        if (!has(c, Manifest.permission.READ_CALL_LOG) || (name.isEmpty() && startedSec <= 0)) return ""
        return try {
            var byTime = ""; var byName = ""; var bestGap = Long.MAX_VALUE
            c.contentResolver.query(CallLog.Calls.CONTENT_URI, arrayOf(CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME, CallLog.Calls.DATE), null, null, "${CallLog.Calls.DATE} DESC")?.use { cur ->
                var seen = 0
                while (cur.moveToNext() && seen++ < 600) {
                    val num = cur.getString(0) ?: ""
                    if (num.isEmpty()) continue
                    if (startedSec > 0) { val gap = Math.abs(cur.getLong(2) / 1000 - startedSec); if (gap < 240 && gap < bestGap) { bestGap = gap; byTime = num } }
                    if (byName.isEmpty() && name.isNotEmpty() && (cur.getString(1) ?: "").equals(name, ignoreCase = true)) byName = num
                }
            }
            byTime.ifEmpty { byName }
        } catch (e: Exception) { "" }
    }

    val LOCK = Any()

    fun sentNearby(c: Context, sec: Long) = Prefs.sentNames(c).any { it.startsWith("t|") && Math.abs((it.substring(2).toLongOrNull() ?: 0L) - sec) <= 60 }

    private fun upload(c: Context, rec: Rec): Boolean = synchronized(LOCK) { uploadLocked(c, rec) }

    private fun uploadLocked(c: Context, rec: Rec): Boolean {
        val dupKey = rec.name.lowercase() + "|" + sizeOf(c, rec.uri)
        if (Prefs.sentNames(c).contains(dupKey)) return false  // the folder watcher already sent this one
        // Some phones save one call twice (first under a temporary name, then renamed): a second file saved within a minute is the same call.
        if (sentNearby(c, rec.addedSec)) { Prefs.addUploaded(c, rec.id.toString()); return false }
        val info = callInfo(c, rec.name, rec.addedSec)
        val fields = mapOf(
            "contact_name" to info.name, "phone" to info.phone, "direction" to info.direction, "duration" to info.duration.toString(),
            "started_at" to java.time.Instant.ofEpochSecond(if (info.startedSec > 0) info.startedSec else rec.addedSec - info.duration).toString(),
        )
        val ext = rec.name.substringAfterLast('.', "m4a")
        val reply = c.contentResolver.openInputStream(rec.uri)?.use { Api.upload(c, "/api/app/calls", fields, it, "call.$ext", rec.mime) } ?: return false
        if (reply.status != 202) return false
        Prefs.addUploaded(c, rec.id.toString())
        Prefs.addSentName(c, dupKey)
        Prefs.addSentName(c, "t|" + rec.addedSec)
        val newId = JSONObject(reply.body).getString("id")
        Prefs.addPending(c, newId)
        remember(c, newId, rec.uri, rec.name, rec.mime, fields, 0)
        return true
    }

    /** Keeps where a sent recording came from until its notes are made, so the app can send it again by itself if the server restarts in the middle. */
    private fun remember(c: Context, id: String, uri: Uri, name: String, mime: String, fields: Map<String, String>, tries: Int) {
        try {
            try { c.contentResolver.takePersistableUriPermission(uri, android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION) } catch (e: Exception) { /* not a document address: fine */ }
            val all = JSONObject(Prefs.sources(c))
            all.put(id, JSONObject().put("uri", uri.toString()).put("name", name).put("mime", mime).put("tries", tries).put("sentAt", System.currentTimeMillis()).put("fields", JSONObject(fields as Map<*, *>)))
            while (all.length() > 40) all.remove(all.keys().next())
            Prefs.setSources(c, all.toString())
        } catch (e: Exception) { /* best effort */ }
    }

    /** Sends one remembered recording to the server again. Returns the new call id, or null when it could not be sent (no network, server down, file gone). */
    private fun sendSource(c: Context, src: JSONObject): String? {
        return try {
            val uri = Uri.parse(src.getString("uri"))
            val name = src.optString("name", "call.m4a")
            val f = src.getJSONObject("fields")
            val fields = HashMap<String, String>()
            for (k in f.keys()) fields[k] = f.optString(k)
            val ext = name.substringAfterLast('.', "m4a")
            val reply = c.contentResolver.openInputStream(uri)?.use { Api.upload(c, "/api/app/calls", fields, it, "call.$ext", src.optString("mime", "audio/mp4")) } ?: return null
            if (reply.status != 202) null else JSONObject(reply.body).getString("id")
        } catch (e: Exception) { null }
    }

    /** A call that did not finish (the server restarted, it was lost, it timed out, it stayed stuck): the same recording is sent again by itself, at most 3 times, and the old card is removed.
     *  "No speech was heard" is the one reason that is not tried again: the recording itself is silent. */
    private fun resendFailed(c: Context, id: String): Boolean {
        try {
            val all = JSONObject(Prefs.sources(c))
            val src = all.optJSONObject(id) ?: return false
            val tries = src.optInt("tries", 0)
            if (tries >= 3) return false
            val newId = sendSource(c, src) ?: return false
            Prefs.removePending(c, id)
            Prefs.addPending(c, newId)
            all.remove(id)
            Prefs.setSources(c, all.toString())
            remember(c, newId, Uri.parse(src.getString("uri")), src.optString("name", "call.m4a"), src.optString("mime", "audio/mp4"), HashMap<String, String>().also { m -> val f = src.getJSONObject("fields"); for (k in f.keys()) m[k] = f.optString(k) }, tries + 1)
            Api.request(c, "DELETE", "/api/app/calls/$id")  // the old card is not needed any more
            return true
        } catch (e: Exception) { return false }
    }

    /** Recordings that could not be sent (no network, server restarting) wait here and are sent by themselves as soon as the server answers. */
    fun hasQueued(c: Context): Boolean = try { JSONObject(Prefs.sources(c)).keys().asSequence().any { it.startsWith("queued:") } } catch (e: Exception) { false }

    private fun queue(c: Context, uri: Uri, name: String, mime: String, fields: Map<String, String>) {
        remember(c, "queued:" + System.currentTimeMillis() + "-" + name.hashCode(), uri, name, mime, fields, 0)
    }

    private fun retryQueued(c: Context) {
        try {
            val all = JSONObject(Prefs.sources(c))
            val keys = all.keys().asSequence().filter { it.startsWith("queued:") }.toList()
            for (k in keys) {
                val src = all.optJSONObject(k) ?: continue
                val tries = src.optInt("tries", 0)
                val newId = sendSource(c, src)
                val now = JSONObject(Prefs.sources(c))
                if (newId != null) {
                    now.remove(k); Prefs.setSources(c, now.toString())
                    Prefs.addPending(c, newId)
                    remember(c, newId, Uri.parse(src.getString("uri")), src.optString("name", "call.m4a"), src.optString("mime", "audio/mp4"), HashMap<String, String>().also { m -> val f = src.getJSONObject("fields"); for (x in f.keys()) m[x] = f.optString(x) }, 0)
                } else if (tries + 1 >= 12) { now.remove(k); Prefs.setSources(c, now.toString()) }  // gave up after many tries (the file is gone or unreadable)
                else { src.put("tries", tries + 1); now.put(k, src); Prefs.setSources(c, now.toString()) }
            }
        } catch (e: Exception) { /* best effort */ }
    }

    fun sizeOf(c: Context, uri: Uri): Long = try { c.contentResolver.openAssetFileDescriptor(uri, "r")?.use { it.length } ?: -1L } catch (e: Exception) { -1L }

    /** Sends a recording the person picked by hand (for phones whose recorder saves somewhere unusual). Returns the call id. */
    fun uploadPicked(c: Context, uri: Uri, name: String, phone: String, contact: String): String? {
        val mime = c.contentResolver.getType(uri) ?: "audio/mp4"
        val ext = name.substringAfterLast('.', "m4a")
        val parsed = parseFileName(name)
        val fields = mapOf(
            "contact_name" to contact.ifEmpty { parsed.name }, "phone" to phone.ifEmpty { parsed.phone.ifEmpty { lookupPhone(c, contact.ifEmpty { parsed.name }, parsed.startedSec) } }, "direction" to "", "duration" to "0",
            "started_at" to (if (parsed.startedSec > 0) java.time.Instant.ofEpochSecond(parsed.startedSec) else java.time.Instant.now()).toString(),
            "label" to name,  // the file's name: shown on the call card while it is being processed
        )
        val reply = try { c.contentResolver.openInputStream(uri)?.use { Api.upload(c, "/api/app/calls", fields, it, "call.$ext", mime) } } catch (e: Exception) { null }
        if (reply == null || reply.status != 202) { queue(c, uri, name, mime, fields); return null }  // no network or the server is restarting: kept and sent again by itself
        val id = JSONObject(reply.body).getString("id")
        Prefs.addPending(c, id)
        remember(c, id, uri, name, mime, fields, 0)
        return id
    }

    /** Checks the calls still being processed. Tells the person about each finished one and saves its files. Returns how many finished. */
    fun checkPending(c: Context): Int {
        var finished = 0
        retryQueued(c)
        for (id in Prefs.pending(c)) {
            val r = Api.request(c, "GET", "/api/app/calls/$id")
            if (r.status == 404 || r.status == 401) { Prefs.removePending(c, id); continue }
            if (r.status != 200) continue
            val call = JSONObject(r.body)
            when (call.optString("status")) {
                "processing" -> {  // stuck for over 20 minutes (the server lost it): the same recording is sent again
                    val sentAt = try { JSONObject(Prefs.sources(c)).optJSONObject(id)?.optLong("sentAt", 0L) ?: 0L } catch (e: Exception) { 0L }
                    if (sentAt > 0 && System.currentTimeMillis() - sentAt > 20 * 60 * 1000L) resendFailed(c, id)
                }
                "done" -> {
                    Prefs.removePending(c, id)
                    finished++
                    if (Prefs.autoSave(c)) saveFiles(c, id, call.optString("title"), call.optString("started_at"), call.optString("contact_name").ifEmpty { call.optString("phone") })
                    notify(c, id, "Call notes are ready", call.optString("title").ifEmpty { "Tap to see the notes and your WhatsApp message" })
                }
                "failed" -> {
                    if (!call.optString("error").contains("No speech", ignoreCase = true) && resendFailed(c, id)) continue  // sent again by itself
                    Prefs.removePending(c, id)
                    finished++
                    notify(c, id, "A call could not be processed", call.optString("error").ifEmpty { "Please try again." })
                }
            }
        }
        return finished
    }

    /** Word and PowerPoint: a new file for every call, named with its date, time and the person. Excel: one file per person ("DTEK Call Log - Name"), replaced with its newest copy. */
    fun saveFiles(c: Context, callId: String, title: String, startedAt: String, who: String) {
        val stamp = try {
            java.time.ZonedDateTime.parse(startedAt).withZoneSameInstant(java.time.ZoneId.systemDefault()).format(java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd HHmm"))
        } catch (e: Exception) { startedAt.take(10) }
        val base = Files.readable("$stamp ${who.ifEmpty { "Call" }} - ${title.ifEmpty { "Call" }}")
        for ((kind, mime) in listOf(
            "xlsx" to "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "docx" to "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "pptx" to "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )) {
            val bytes = Api.download(c, "/api/app/calls/$callId/file/$kind") ?: continue
            if (kind == "xlsx") Files.save(c, Files.readable("${Files.LOG_NAME} - ${who.ifEmpty { "Unknown contact" }}") + ".xlsx", mime, bytes, replace = true) else Files.save(c, "$base.$kind", mime, bytes)
        }
    }

    private fun notify(c: Context, callId: String, title: String, text: String) {
        if (Build.VERSION.SDK_INT >= 33 && !has(c, Manifest.permission.POST_NOTIFICATIONS)) return
        val nm = c.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Call notes", NotificationManager.IMPORTANCE_DEFAULT))
        val open = Intent(c, MainActivity::class.java).putExtra("callId", callId).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val pi = PendingIntent.getActivity(c, callId.hashCode(), open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val n = android.app.Notification.Builder(c, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_chat).setContentTitle(title).setContentText(text).setContentIntent(pi).setAutoCancel(true).build()
        nm.notify(callId.hashCode(), n)
    }

    /** The folder of the newest recording that looks like a call, as a picker address ("primary:Music/Recordings/Call Recordings"), or null. */
    fun guessRecFolder(c: Context): String? {
        if (!has(c, audioPermission())) return null
        val proj = if (Build.VERSION.SDK_INT >= 29) arrayOf(MediaStore.Audio.Media.DISPLAY_NAME, MediaStore.Audio.Media.RELATIVE_PATH)
        else arrayOf(MediaStore.Audio.Media.DISPLAY_NAME, MediaStore.Audio.Media.DATA)
        c.contentResolver.query(MediaStore.Audio.Media.EXTERNAL_CONTENT_URI, proj, null, null, "${MediaStore.Audio.Media.DATE_ADDED} DESC")?.use { cur ->
            var n = 0
            while (cur.moveToNext() && n++ < 60) {
                val name = cur.getString(0) ?: ""
                val raw = cur.getString(1) ?: ""
                if (!looksLikeCall(c, raw, name)) continue
                val rel = if (Build.VERSION.SDK_INT >= 29) raw.trimEnd('/') else raw.substringBeforeLast('/').removePrefix("/storage/emulated/0/")
                if (rel.isNotEmpty()) return "primary:$rel"
            }
        }
        return null
    }

    /** Everything Troubleshoot shows: what the phone has, what Iyampal can see, and what the last check did. */
    fun diagnose(c: Context): JSONObject {
        val out = JSONObject()
        out.put("watching", Prefs.watching(c)).put("allAudio", Prefs.allAudio(c)).put("lastRun", Prefs.lastRun(c))
            .put("lastSeen", Prefs.lastSeen(c)).put("uploaded", Prefs.uploaded(c).size).put("pending", Prefs.pending(c).size)
            .put("hasAudioPermission", has(c, audioPermission())).put("hasCallLog", has(c, Manifest.permission.READ_CALL_LOG))
            .put("brand", Build.MANUFACTURER).put("model", Build.MODEL).put("sdk", Build.VERSION.SDK_INT)
        val files = org.json.JSONArray()
        if (has(c, audioPermission())) {
            val proj = ArrayList(listOf(MediaStore.Audio.Media.DISPLAY_NAME, MediaStore.Audio.Media.DATE_ADDED, MediaStore.Audio.Media.SIZE))
            if (Build.VERSION.SDK_INT >= 29) proj.add(MediaStore.Audio.Media.RELATIVE_PATH) else proj.add(MediaStore.Audio.Media.DATA)
            proj.add(MediaStore.Audio.Media.DATE_MODIFIED); proj.add(MediaStore.Audio.Media.DURATION)
            val calls = recentCalls(c)
            c.contentResolver.query(MediaStore.Audio.Media.EXTERNAL_CONTENT_URI, proj.toTypedArray(), null, null, "${MediaStore.Audio.Media.DATE_ADDED} DESC")?.use { cur ->
                var n = 0
                while (cur.moveToNext() && n < 8) {
                    val name = cur.getString(0) ?: ""
                    val path = (cur.getString(3) ?: "").substringBeforeLast('/', cur.getString(3) ?: "")
                    files.put(JSONObject().put("name", name).put("path", path).put("added", cur.getLong(1)).put("size", cur.getLong(2))
                        .put("call", looksLikeCall(c, cur.getString(3) ?: "", name) || matchesCall(calls, cur.getLong(1), cur.getLong(4), cur.getLong(5) / 1000)).put("newer", cur.getLong(1) > Prefs.lastSeen(c)))
                    n++
                }
            }
        }
        out.put("files", files)
        var calls = 0
        if (has(c, Manifest.permission.READ_CALL_LOG)) {
            try {
                c.contentResolver.query(CallLog.Calls.CONTENT_URI, arrayOf(CallLog.Calls.DATE), "${CallLog.Calls.DATE} > ?", arrayOf((Prefs.lastSeen(c) * 1000).toString()), null)?.use { calls = it.count }
            } catch (e: SecurityException) { /* taken back */ }
        }
        out.put("callsSinceStart", calls)
        return out
    }
}
