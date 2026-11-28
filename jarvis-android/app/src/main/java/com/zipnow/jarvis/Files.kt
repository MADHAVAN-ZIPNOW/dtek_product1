package com.zipnow.jarvis

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.DocumentsContract
import android.provider.MediaStore

/**
 * Saves the Excel, Word and PowerPoint files where the person wants them.
 * If they linked a folder (the system folder picker lists Google Drive, OneDrive, Dropbox and the phone itself, whichever accounts
 * they have), the files go there in a "Jarvis" folder. Otherwise they go to the phone's Downloads/Jarvis.
 */
object Files {
    class Saved(val uri: Uri, val where: String)

    fun folderName(c: Context): String {
        val tree = Prefs.folder(c)
        if (tree.isEmpty()) return ""
        return try {
            val id = DocumentsContract.getTreeDocumentId(Uri.parse(tree))
            id.substringAfterLast(':').ifEmpty { id }.substringAfterLast('/')
        } catch (e: Exception) {
            "Linked folder"
        }
    }

    fun save(c: Context, name: String, mime: String, bytes: ByteArray): Saved? {
        val tree = Prefs.folder(c)
        if (tree.isNotEmpty()) {
            try {
                return saveToTree(c, Uri.parse(tree), name, mime, bytes)
            } catch (e: Exception) {
                // the folder is gone or the permission was taken back: fall through to Downloads
            }
        }
        return saveToDownloads(c, name, mime, bytes)
    }

    private fun saveToTree(c: Context, tree: Uri, name: String, mime: String, bytes: ByteArray): Saved {
        val r = c.contentResolver
        val root = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
        val dir = findChild(c, tree, DocumentsContract.getTreeDocumentId(tree), "Jarvis")
            ?: DocumentsContract.createDocument(r, root, DocumentsContract.Document.MIME_TYPE_DIR, "Jarvis")!!
        val uri = DocumentsContract.createDocument(r, dir, mime, name)!!
        r.openOutputStream(uri)!!.use { it.write(bytes) }
        return Saved(uri, folderName(c) + "/Jarvis")
    }

    private fun findChild(c: Context, tree: Uri, parentId: String, name: String): Uri? {
        val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId)
        c.contentResolver.query(
            children,
            arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME),
            null, null, null,
        )?.use { cur ->
            while (cur.moveToNext()) {
                if (cur.getString(1) == name) return DocumentsContract.buildDocumentUriUsingTree(tree, cur.getString(0))
            }
        }
        return null
    }

    private fun saveToDownloads(c: Context, name: String, mime: String, bytes: ByteArray): Saved? {
        val r = c.contentResolver
        if (Build.VERSION.SDK_INT >= 29) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, mime)
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Jarvis")
            }
            val uri = r.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return null
            r.openOutputStream(uri)!!.use { it.write(bytes) }
            return Saved(uri, "Downloads/Jarvis")
        }
        val dir = java.io.File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "Jarvis").apply { mkdirs() }
        val f = java.io.File(dir, name)
        f.writeBytes(bytes)
        return Saved(Uri.fromFile(f), "Downloads/Jarvis")
    }

    fun readable(name: String) = name.replace(Regex("[\\\\/:*?\"<>|]"), "_").trim().take(80)
}
