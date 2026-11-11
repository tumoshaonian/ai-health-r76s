package com.familyhealth.edge.terminal

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import com.familyhealth.edge.core.*
import com.google.gson.JsonObject
import com.google.gson.JsonArray
import com.yucheng.ycbtsdk.Constants
import com.yucheng.ycbtsdk.YCBTClient
import com.yucheng.ycbtsdk.response.BleConnectResponse
import java.util.UUID
import java.util.concurrent.Executor

/** One SDK owner for this process; activities and network clients never own BLE. */
@SuppressLint("MissingPermission")
internal class YuchengCollector(
    private val context: Context,
    private val store: EdgeStore,
    private val capture: Capture,
    private val io: Executor,
) : BoardCollector {
    private val main = Handler(Looper.getMainLooper())
    private val preferences = context.getSharedPreferences("board-collector", Context.MODE_PRIVATE)
    private val scanned = mutableMapOf<String, BluetoothDevice>()
    private val commands = linkedMapOf<String, JsonObject>()
    @Volatile private var active: String? = null
    @Volatile private var current: String? = null
    @Volatile private var state = "initializing"
    @Volatile private var lastError: String? = null
    @Volatile private var desired: String? = preferences.getString("desired_device", null)
    @Volatile private var closed = false
    @Volatile private var initialized = false
    private var lastSyncAt = 0L
    @Volatile private var connectionEpoch=0L
    private val connection = BleConnectResponse { code -> main.post {
        if (closed) return@post
        when (code) {
            Constants.BLEState.ReadWriteOK -> {
                val address=YCBTClient.getConnectedDevice()?.address
                if(address==null||address!=desired){YCBTClient.disconnectBle();return@post}
                current = address
                state = "connected"
                val id = active
                if (id != null && command(id).get("type").asString == "connect") finish(id, null)
            }
            Constants.BLEState.Disconnect -> {
                connectionEpoch++;current = null; state = "disconnected"
                val id = active
                if (id != null && command(id).get("type").asString == "disconnect") finish(id, null)
            }
        }
    } }
    private val reconnect = object : Runnable {
        override fun run() {
            if (closed) return
            if (initialized && current == null && desired != null && active == null) {
                try { submit("connect", desired) } catch (_: Exception) { lastError = "RECONNECT_FAILED" }
            }
            if (initialized && current != null && active == null && store.now() - lastSyncAt >= 60000) {
                try { submit("sync", current) } catch (_: Exception) { lastError = "SYNC_SCHEDULING_FAILED" }
            }
            main.postDelayed(this, 15000)
        }
    }
    override fun start() { main.post {
        if(initialized||closed)return@post
        try {
            requirePermissions()
            YCBTClient.OpenLogSwitch = false
            YCBTClient.initClient(context.applicationContext, true)
            YCBTClient.OpenLogSwitch = false
            YCBTClient.setReconnect(false)
            YCBTClient.registerBleStateChange(connection)
            YCBTClient.appRegisterRealDataCallBack { type, data ->
                if(data!=null)when(type){
                    Constants.DATATYPE.Real_UploadHeart -> ingest("heart",data,false)
                    Constants.DATATYPE.Real_UploadBlood -> ingest("blood",data,false)
                    Constants.DATATYPE.Real_UploadSport -> ingest("sport",data,false)
                    Constants.DATATYPE.Real_UploadBloodOxygen -> ingest("blood_oxygen",data,false)
                    Constants.DATATYPE.Real_UploadComprehensive -> ingest("realtime_combined",data,false)
                    Constants.DATATYPE.Real_UploadBodyData -> ingest("body",data,false)
                }
            }
            initialized = true; state = "disconnected"; main.post(reconnect)
        } catch (_: SecurityException) { state = "permission_required"; lastError = "BLE_PERMISSION_REQUIRED" }
        catch (_: Throwable) { state = "unavailable"; lastError = "SDK_INITIALIZATION_FAILED" }
    }
    }
    @Synchronized override fun status(): JsonObject = JsonObject().apply {
        addProperty("sdk", "yucheng-4.0.11")
        addProperty("state", state)
        addProperty("device_id", current)
        addProperty("desired_device_id", desired)
        addProperty("last_error", lastError)
        addProperty("simulated", false)
        addProperty("simultaneous_connections", 1)
        addProperty("active_command_id",active)
        addProperty("active_command_type",commands[active]?.get("type")?.asString)
        addProperty("last_sync_requested_at",if(lastSyncAt>0) EdgeStore.instant(lastSyncAt) else null)
        add("history_types",JsonArray().apply { histories.forEach { add(it.second) } })
        add("last_scan_device_ids", JsonArray().apply { scanned.keys.forEach { add(it) } })
    }
    @Synchronized override fun submit(type: String, device: String?): JsonObject {
        if (!initialized) throw ApiError(503, "SDK_NOT_READY")
        if (type !in setOf("scan", "connect", "disconnect", "sync")) throw ApiError(400, "COMMAND_UNSUPPORTED")
        if (active != null) throw ApiError(409, "SDK_BUSY")
        if (type == "connect" && (device == null || !device.matches(Regex("(?i)([0-9a-f]{2}:){5}[0-9a-f]{2}")))) throw ApiError(400, "DEVICE_ID_INVALID")
        if (type == "connect" && current != null && current != device) throw ApiError(409, "CONNECTION_CAPACITY_REACHED")
        if (type == "sync" && current == null) throw ApiError(409, "DEVICE_DISCONNECTED")
        if (type in setOf("sync", "disconnect") && device != null && current != device) throw ApiError(409, "DEVICE_NOT_CONNECTED")
        val id = UUID.randomUUID().toString().replace("-", "")
        val value = JsonObject().apply {
            addProperty("command_id", id); addProperty("type", type); addProperty("device_id", device)
            addProperty("status", "accepted"); addProperty("created_at", EdgeStore.instant(store.now()))
            if(type=="scan")add("devices",JsonArray())
        }
        commands[id] = value
        while (commands.size > 100) commands.remove(commands.keys.first())
        active = id
        main.post { execute(id, type, device) }
        return value.deepCopy()
    }
    @Synchronized override fun command(id: String): JsonObject {
        val command=commands[id]?:throw ApiError(404,"COMMAND_NOT_FOUND")
        if(command.get("type").asString=="scan"&&store.now()-java.time.Instant.parse(command.get("created_at").asString).toEpochMilli()>60000)throw ApiError(410,"COMMAND_EXPIRED")
        return command.deepCopy()
    }
    @Synchronized override fun stop(device: String){
        if(device!=current&&device!=desired)return
        desired=null;preferences.edit().remove("desired_device").commit();connectionEpoch++
        active?.let {finish(it,"DEVICE_OPERATION_CANCELLED")};current=null;state="disconnected"
        main.post {if(initialized){YCBTClient.setReconnect(false);YCBTClient.disconnectBle()}}
    }
    @Synchronized private fun finish(id: String, error: String?) {
        val command = commands[id] ?: return
        if (command.get("status").asString in setOf("succeeded", "failed")) return
        command.addProperty("status", if (error == null) "succeeded" else "failed")
        command.addProperty("error_code", error); command.addProperty("finished_at", EdgeStore.instant(store.now()))
        if(command.get("type").asString=="scan")command.addProperty("scan_completed_at",EdgeStore.instant(store.now()))
        if (active == id) active = null
        if (error != null) lastError = error
    }
    private fun execute(id: String, type: String, device: String?) {
        synchronized(this) { commands[id]?.addProperty("status", "running") }
        try {
            requirePermissions()
            when (type) {
                "scan" -> {
                    synchronized(this) { scanned.clear() }
                    state = if (current == null) "scanning" else "connected"
                    YCBTClient.startScanBle({ _, result ->
                        if (result?.device != null && !closed && command(id).get("status").asString == "running") {
                            val address = result.device.address
                            synchronized(this) { scanned[address] = result.device }
                            try { io.execute { try {
                                store.device(address, result.deviceName ?: "玉成手表")
                                val entry=JsonObject().apply {
                                    addProperty("device_id",address);addProperty("name",result.deviceName?:"玉成手表");addProperty("rssi",result.deviceRssi)
                                    addProperty("last_seen_at",EdgeStore.instant(store.now()))
                                    add("bound_member_id",store.devices().firstOrNull {it.get("device_id").asString==address}?.get("member_id"))
                                }
                                synchronized(this){val entries=commands[id]?.getAsJsonArray("devices");if(entries!=null){for(index in entries.size()-1 downTo 0)if(entries[index].asJsonObject.get("device_id").asString==address)entries.remove(index);entries.add(entry)}}
                            } catch (_: Exception) { finish(id, "STORAGE_WRITE_FAILED") } } }
                            catch (_: Exception) { finish(id, "STORAGE_QUEUE_FULL") }
                        }
                    }, 6)
                    main.postDelayed({ YCBTClient.stopScanBle(); if (current == null) state = "disconnected"; finish(id, null) }, 6500)
                }
                "connect" -> {
                    desired = device; preferences.edit().putString("desired_device", device).apply()
                    if (current == device) finish(id, null)
                    else {
                        state = "connecting"
                        val found = synchronized(this) { scanned[device] }
                        if (found == null) YCBTClient.reconnectDevice(device, connection)
                        else if (!YCBTClient.connectBleDevice(found, connection)) finish(id, "SDK_CONNECT_REJECTED")
                    }
                }
                "disconnect" -> {
                    desired = null; preferences.edit().remove("desired_device").apply()
                    YCBTClient.setReconnect(false)
                    if (current == null) finish(id, null) else YCBTClient.disconnectBle()
                }
                "sync" -> {
                    lastSyncAt = store.now()
                    syncNext(id, current ?: throw ApiError(409, "DEVICE_DISCONNECTED"), 0, mutableListOf())
                }
            }
            main.postDelayed({
                if (command(id).get("status").asString in setOf("running", "accepted")) {
                    if (type == "scan") YCBTClient.stopScanBle()
                    finish(id, "SDK_COMMAND_TIMEOUT")
                }
            }, if (type == "sync") histories.size * 45000L + 15000L else 45000L)
        } catch (_: SecurityException) { state = "permission_required"; finish(id, "BLE_PERMISSION_REQUIRED") }
        catch (_: Throwable) { finish(id, "SDK_OPERATION_FAILED") }
    }
    private val histories = listOf(
        Constants.DATATYPE.Health_HistoryHeart to "heart",
        Constants.DATATYPE.Health_HistorySport to "sport",
        Constants.DATATYPE.Health_HistorySleep to "sleep",
        Constants.DATATYPE.Health_HistoryBlood to "blood",
        Constants.DATATYPE.Health_HistoryAll to "combined",
        Constants.DATATYPE.Health_HistoryBloodOxygen to "blood_oxygen",
        Constants.DATATYPE.Health_HistoryTemp to "temperature",
        Constants.DATATYPE.Health_HistoryComprehensiveMeasureData to "comprehensive",
        Constants.DATATYPE.Health_HistorySportMode to "sport_mode",
        Constants.DATATYPE.Health_History_Body_Data to "body",
    )
    private fun syncNext(id: String, device: String, index: Int, failures: MutableList<String>) {
        if (closed || command(id).get("status").asString !in setOf("running", "accepted")) return
        if (index == histories.size) {
            synchronized(this) {
                commands[id]?.add("failed_history_types", JsonArray().apply { failures.forEach { add(it) } })
                commands[id]?.addProperty("successful_history_count", histories.size - failures.size)
            }
            finish(id, when (failures.size) {
                0 -> null
                histories.size -> "SDK_SYNC_FAILED"
                else -> "SDK_SYNC_PARTIAL_FAILURE"
            })
            return
        }
        if (current != device) { finish(id, "DEVICE_DISCONNECTED"); return }
        val (dataType, kind) = histories[index]
        val completed = java.util.concurrent.atomic.AtomicBoolean(false)
        val advance = { error: String? ->
            if (error != null) failures.add(kind + ":" + error)
            main.post { syncNext(id, device, index + 1, failures) }
            Unit
        }
        try {
            YCBTClient.healthHistoryData(dataType) { code, _, data ->
                if (!completed.compareAndSet(false, true)) return@healthHistoryData
                val receivedAt = store.now()
                if (code != 0) advance("SDK_REJECTED")
                else try { io.execute {
                    if (closed || command(id).get("status").asString !in setOf("running", "accepted")) return@execute
                    try { ingestOnWorker(kind, data, true, device, receivedAt); advance(null) }
                    catch (_: Exception) { advance("STORAGE_OR_MAPPING_FAILED") }
                } } catch (_: Exception) { advance("STORAGE_QUEUE_FULL") }
            }
            main.postDelayed({ if (completed.compareAndSet(false, true)) advance("TIMEOUT") }, 45000)
        } catch (_: Throwable) { if (completed.compareAndSet(false, true)) advance("SDK_OPERATION_FAILED") }
    }
    private fun ingest(kind: String, data: Map<*, *>, history: Boolean) {
        val device = current ?: return
        val epoch=connectionEpoch
        val receivedAt = store.now()
        try { io.execute { if(epoch!=connectionEpoch)return@execute;try { ingestOnWorker(kind, data, history, device, receivedAt) } catch (error: ApiError) { lastError = error.code } catch (_: Exception) { lastError = "STORAGE_OR_MAPPING_FAILED" } } }
        catch (_: Exception) { lastError = "STORAGE_QUEUE_FULL" }
    }
    private fun ingestOnWorker(kind: String, data: Any?, history: Boolean, sourceDevice: String, receivedAt: Long) {
        if (closed) return
        for (sample in WatchSample.fromSdk(kind, sourceDevice, data, receivedAt, history)) capture.receive(sample)
    }
    private fun requirePermissions() {
        val permissions = if (Build.VERSION.SDK_INT >= 31) listOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT) else listOf(Manifest.permission.ACCESS_FINE_LOCATION)
        if (permissions.any { context.checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }) throw SecurityException("BLE_PERMISSION_REQUIRED")
    }
    override fun close() {
        closed = true
        main.post {
            main.removeCallbacksAndMessages(null)
            if (initialized) { YCBTClient.unRegisterBleStateChange(connection); YCBTClient.setReconnect(false); YCBTClient.stopScanBle(); YCBTClient.disconnectBle() }
        }
    }
}
