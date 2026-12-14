package com.zipnow.jarvis

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.IBinder
import java.io.File
import android.provider.DocumentsContract
import org.json.JSONObject

/**
 * Watches the folder the person chose (where their phone saves call recordings) and sends each NEW recording.
 * A recording is sent only after its size has stopped changing for a few seconds (the recorder has finished writing it).
 */
object FolderWatcher {
    class Doc(val id: String, val name: String, val mime: String, val modified: Long, val size: Long, val uri: Uri, val sent: Boolean = false)

    private val sizes = HashMap<String, Pair<Long, Long>>()  // key -> (size, when this size was first seen)
    private val failedAt = HashMap<String, Long>()
    private val nameFor = HashMap<String, String>()  // voice file key -> the chat name WhatsApp's notification gave it
    private val EXT = setOf("m4a", "mp3", "aac", "wav", "amr", "ogg", "opus", "3gp", "3gpp", "mp4", "flac", "awb")

    fun treeUri(c: Context): Uri? = Prefs.recFolder(c).takeIf { it.isNotEmpty() }?.let { Uri.parse(it) }
    fun waTree(c: Context): Uri? = Prefs.waFolder(c).takeIf { it.isNotEmpty() }?.let { Uri.parse(it) }

    fun waName(c: Context): String {
        val tree = waTree(c) ?: return ""
        return try { DocumentsContract.getTreeDocumentId(tree).substringAfterLast('/').ifEmpty { "WhatsApp" } } catch (e: Exception) { "Chosen folder" }
    }

    fun folderName(c: Context): String {
        val tree = treeUri(c) ?: return ""
        return try { DocumentsContract.getTreeDocumentId(tree).substringAfter(':').ifEmpty { "Storage" } } catch (e: Exception) { "Chosen folder" }
    }

