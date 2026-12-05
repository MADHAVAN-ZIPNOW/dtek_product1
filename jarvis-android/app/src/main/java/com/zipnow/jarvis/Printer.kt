package com.zipnow.jarvis

import android.Manifest
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.UUID

/** Prints a bill on a Bluetooth thermal receipt printer (the small 58 mm / 80 mm ones: ESC/POS over Bluetooth serial). The printer is paired once in Android's Bluetooth settings. */
object Printer {
    private val SERIAL = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")

    fun allowed(c: Context): Boolean = Build.VERSION.SDK_INT < 31 || c.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED

    private fun adapter(c: Context): BluetoothAdapter? = (c.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter

    /** Printers (and other devices) already paired with the phone: [{name, address}]. */
    @Suppress("MissingPermission")
    fun paired(c: Context): JSONArray {
        val out = JSONArray()
        if (!allowed(c)) return out
        adapter(c)?.bondedDevices?.sortedBy { it.name ?: "" }?.forEach { out.put(JSONObject().put("name", it.name ?: it.address).put("address", it.address)) }
        return out
    }

    /** The bill's styled lines ({t, align, bold, big}) as printer bytes. */
    fun bytes(lines: JSONArray): ByteArray {
        val o = ByteArrayOutputStream()
        o.write(byteArrayOf(0x1B, 0x40))  // reset
        for (i in 0 until lines.length()) {
            val l = lines.getJSONObject(i)
            o.write(byteArrayOf(0x1B, 0x61, if (l.optString("align") == "center") 1 else 0))
            o.write(byteArrayOf(0x1B, 0x45, if (l.optBoolean("bold")) 1 else 0))
            o.write(byteArrayOf(0x1D, 0x21, if (l.optBoolean("big")) 0x10 else 0x00))  // double width: the server laid those lines out for half the columns
            o.write(l.optString("t").filter { it.code in 32..126 }.toByteArray(Charsets.US_ASCII))
            o.write(0x0A)
        }
        o.write(byteArrayOf(0x1B, 0x45, 0, 0x1D, 0x21, 0, 0x1B, 0x61, 0))
        o.write(byteArrayOf(0x1B, 0x64, 4))              // feed
        o.write(byteArrayOf(0x1D, 0x56, 0x42, 0x00))     // cut (printers without a cutter ignore it)
        return o.toByteArray()
    }

    /** Sends the bill to the chosen printer. Throws with a plain sentence when it cannot. */
    @Suppress("MissingPermission")
    fun print(c: Context, lines: JSONArray) {
        val address = Prefs.printerAddress(c)
        if (address.isEmpty()) throw IllegalStateException("Choose a printer first (Orders, Setup).")
        if (!allowed(c)) throw IllegalStateException("Allow Bluetooth for Talkwise to print.")
        val ad = adapter(c) ?: throw IllegalStateException("This phone has no Bluetooth.")
        if (!ad.isEnabled) throw IllegalStateException("Switch Bluetooth on.")
        val dev = try { ad.getRemoteDevice(address) } catch (e: Exception) { throw IllegalStateException("The printer address is not valid. Choose the printer again.") }
        try { ad.cancelDiscovery() } catch (e: Exception) { }
        val sock = try { dev.createRfcommSocketToServiceRecord(SERIAL) } catch (e: Exception) { throw IllegalStateException("Could not open the printer.") }
        try {
            try { sock.connect() } catch (e: Exception) { throw IllegalStateException("Could not reach the printer. Is it on, close by, and paired in Bluetooth settings?") }
            val data = bytes(lines)
            var at = 0
            while (at < data.size) {  // small pieces with a short pause: cheap printers lose data when it comes too fast
                val n = minOf(512, data.size - at)
                sock.outputStream.write(data, at, n)
                sock.outputStream.flush()
                at += n
                Thread.sleep(60)
            }
            Thread.sleep(400)
        } finally {
            try { sock.close() } catch (e: Exception) { }
        }
    }
}
