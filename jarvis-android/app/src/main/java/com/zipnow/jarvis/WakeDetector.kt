package com.zipnow.jarvis

import android.content.Context
import org.json.JSONObject
import org.vosk.Model
import org.vosk.Recognizer
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.zip.ZipInputStream

/**
 * "Hi Iyampal" on the phone itself, with Vosk (free, offline). A small English speech model (about 40 MB) is downloaded once. A piece of speech is checked here
 * first; only a piece that sounds like the wake phrase goes to the server, so ordinary talk around the phone costs no data and no server quota.
 * If the model is not there (not downloaded yet), the server does the checking instead, as before.
 */
object WakeDetector {
    private const val URL_MODEL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
    private const val GRAMMAR = "[\"hi i am pal\", \"hey i am pal\", \"hello i am pal\", \"hi yam pal\", \"hi eye am pal\", \"hi ee am pal\", \"i am pal\", \"hi talk wise\", \"hey talk wise\", \"hello talk wise\", \"ok talk wise\", \"hi talk wise\", \"hey talk wise\", \"talk wise\", \"hi d tech\", \"hey d tech\", \"hello d tech\", \"hi d tek\", \"[unk]\"]"
    @Volatile var status = "off"  // off | downloading | ready | failed
    private var model: Model? = null
    private val LOCK = Any()

    private fun dir(c: Context) = File(c.filesDir, "vosk-en")

    /** Downloads (once) and loads the model. Blocking: call it from a background thread. */
    fun prepare(c: Context) {
        synchronized(LOCK) {
            if (model != null) { status = "ready"; return }
            try {
                val d = dir(c)
                if (!File(d, "am/final.mdl").exists()) {
                    status = "downloading"
                    d.deleteRecursively(); d.mkdirs()
                    val zip = File(c.cacheDir, "vosk.zip")
                    val conn = URL(URL_MODEL).openConnection() as HttpURLConnection
                    conn.connectTimeout = 20000; conn.readTimeout = 60000
                    conn.inputStream.use { i -> FileOutputStream(zip).use { o -> i.copyTo(o) } }
                    ZipInputStream(zip.inputStream()).use { z ->
                        var e = z.nextEntry
                        while (e != null) {
                            val rel = e.name.substringAfter('/', "")  // drop the top folder
                            if (rel.isNotEmpty() && !e.isDirectory && !rel.contains("..")) {
                                val out = File(d, rel); out.parentFile?.mkdirs()
                                FileOutputStream(out).use { z.copyTo(it) }
                            }
                            e = z.nextEntry
                        }
                    }
                    zip.delete()
                }
                model = Model(d.absolutePath)
                status = "ready"
            } catch (e: Throwable) {
                status = "failed"
                dir(c).deleteRecursively()
            }
        }
    }

    fun ready(): Boolean = model != null

    /** Does this piece of speech (16 kHz, 16-bit mono) sound like "Hi Iyampal"? Generous on purpose: the server checks the words again. */
    fun heard(pcm: ByteArray): Boolean {
        val m = model ?: return true  // no model: let the server decide
        return try {
            val r = Recognizer(m, 16000f, GRAMMAR)
            try {
                var i = 0
                while (i < pcm.size) { val n = minOf(4096, pcm.size - i); r.acceptWaveForm(pcm.copyOfRange(i, i + n), n); i += n }
                val text = JSONObject(r.finalResult).optString("text")
                text.split(" ").any { it == "pal" || it == "paul" || it == "pall" || it == "ball" || it == "yam" || it == "wise" || it == "talk" || it == "tech" || it == "tek" || it == "d" || it == "dee" }
            } finally { r.close() }
        } catch (e: Throwable) { true }
    }
}
