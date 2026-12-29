package com.osiris.ultimate

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

class OsirisForegroundService : Service(), LocationListener {

    private val io = Executors.newSingleThreadExecutor()
    private var locationManager: LocationManager? = null
    private var lastLocation: Location? = null
    private var distanceMeters: Double = 0.0
    private var startTimeMs: Long = 0L
    private val points = mutableListOf<JSONObject>()

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createChannel()
        startForeground(NOTIF_ID, buildNotification("OSIRIS фон активен"))
        startTimeMs = System.currentTimeMillis()
        startGps()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                flushRunToBridgeAndDisk()
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_FLUSH -> io.execute { flushRunToBridgeAndDisk() }
        }
        return START_STICKY
    }

    private fun startGps() {
        val granted = ContextCompat.checkSelfPermission(
            this, Manifest.permission.ACCESS_FINE_LOCATION
        ) == PackageManager.PERMISSION_GRANTED
        if (!granted) return

        val lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        locationManager = lm
        try {
            lm.requestLocationUpdates(LocationManager.GPS_PROVIDER, 2_000L, 3f, this)
        } catch (_: SecurityException) {
        }
    }

    override fun onLocationChanged(location: Location) {
        val prev = lastLocation
        if (prev != null) {
            distanceMeters += prev.distanceTo(location).toDouble()
        }
        lastLocation = location
        points.add(
            JSONObject()
                .put("lat", location.latitude)
                .put("lon", location.longitude)
                .put("t", System.currentTimeMillis())
        )
        val km = distanceMeters / 1000.0
        val mins = ((System.currentTimeMillis() - startTimeMs) / 60_000.0).coerceAtLeast(0.01)
        val pace = if (km > 0.05) mins / km else 0.0
        val mgr = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        mgr.notify(NOTIF_ID, buildNotification(String.format("Бег: %.2f км • темп %.1f мин/км", km, pace)))
    }

    @Deprecated("Deprecated in Android API")
    override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit
    override fun onProviderEnabled(provider: String) = Unit
    override fun onProviderDisabled(provider: String) = Unit

    private fun flushRunToBridgeAndDisk() {
        val km = distanceMeters / 1000.0
        val mins = ((System.currentTimeMillis() - startTimeMs) / 60_000.0).coerceAtLeast(0.01)
        val pace = if (km > 0.05) mins / km else 0.0
        val payload = JSONObject()
            .put("distanceKm", km)
            .put("paceMinPerKm", pace)
            .put("points", JSONArray(points))

        val outFile = File(filesDir, "last_run.json")
        outFile.writeText(payload.toString(2))

        try {
            val conn = (URL("http://127.0.0.1:8787/v1/telemetry/run").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 2_000
                readTimeout = 3_000
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                outputStream.use { it.write(payload.toString().toByteArray()) }
            }
            conn.inputStream.close()
            conn.disconnect()
        } catch (_: Throwable) {
        }
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(CHANNEL_ID, "OSIRIS Background", NotificationManager.IMPORTANCE_LOW)
            val mgr = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            mgr.createNotificationChannel(ch)
        }
    }

    private fun buildNotification(text: String): Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("OSIRIS")
            .setContentText(text)
            .setOngoing(true)
            .build()

    override fun onDestroy() {
        locationManager?.removeUpdates(this)
        io.shutdown()
        super.onDestroy()
    }

    companion object {
        const val CHANNEL_ID = "osiris_bg"
        const val NOTIF_ID = 4041
        const val ACTION_STOP = "com.osiris.ultimate.STOP_BG"
        const val ACTION_FLUSH = "com.osiris.ultimate.FLUSH_RUN"
    }
}
