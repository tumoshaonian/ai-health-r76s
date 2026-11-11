package com.familyhealth.edge.terminal

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.core.app.ActivityCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val permissionChannel = "com.familyhealth.edge/ble_permissions"
    private val requestCode = 4107
    private var pendingPermissionResult: MethodChannel.Result? = null
    private lateinit var modelAssetChannel: ModelAssetChannel

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        // First launch also starts the headless API; BLE permission is independent.
        runCatching {startForegroundService(Intent(this,BoardService::class.java))}
        modelAssetChannel = ModelAssetChannel(applicationContext)
        modelAssetChannel.attach(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "com.familyhealth.edge/board")
            .setMethodCallHandler { call, result ->
                if(call.method == "configuration") {result.success("{\"lab_mode\":${BuildConfig.BOARD_LAB}}");return@setMethodCallHandler}
                if (call.method == "start") {
                    try {
                        getSharedPreferences("board-service", MODE_PRIVATE).edit().putBoolean("enabled", true).apply()
                        startForegroundService(Intent(this, BoardService::class.java))
                        result.success("{\"status\":\"starting\"}")
                    } catch (_: Exception) { result.error("SERVICE_START_FAILED", "无法启动采集服务", null) }
                } else {
                    val service = BoardService.instance
                    if (service == null) result.error("SERVICE_NOT_STARTED", "请先启动板端服务", null)
                    else service.invoke(call.method, call.arguments as? Map<*, *> ?: emptyMap<String, Any>()) { value, error ->
                        Handler(Looper.getMainLooper()).post {
                            if (error == null) result.success(value.toString()) else result.error(error, "板端操作未完成", null)
                        }
                    }
                }
            }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, permissionChannel)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "isGranted" -> result.success(hasBlePermissions())
                    "request" -> requestBlePermissions(result)
                    else -> result.notImplemented()
                }
            }
    }

    private fun requiredPermissions(): Array<String> =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        } else {
            arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
        }

    private fun hasBlePermissions(): Boolean = requiredPermissions().all {
        ActivityCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED
    }

    private fun requestBlePermissions(result: MethodChannel.Result) {
        if (hasBlePermissions()) {
            result.success(true)
            return
        }
        if (pendingPermissionResult != null) {
            result.error("PERMISSION_REQUEST_BUSY", "A BLE permission request is already active.", null)
            return
        }
        pendingPermissionResult = result
        ActivityCompat.requestPermissions(this, requiredPermissions(), requestCode)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != this.requestCode) return
        pendingPermissionResult?.success(hasBlePermissions())
        if(hasBlePermissions())runCatching {startForegroundService(Intent(this,BoardService::class.java))}
        pendingPermissionResult = null
    }

    override fun onDestroy() {
        if (::modelAssetChannel.isInitialized) modelAssetChannel.close()
        super.onDestroy()
    }
}