    private fun list(c: Context, tree: Uri): List<Doc> {
        val out = ArrayList<Doc>()
        fun walk(parentId: String, depth: Int, sent: Boolean) {
            val kids = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId)
            c.contentResolver.query(
                kids,
                arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME, DocumentsContract.Document.COLUMN_MIME_TYPE,
                    DocumentsContract.Document.COLUMN_LAST_MODIFIED, DocumentsContract.Document.COLUMN_SIZE),
                null, null, null,
            )?.use { cur ->
                while (cur.moveToNext()) {
                    val id = cur.getString(0)
                    val mime = cur.getString(2) ?: ""
                    if (mime == DocumentsContract.Document.MIME_TYPE_DIR) { if (depth < 3) walk(id, depth + 1, sent || (cur.getString(1) ?: "").equals("Sent", true)) }
                    else out.add(Doc(id, cur.getString(1) ?: "", mime, cur.getLong(3), cur.getLong(4), DocumentsContract.buildDocumentUriUsingTree(tree, id), sent))
                }
            }
        }
        walk(DocumentsContract.getTreeDocumentId(tree), 0, false)
        return out
    }

    private fun isAudio(d: Doc) = d.mime.startsWith("audio/") || d.mime.startsWith("video/") || d.name.substringAfterLast('.', "").lowercase() in EXT

    /** One look at the folders (call recordings, and WhatsApp voice notes). Returns how many recordings were sent. */
    fun pollOnce(c: Context): Int {
        if (Prefs.token(c).isEmpty() || !Prefs.watching(c)) return 0
        var n = 0
        treeUri(c)?.let { n += pollTree(c, it, false) }
        if (waAutoAllowed(c)) n += pollWaAuto(c)
        waTree(c)?.let { n += pollTree(c, it, true) }
        return n
    }

    private fun pollTree(c: Context, tree: Uri, whatsapp: Boolean): Int {
        if (!whatsapp && Prefs.recBaseline(c) == 0L) { Prefs.setRecFolder(c, Prefs.recFolder(c)); return 0 }  // sets the baseline to now: only NEW recordings
        if (whatsapp && Prefs.waBaseline(c) == 0L) { Prefs.setWaFolder(c, Prefs.waFolder(c)); return 0 }
        val baseline = if (whatsapp) Prefs.waBaseline(c) else Prefs.recBaseline(c)
        val done = Prefs.uploadedDocs(c)
        val now = System.currentTimeMillis()
        var sent = 0
        val docs = try { list(c, tree) } catch (e: Exception) { return 0 }  // permission taken back or folder gone
        for (d in docs) {
            if (!isAudio(d) || d.size <= 0 || d.modified / 1000 <= baseline) continue
            val key = d.id + "|" + d.modified
            if (done.contains(key)) continue
            if ((failedAt[key] ?: 0L) + 60_000 > now) continue  // after a failed try, wait a minute
            if (whatsapp) { if (now - d.modified < 3_000) continue }
            else {
                val seen = sizes[key]
                if (seen == null || seen.first != d.size) { sizes[key] = Pair(d.size, now); continue }  // new or still growing
                if (now - seen.second < 3_000) continue
            }
            if (send(c, d, key, whatsapp)) sent++ else failedAt[key] = now
        }
        return sent
    }

    private fun send(c: Context, d: Doc, key: String, whatsapp: Boolean): Boolean = synchronized(Uploader.LOCK) { if (whatsapp) sendWhatsApp(c, d, key) else sendLocked(c, d, key) }

    /** A WhatsApp voice message (received, or sent by the person): the same notes, with Via = WhatsApp audio. WhatsApp does not say who it was with, so the contact stays empty. */
    private fun sendWhatsApp(c: Context, d: Doc, key: String): Boolean =
        uploadWhatsApp(c, d.name, d.mime, d.modified / 1000, d.sent, d.size, key) { c.contentResolver.openInputStream(d.uri) }

    private fun uploadWhatsApp(c: Context, name: String, mime: String, modifiedSec: Long, sent: Boolean, size: Long, key: String, open: () -> java.io.InputStream?): Boolean {
        val dupKey = "wa|" + name.lowercase() + "|" + size  // the same message seen through two routes is sent once
        if (Prefs.sentNames(c).contains(dupKey)) { Prefs.addUploadedDoc(c, key); return false }
        // WhatsApp's own notification said who the voice message came from (the name as saved in the phone); a message the person sent has no notification
        val who = nameFor.getOrPut(key) {
            val fileMs = modifiedSec * 1000
            // received: WhatsApp's notification names the sender (no notification when that chat is open, so then the open chat); sent: the chat that was open
            if (sent) WaNames.chatAt(fileMs) else WaNames.take(c, fileMs).ifEmpty { WaNames.chatAt(fileMs) }
        }  // kept per file, so a failed try is repeated with the same name
        val fields = HashMap<String, String>().apply {
            put("source", "whatsapp"); put("direction", if (sent) "sent" else "received"); put("started_at", java.time.Instant.ofEpochSecond(modifiedSec).toString())
            if (who.isNotEmpty()) put("contact_name", who)
        }
        val ext = name.substringAfterLast('.', "").lowercase().takeIf { it in EXT } ?: "opus"
        val reply = open()?.use { Api.upload(c, "/api/app/calls", fields, it, "voice.$ext", mime.ifEmpty { "audio/ogg" }) } ?: return false
        if (reply.status != 202) {
            val why = try { JSONObject(reply.body).optString("detail") } catch (e: Exception) { "" }
            Prefs.setLastRun(c, "WhatsApp upload refused (${reply.status}): $why")
            return false
        }
        Prefs.addUploadedDoc(c, key)
        Prefs.addSentName(c, dupKey)
        nameFor.remove(key)
        Prefs.addPending(c, JSONObject(reply.body).getString("id"))
        Prefs.setLastRun(c, "Sent a WhatsApp voice message" + if (who.isNotEmpty()) " from $who" else "")
        return true
    }

    // ----- automatic: with "all files access" Iyampal finds WhatsApp's voice-message folders itself (WhatsApp, WhatsApp Business, older phones) -----
    fun waAutoAllowed(c: Context): Boolean =
        if (Build.VERSION.SDK_INT >= 30) Environment.isExternalStorageManager() else c.checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) == android.content.pm.PackageManager.PERMISSION_GRANTED

    private val WA_PATHS = listOf(
        "Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Voice Notes", "Android/media/com.whatsapp.w4b/WhatsApp Business/Media/WhatsApp Business Voice Notes",
        "WhatsApp/Media/WhatsApp Voice Notes", "WhatsApp Business/Media/WhatsApp Business Voice Notes",
        // an audio FILE sent or forwarded in a chat (not recorded in WhatsApp) is kept in the "WhatsApp Audio" folders
        "Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Audio", "Android/media/com.whatsapp.w4b/WhatsApp Business/Media/WhatsApp Business Audio",
        "WhatsApp/Media/WhatsApp Audio", "WhatsApp Business/Media/WhatsApp Business Audio",
    )

    private fun waRoots(): List<File> {
        val base = Environment.getExternalStorageDirectory()
        return WA_PATHS.map { File(base, it) }.filter { it.isDirectory }
    }

    /** What the automatic WhatsApp pick-up can see, for the "Why is nothing showing?" screen. */
    fun waDiagnose(c: Context): JSONObject {
        val base = Environment.getExternalStorageDirectory()
        val o = JSONObject().put("allowed", waAutoAllowed(c)).put("baseline", Prefs.waAutoBaseline(c))
            .put("whatsappMedia", File(base, "Android/media/com.whatsapp").isDirectory || File(base, "WhatsApp").isDirectory)
        val checked = org.json.JSONArray()
        WA_PATHS.forEach { checked.put(JSONObject().put("path", it).put("found", File(base, it).isDirectory)) }
        o.put("checked", checked)
        val files = ArrayList<Pair<File, Boolean>>()
        try { waRoots().forEach { walkFiles(it, 0, false, files) } } catch (e: Exception) { /* listed below as none */ }
        val done = Prefs.uploadedDocs(c)
        val newest = org.json.JSONArray()
        files.sortedByDescending { it.first.lastModified() }.take(5).forEach { (f, sent) ->
            newest.put(JSONObject().put("name", f.name).put("age", System.currentTimeMillis() / 1000 - f.lastModified() / 1000).put("size", f.length()).put("sent", sent)
                .put("newer", f.lastModified() / 1000 > Prefs.waAutoBaseline(c)).put("uploaded", done.contains(f.path + "|" + f.lastModified())))
        }
        return o.put("count", files.size).put("newest", newest)
    }

    private fun walkFiles(dir: File, depth: Int, sent: Boolean, out: MutableList<Pair<File, Boolean>>) {
        for (f in dir.listFiles() ?: return) {
            if (f.isDirectory) { if (depth < 3) walkFiles(f, depth + 1, sent || f.name.equals("Sent", true), out) }
            else out.add(Pair(f, sent))
        }
    }

    private fun pollWaAuto(c: Context): Int {
        val roots = waRoots()
        if (roots.isEmpty()) return 0
        if (Prefs.waAutoBaseline(c) == 0L) { Prefs.setWaAutoBaseline(c, System.currentTimeMillis() / 1000); return 0 }  // only voice messages from NOW on
        val baseline = Prefs.waAutoBaseline(c)
        val done = Prefs.uploadedDocs(c)
        val now = System.currentTimeMillis()
        val files = ArrayList<Pair<File, Boolean>>()
        try { roots.forEach { walkFiles(it, 0, false, files) } } catch (e: Exception) { return 0 }
        var sent = 0
        for ((f, wasSent) in files.sortedBy { it.first.lastModified() }) {  // oldest first, so names from the notifications are handed out in order
            if (f.extension.lowercase() !in EXT || f.length() <= 0 || f.lastModified() / 1000 <= baseline) continue
            val key = f.path + "|" + f.lastModified()
            if (done.contains(key) || (failedAt[key] ?: 0L) + 60_000 > now) continue
            if (now - f.lastModified() < 3_000) continue  // still being written: the next look (3 seconds later) sends it
            if (WaNames.awaiting(c, f.lastModified(), wasSent)) continue  // give WhatsApp's notification a few seconds to arrive, so the name is known
            val ok = synchronized(Uploader.LOCK) { uploadWhatsApp(c, f.name, "audio/ogg", f.lastModified() / 1000, wasSent, f.length(), key) { try { f.inputStream() } catch (e: Exception) { null } } }
            if (ok) sent++ else failedAt[key] = now
        }
        return sent
    }

    private fun sendLocked(c: Context, d: Doc, key: String): Boolean {
        val dupKey = d.name.lowercase() + "|" + d.size
        if (Prefs.sentNames(c).contains(dupKey)) { Prefs.addUploadedDoc(c, key); return false }  // the audio-library scan already sent it
        if (Uploader.sentNearby(c, d.modified / 1000)) { Prefs.addUploadedDoc(c, key); return false }  // the same call, already sent from the audio library
        val info = Uploader.callInfo(c, d.name, d.modified / 1000)
        val fields = mapOf(
            "contact_name" to info.name, "phone" to info.phone, "direction" to info.direction, "duration" to info.duration.toString(),
            "started_at" to java.time.Instant.ofEpochSecond(if (info.startedSec > 0) info.startedSec else d.modified / 1000 - info.duration).toString(),
        )
        val ext = d.name.substringAfterLast('.', "").lowercase().takeIf { it in EXT } ?: "m4a"
        val reply = c.contentResolver.openInputStream(d.uri)?.use { Api.upload(c, "/api/app/calls", fields, it, "call.$ext", d.mime.ifEmpty { "audio/mp4" }) } ?: return false
        if (reply.status != 202) {
            val why = try { JSONObject(reply.body).optString("detail") } catch (e: Exception) { "" }
            Prefs.setLastRun(c, "Upload refused (${reply.status}): $why")
            return false
        }
        Prefs.addUploadedDoc(c, key)
        Prefs.addSentName(c, dupKey)
        Prefs.addSentName(c, "t|" + d.modified / 1000)
        Prefs.addPending(c, JSONObject(reply.body).getString("id"))
        Prefs.setLastRun(c, "Sent ${d.name}")
        return true
    }
}

