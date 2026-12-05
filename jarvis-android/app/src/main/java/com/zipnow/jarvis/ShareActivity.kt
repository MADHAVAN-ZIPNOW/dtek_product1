package com.zipnow.jarvis

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.text.InputType
import android.widget.EditText
import android.widget.Toast
import org.json.JSONObject

/**
 * Talkwise in the phone's Share menu. In WhatsApp (or any app) the person selects one or many audio messages, taps Share and picks Talkwise: each audio is
 * sent for notes, exactly like a call recording. One optional question, "Who is it with?", puts all of them in that person's Excel (for a group
 * chat, the group's name works).
 */
class ShareActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val uris = ArrayList<Uri>()
        @Suppress("DEPRECATION")
        if (intent.action == Intent.ACTION_SEND) (intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM))?.let { uris.add(it) }
        else if (intent.action == Intent.ACTION_SEND_MULTIPLE) intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)?.let { uris.addAll(it) }
        if (uris.isEmpty()) { finish(); return }
        if (Prefs.token(this).isEmpty()) {
            Toast.makeText(this, "Open Talkwise and sign in first, then share again.", Toast.LENGTH_LONG).show()
            startActivity(Intent(this, MainActivity::class.java))
            finish()
            return
        }
        val fromWhatsApp = (referrer?.host ?: "").contains("whatsapp", true)
        val many = uris.size > 1
        val box = EditText(this).apply {
            hint = "Name (optional)"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS
            setSingleLine()
        }
        val pad = (20 * resources.displayMetrics.density).toInt()
        val wrap = android.widget.FrameLayout(this).apply { setPadding(pad, pad / 2, pad, 0); addView(box) }
        AlertDialog.Builder(this)
            .setTitle(if (many) "Send ${uris.size} audio messages to Talkwise" else "Send this audio to Talkwise")
            .setMessage(if (many) "Who is it with? Type a name (or the group's name) and all of them go into that person's Excel. Leave it empty to choose later." else "Who is it with? Type a name, or leave it empty to choose later.")
            .setView(wrap)
            .setPositiveButton("Send") { _, _ -> send(uris, box.text.toString().trim(), fromWhatsApp) }
            .setNegativeButton("Cancel") { _, _ -> finish() }
            .setOnCancelListener { finish() }
            .show()
    }

    private fun send(uris: List<Uri>, who: String, fromWhatsApp: Boolean) {
        Toast.makeText(this, "Sending to Talkwise…", Toast.LENGTH_SHORT).show()
        val app = applicationContext
        val list = uris.take(30)
        Thread {
            var sent = 0
            var why = ""
            for (u in list) {
                try {
                    var name = "audio"
                    contentResolver.query(u, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) name = it.getString(0) ?: name }
                    val mime = contentResolver.getType(u) ?: "audio/ogg"
                    val ext = name.substringAfterLast('.', "").lowercase().ifEmpty { if (mime.contains("ogg")) "opus" else "m4a" }
                    val whatsapp = fromWhatsApp || name.startsWith("PTT") || name.startsWith("AUD-") || name.contains("WhatsApp", true)
                    val fields = HashMap<String, String>()
                    fields["source"] = if (whatsapp) "whatsapp" else "shared"
                    fields["started_at"] = java.time.Instant.now().toString()
                    if (who.isNotEmpty()) fields["contact_name"] = who
                    val reply = contentResolver.openInputStream(u)?.use { Api.upload(app, "/api/app/calls", fields, it, "share.$ext", mime) }
                    if (reply == null) { why = "Could not read the audio."; continue }
                    if (reply.status == 202) { Prefs.addPending(app, JSONObject(reply.body).getString("id")); sent++ }
                    else why = try { JSONObject(reply.body).optString("detail") } catch (e: Exception) { "" }.ifEmpty { "The server did not accept it." }
                } catch (e: Exception) { why = e.message ?: "Could not send it." }
            }
            runOnUiThread {
                val skipped = uris.size - list.size
                Toast.makeText(this, when {
                    sent > 0 -> "Sent $sent to Talkwise" + (if (skipped > 0) " ($skipped more than 30 were left out)" else "") + ". Your notes will be in the Calls tab soon."
                    else -> why.ifEmpty { "Nothing was sent." }
                }, Toast.LENGTH_LONG).show()
                finish()
            }
        }.start()
    }
}
