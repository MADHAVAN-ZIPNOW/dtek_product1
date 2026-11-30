package com.zipnow.jarvis

import android.content.Context
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

/** Talks to the person's Jarvis server. The phone never holds an owner key: it only holds the token it got when signing in. */
object Api {
    class Reply(val status: Int, val body: String)

    private fun open(c: Context, method: String, path: String): HttpURLConnection {
        val conn = URL(Prefs.server(c) + path).openConnection() as HttpURLConnection
        conn.requestMethod = method
        conn.connectTimeout = 15_000
        conn.readTimeout = 150_000
        val token = Prefs.token(c)
        if (token.isNotEmpty()) conn.setRequestProperty("Authorization", "Bearer $token")
        conn.setRequestProperty("Accept", "application/json")
        return conn
    }

    private fun read(conn: HttpURLConnection): Reply {
        val code = conn.responseCode
        val stream = if (code in 200..399) conn.inputStream else conn.errorStream
        val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
        return Reply(code, text)
    }

    fun request(c: Context, method: String, path: String, body: String? = null): Reply {
        return try {
            val conn = open(c, method, path)
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            }
            read(conn)
        } catch (e: Exception) {
            Reply(0, """{"detail":"Cannot reach the server (${Prefs.server(c)}). Check your internet and the server address in Settings."}""")
        }
    }

    /** Sends one recording as a multipart upload, streaming it (a call can be tens of megabytes). */
    fun upload(c: Context, path: String, fields: Map<String, String>, file: InputStream, fileName: String, mime: String, fieldName: String = "audio"): Reply {
        return try {
            val boundary = "----jarvis" + UUID.randomUUID().toString().replace("-", "")
            val conn = open(c, "POST", path)
            conn.doOutput = true
            conn.setChunkedStreamingMode(256 * 1024)
            conn.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
            conn.outputStream.use { out ->
                for ((k, v) in fields) {
                    out.write("--$boundary\r\nContent-Disposition: form-data; name=\"$k\"\r\n\r\n$v\r\n".toByteArray(Charsets.UTF_8))
                }
                out.write("--$boundary\r\nContent-Disposition: form-data; name=\"$fieldName\"; filename=\"${fileName.replace("\"", "")}\"\r\nContent-Type: $mime\r\n\r\n".toByteArray(Charsets.UTF_8))
                file.copyTo(out, 64 * 1024)
                out.write("\r\n--$boundary--\r\n".toByteArray())
            }
            read(conn)
        } catch (e: Exception) {
            Reply(0, """{"detail":"Upload failed: ${e.javaClass.simpleName}"}""")
        }
    }

    /** A file (Excel, Word or PowerPoint) from the server. Null when it is not available. */
    fun download(c: Context, path: String): ByteArray? {
        return try {
            val conn = open(c, "GET", path)
            if (conn.responseCode !in 200..299) return null
            val out = ByteArrayOutputStream()
            conn.inputStream.use { it.copyTo(out) }
            out.toByteArray()
        } catch (e: Exception) {
            null
        }
    }
}
