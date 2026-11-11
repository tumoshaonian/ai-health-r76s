package com.familyhealth.edge.terminal

import android.app.*
import android.content.*
import android.content.pm.ServiceInfo
import android.os.*
import com.familyhealth.edge.core.*
import com.google.gson.JsonObject
import java.util.concurrent.*

class BoardService : Service() {
    companion object { @Volatile internal var instance: BoardService? = null; private set }
    private val io = ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS, ArrayBlockingQueue(1024))
    private var database: AndroidSql? = null
    private var https: BoardHttps? = null
    private var collector: BoardCollector? = null
    private var labHttp: LabHttpEndpoint? = null
    private var analysis: DartAnalysis? = null
    private var store: EdgeStore? = null
    private var capture: Capture? = null
    private var api: EdgeApi? = null
    private var wifiTasks: WifiSetup? = null
    private var network: BoardNetwork? = null
    private var discovery: BoardDiscovery? = null
    @Volatile private var fingerprint = ""
    @Volatile private var failure: String? = null
    override fun onCreate() {
        super.onCreate()
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("board-collection", "家庭健康采集服务", NotificationManager.IMPORTANCE_LOW))
        val intent = PendingIntent.getActivity(this, 0, packageManager.getLaunchIntentForPackage(packageName) ?: Intent(), PendingIntent.FLAG_IMMUTABLE)
        val notification = Notification.Builder(this, "board-collection").setContentTitle("家庭健康终端运行中")
            .setContentText("板端采集和局域网服务").setSmallIcon(android.R.drawable.stat_notify_sync).setContentIntent(intent).setOngoing(true).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(4108, notification, if(BuildConfig.BOARD_LAB) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE) else startForeground(4108, notification)
        instance = this
        io.execute {
            try {
                val keys = BoardKeys()
                val sql = AndroidSql(this).also { database = it }
                val records = EdgeStore(sql, keys.cipher(), System::currentTimeMillis).also { store = it }
                val receiver = Capture(records).also { capture = it }
                val application = EdgeApi(records, receiver).also { api = it }
                application.setTerminalStatus { terminalStatus(records) }
                val factory=application.setup().factoryMaterial()
                if(!BuildConfig.BOARD_LAB){
                    val controller=BoardNetwork(this,factory).also {network=it}
                    wifiTasks=WifiSetup(records,controller).also {application.setWifi(it)}
                }
                if(BuildConfig.BOARD_LAB) {
                    val input=LabInput(records,receiver)
                    application.setTestInput(input::receive)
                    labHttp=LabHttpEndpoint(application,18101)
                }
                try {
                    val (tls, pin) = keys.tls()
                    fingerprint = pin
                    https = BoardHttps(tls, application)
                    discovery=BoardDiscovery(this,records.terminalId())
                } catch(error: Throwable) {
                    if(!BuildConfig.BOARD_LAB) throw error
                    failure="LAB_TLS_NOT_READY"
                }
                network?.start()
                // Network/claim endpoints stay available even if an optional engine or BLE fails.
                try {val analyzer=DartAnalysis(this).also {analysis=it};application.setAnalysis(analyzer);analyzer.start()} catch(_: Throwable){failure="ANALYSIS_START_FAILED"}
                try {val sdk=CollectorFactory.create(this,records,receiver,io).also {collector=it};application.setControl(sdk);sdk.start()} catch(_: Throwable){failure="SDK_INITIALIZATION_FAILED"}
            } catch (_: Throwable) { failure = "BOARD_START_FAILED" }
        }
    }
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        io.execute {collector?.start()}
        if(intent?.getStringExtra("local_setup_action")!=null)io.execute {
            val application=api?:return@execute
            when(intent.getStringExtra("local_setup_action")){
                "factory_export"->{val material=application.setup().factoryMaterial();material.addProperty("certificate_sha256",fingerprint)
                    java.io.File(filesDir,"factory-label.json").writeText(material.toString())}
                "recovery"->application.setup().openRecoveryWindow()
            }
        }
        return START_STICKY
    }
    private fun terminalStatus(records: EdgeStore): JsonObject = JsonObject().apply {
        val connectivity=getSystemService(android.net.ConnectivityManager::class.java)
        val network=connectivity.activeNetwork
        val storage=android.os.StatFs(filesDir.absolutePath)
        val databaseFile=getDatabasePath("family-health-board.db")
        val packageInfo=packageManager.getPackageInfo(packageName,0)
        addProperty("service_running",instance===this@BoardService)
        addProperty("network_connected",network!=null)
        addProperty("ip",network?.let { connectivity.getLinkProperties(it)?.linkAddresses?.firstOrNull { address -> address.address is java.net.Inet4Address && !address.address.isLoopbackAddress }?.address?.hostAddress })
        addProperty("storage_total_bytes",storage.totalBytes);addProperty("storage_used_bytes",storage.totalBytes-storage.availableBytes)
        addProperty("database_size_bytes",listOf(databaseFile,java.io.File(databaseFile.path+"-wal"),java.io.File(databaseFile.path+"-shm")).sumOf { if(it.exists())it.length() else 0L })
        addProperty("database_ok",records.databaseHealthy());addProperty("app_version",packageInfo.versionName)
        addProperty("android_version",Build.VERSION.RELEASE);addProperty("firmware_build",Build.DISPLAY)
        addProperty("lab_mode",BuildConfig.BOARD_LAB);addProperty("updated_at",EdgeStore.instant(records.now()))
        addProperty("network_error",this@BoardService.network?.lastError);addProperty("discovery_error",discovery?.error)
    }
    override fun onBind(intent: Intent?): IBinder? = null
    internal fun local(method: String, arguments: Map<*, *>): JsonObject {
        val application = api ?: throw ApiError(503, failure ?: "SERVICE_STARTING")
        val records = store ?: throw ApiError(503, "SERVICE_STARTING")
        val receiver = capture ?: throw ApiError(503, "SERVICE_STARTING")
        return when (method) {
            "snapshot" -> JsonObject().apply {
                addProperty("terminal_id", records.terminalId()); addProperty("service_running", https != null || labHttp != null)
                addProperty("lab_mode",BuildConfig.BOARD_LAB);if(BuildConfig.BOARD_LAB)addProperty("lab_http_port",18101)
                addProperty("https_port", 18100); addProperty("certificate_sha256", fingerprint); addProperty("failure", failure)
                add("sdk", application.control()?.status()); add("members", com.google.gson.Gson().toJsonTree(records.members()))
                add("devices", com.google.gson.Gson().toJsonTree(records.devices())); add("pending", com.google.gson.Gson().toJsonTree(receiver.pending()))
                add("latest_by_metric_by_member", JsonObject().apply {
                    for (member in records.members()) {
                        val id = member.get("member_id").asString
                        add(id, JsonObject().apply {
                            for (metric in WatchSample.UNITS.keys.sorted()) {
                                val latest = records.measurements(id, 1, null, metric)
                                if (latest.isNotEmpty()) add(metric, latest[0])
                            }
                        })
                    }
                })
                add("latest_by_member", JsonObject().apply {
                    for (member in records.members()) {
                        val id = member.get("member_id").asString
                        val latest = records.measurements(id, 1, null)
                        add(id, latest.firstOrNull() ?: com.google.gson.JsonNull.INSTANCE)
                    }
                })
            }
            "pairing" -> application.newPairing("admin",arguments["member_id"] as? String).apply { addProperty("certificate_sha256", fingerprint) }
            "createMember" -> FamilyService(records).create(com.google.gson.Gson().toJsonTree(arguments).asJsonObject)
            "bind" -> { val device = arguments["device_id"] as String;val member=arguments["member_id"] as String
                records.member(member)
                records.devices().firstOrNull {it.get("device_id").asString==device}?.get("member_id")?.let {if(!it.isJsonNull&&it.asString!=member)application.control()?.stop(device)}
                records.bind(device,member); receiver.discardDevice(device); JsonObject() }
            "authorizeCapture" -> { records.authorizeCapture(arguments["device_id"] as String, arguments["confirmed"] == true); JsonObject() }
            "confirm" -> receiver.confirm(arguments["pending_id"] as String, arguments["member_id"] as? String)
            "analysis" -> application.localReport(arguments["member_id"] as String).let { report ->
                report.getAsJsonObject("analysis").apply { add("report_id",report.get("report_id")) }
            }
            "command" -> application.control()!!.submit(arguments["type"] as String, arguments["device_id"] as? String)
            "commandStatus" -> application.control()!!.command(arguments["command_id"] as String)
            else -> throw ApiError(404, "LOCAL_METHOD_NOT_FOUND")
        }
    }
    internal fun invoke(method: String, arguments: Map<*, *>, callback: (JsonObject?, String?) -> Unit) {
        try { io.execute { try { callback(local(method, arguments), null) } catch (error: ApiError) { callback(null, error.code) } catch (_: Exception) { callback(null, "BOARD_OPERATION_FAILED") } } }
        catch (_: RejectedExecutionException) { callback(null, "BOARD_BUSY") }
    }
    override fun onDestroy() {
        instance = null
        collector?.close()
        discovery?.close();wifiTasks?.close();network?.close()
        analysis?.close()
        Thread {
            https?.close()
            labHttp?.close()
            io.shutdown(); io.awaitTermination(15, TimeUnit.SECONDS)
            if (io.isTerminated) database?.close()
        }.start()
        super.onDestroy()
    }
    override fun onTimeout(startId: Int,fgsType: Int) {stopSelf()}
}

class BoardBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if(BuildConfig.BOARD_LAB) return
        if (intent.action != Intent.ACTION_BOOT_COMPLETED || !context.getSharedPreferences("board-service", Context.MODE_PRIVATE).getBoolean("enabled", true)) return
        try { context.startForegroundService(Intent(context, BoardService::class.java)) } catch (_: Exception) { /* Remains stopped until the trusted on-board UI can restart it. */ }
    }
}

/** DUMP-protected receiver for factory USB tooling; never reachable through the network API. */
class BoardSetupReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context,intent: Intent){
        val operation=when(intent.action){"com.familyhealth.edge.FACTORY_EXPORT"->"factory_export";"com.familyhealth.edge.OPEN_RECOVERY"->"recovery";else->return}
        context.startForegroundService(Intent(context,BoardService::class.java).putExtra("local_setup_action",operation))
    }
}