/** Keeps Iyampal alive in the background: reacts the moment the phone saves a new audio file, and also looks at the chosen folder every 3 seconds. */
class RecorderService : Service() {
    @Volatile private var running = false
    private val wake = Object()
    private var observer: android.database.ContentObserver? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel("watch", "Watching call recordings", NotificationManager.IMPORTANCE_MIN))
        val n = Notification.Builder(this, "watch").setSmallIcon(android.R.drawable.stat_notify_sync_noanim).setContentTitle("Iyampal is watching your call recordings")
            .setContentText("New call recordings are sent for notes automatically.").setOngoing(true).build()
        if (Build.VERSION.SDK_INT >= 34) startForeground(7, n, android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE) else startForeground(7, n)
        if (observer == null) {
            // the phone just saved or changed an audio file: look NOW instead of waiting for the next 3-second round
            observer = object : android.database.ContentObserver(android.os.Handler(android.os.Looper.getMainLooper())) {
                override fun onChange(selfChange: Boolean) { synchronized(wake) { wake.notifyAll() } }
            }
            contentResolver.registerContentObserver(android.provider.MediaStore.Audio.Media.EXTERNAL_CONTENT_URI, true, observer!!)
        }
        if (!running) {
            running = true
            Thread {
                var tick = 0
                while (running && Prefs.recWatch(this) && Prefs.watching(this) && Prefs.token(this).isNotEmpty()) {
                    try {
                        FolderWatcher.pollOnce(this)   // the folder the person chose
                        Uploader.scanAndSend(this)     // the phone's audio library
                        tick++
                        if (tick % 7 == 0 && (Prefs.pending(this).isNotEmpty() || Uploader.hasQueued(this))) Uploader.checkPending(this)
                        if (tick % 160 == 1) Api.request(this, "GET", "/api/app/ping")  // keeps the free server awake: no wait for it to start up
                    } catch (e: Exception) { /* try again on the next look */ }
                    try { synchronized(wake) { wake.wait(3_000) } } catch (e: InterruptedException) { break }
                }
                running = false
                stopSelf()
            }.start()
        }
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        observer?.let { contentResolver.unregisterContentObserver(it) }
        observer = null
        synchronized(wake) { wake.notifyAll() }
        super.onDestroy()
    }

    companion object {
        fun sync(c: Context) {
            // runs whenever call notes are on: with or without a chosen folder (the audio library is watched too)
            val want = Prefs.recWatch(c) && Prefs.watching(c) && Prefs.token(c).isNotEmpty()
            try {
                if (want) c.startForegroundService(Intent(c, RecorderService::class.java)) else c.stopService(Intent(c, RecorderService::class.java))
            } catch (e: Exception) { android.util.Log.w("DTEK", "Could not change the folder watcher: ${e.message}") }
        }
    }
}
