package com.familyhealth.edge.terminal

import android.Manifest
import android.annotation.SuppressLint
import android.app.admin.DevicePolicyManager
import android.content.*
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.*
import android.os.*
import com.familyhealth.edge.core.*
import com.google.gson.*
import java.util.function.Consumer

/** Headless Wi-Fi changes require system/device-owner provisioning; ordinary APKs fail explicitly. */
@Suppress("DEPRECATION")
@SuppressLint("MissingPermission")
internal class BoardNetwork(private val context: Context, private val factory: JsonObject) : WifiSetup.Backend, AutoCloseable {
    private val main=Handler(Looper.getMainLooper())
    private val wifi=context.applicationContext.getSystemService(WifiManager::class.java)
    private val connectivity=context.getSystemService(ConnectivityManager::class.java)
    private val journal=context.getSharedPreferences("board-network-journal",Context.MODE_PRIVATE)
    @Volatile private var state="initializing"
    @Volatile internal var lastError: String?=null
    private var scanReceiver: BroadcastReceiver?=null
    private var generation=0
    private var closed=false
    private var hotspot=false
    private fun granted(name: String)=context.checkSelfPermission(name)==PackageManager.PERMISSION_GRANTED
    private fun configurable(): Boolean {
        val policy=context.getSystemService(DevicePolicyManager::class.java)
        return wifi!=null && (context.applicationInfo.flags and ApplicationInfo.FLAG_SYSTEM != 0 || policy?.isDeviceOwnerApp(context.packageName)==true)
    }
    override fun status()=JsonObject().apply {
        addProperty("setup_state",state)
        add("capabilities",JsonObject().apply {
            addProperty("wifi_scan",wifi!=null&&granted(Manifest.permission.ACCESS_FINE_LOCATION))
            addProperty("wifi_configure",configurable())
            add("ap_sta_concurrent",JsonNull.INSTANCE)
        })
    }
    fun start() = main.post {
        if (journal.getBoolean("switching", false)) {
            restore()
        } else {
            val hasSavedWifi = journal.getBoolean("wifi_configured", false) ||
                runCatching { wifi?.configuredNetworks?.isNotEmpty() == true }.getOrDefault(false)
            waitForWifi(if (hasSavedWifi) 20 else 0)
        }
    }

    private fun waitForWifi(secondsRemaining: Int) {
        if (closed) return
        if (address() != null) {
            state = "lan_ready"
        } else if (secondsRemaining == 0) {
            startHotspot()
        } else {
            main.postDelayed({ waitForWifi(secondsRemaining - 1) }, 1000)
        }
    }

    private fun clearSwitchJournal(connected: Boolean = false) {
        val editor = journal.edit().remove("previous").remove("candidate").remove("switching")
        if (connected) editor.putBoolean("wifi_configured", true)
        editor.commit()
    }
    private fun address(): String? {
        val net=connectivity.activeNetwork?:return null
        val caps=connectivity.getNetworkCapabilities(net)?:return null
        if(!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI))return null
        return connectivity.getLinkProperties(net)?.linkAddresses?.firstOrNull {it.address is java.net.Inet4Address&&!it.address.isLoopbackAddress}?.address?.hostAddress
    }
    private fun startHotspot(){
        if(closed||hotspot)return
        try {
            if(wifi==null||!granted("android.permission.NETWORK_SETTINGS")||
                !granted("android.permission.NETWORK_STACK")||!granted("android.permission.TETHER_PRIVILEGED"))
                throw ApiError(503,"HOTSPOT_SYSTEM_PERMISSION_REQUIRED")
            if(Build.VERSION.SDK_INT<30)throw ApiError(503,"HOTSPOT_CONFIGURATION_UNAVAILABLE")
            val configuration=SoftApConfiguration.Builder().apply {
                javaClass.getMethod("setSsid",String::class.java).invoke(this,factory.get("ap_ssid").asString)
                javaClass.getMethod("setPassphrase",String::class.java,Int::class.javaPrimitiveType).invoke(this,factory.get("ap_password").asString,SoftApConfiguration.SECURITY_TYPE_WPA2_PSK)
            }.build()
            // System API is deliberately guarded; no root shell or hidden-API bypass is used.
            val accepted=wifi.javaClass.getMethod("startTetheredHotspot",SoftApConfiguration::class.java).invoke(wifi,configuration) as Boolean
            if(!accepted)throw ApiError(503,"HOTSPOT_START_FAILED")
            // Request acceptance is not proof that a radio/AP interface is ready.
            main.postDelayed({if(!closed){
                val enabled=runCatching {wifi.javaClass.getMethod("isWifiApEnabled").invoke(wifi) as Boolean}.getOrDefault(false)
                hotspot=enabled;state=if(enabled)"ap_ready" else "unavailable";if(!enabled)lastError="HOTSPOT_START_FAILED"
            }},2000)
        }catch(error: Throwable){state="unavailable";lastError=if(error is ApiError)error.code else "HOTSPOT_CONFIGURATION_UNAVAILABLE"}
    }
    private fun stopHotspot(){if(!hotspot)return;runCatching {wifi.javaClass.getMethod("stopSoftAp").invoke(wifi)};hotspot=false}
    override fun scan(success: Consumer<JsonArray>, failure: Consumer<String>){main.post {
        if(closed||wifi==null||!granted(Manifest.permission.ACCESS_FINE_LOCATION)){failure.accept("WIFI_SCAN_UNAVAILABLE");return@post}
        val started=SystemClock.elapsedRealtime()*1000
        val receiver=object: BroadcastReceiver(){override fun onReceive(c: Context?,intent: Intent?){
            if(intent?.action!=WifiManager.SCAN_RESULTS_AVAILABLE_ACTION)return
            scanReceiver=null;runCatching {context.unregisterReceiver(this)}
            if(!intent.getBooleanExtra(WifiManager.EXTRA_RESULTS_UPDATED,false)){failure.accept("WIFI_SCAN_FAILED");return}
            try{val results=JsonArray();wifi.scanResults.filter {it.timestamp>=started}.forEach {result->
                val security=when {result.capabilities.contains("EAP")->"unsupported";result.capabilities.contains("SAE")&&result.capabilities.contains("PSK")->"wpa2_wpa3_transition";result.capabilities.contains("SAE")->"wpa3_sae";result.capabilities.contains("PSK")->"wpa2_psk";result.capabilities.contains("WEP")->"unsupported";else->"open"}
                results.add(JsonObject().apply {addProperty("ssid",result.SSID);addProperty("bssid",result.BSSID);addProperty("security",security);addProperty("signal_dbm",result.level);addProperty("connectable",security!="unsupported")})
            };success.accept(results)}catch(_: Exception){failure.accept("WIFI_SCAN_UNAVAILABLE")}
        }}
        try{
            val filter=IntentFilter(WifiManager.SCAN_RESULTS_AVAILABLE_ACTION)
            if(Build.VERSION.SDK_INT>=33)context.registerReceiver(receiver,filter,Context.RECEIVER_NOT_EXPORTED) else context.registerReceiver(receiver,filter)
            scanReceiver=receiver
            if(!wifi.startScan()){context.unregisterReceiver(receiver);scanReceiver=null;failure.accept("WIFI_SCAN_THROTTLED")}
            else main.postDelayed({if(scanReceiver===receiver){runCatching {context.unregisterReceiver(receiver)};scanReceiver=null;failure.accept("WIFI_SCAN_TIMEOUT")}},14000)
        }catch(_: Exception){runCatching {context.unregisterReceiver(receiver)};scanReceiver=null;failure.accept("WIFI_SCAN_UNAVAILABLE")}
    }}
    override fun connect(request: JsonObject,success: Consumer<JsonObject>,failure: Consumer<String>){main.post {
        if(closed||!configurable()){failure.accept("WIFI_CONFIGURATION_UNAVAILABLE");return@post}
        val ssid=request.get("ssid").asString
        try {
            if(wifi.connectionInfo.ssid.removeSurrounding("\"")==ssid&&address()!=null){success.accept(JsonObject().apply{addProperty("address",address());addProperty("service_port",18100)});return@post}
            val quote={text: String -> "\""+text.replace("\\","\\\\").replace("\"","\\\"")+"\""}
            // Do not overwrite a saved network whose old PSK Android does not let us read for rollback.
            if(wifi.configuredNetworks?.any {it.SSID==quote(ssid)}==true){failure.accept("WIFI_SAVED_NETWORK_CONFLICT");return@post}
            val configuration=WifiConfiguration().apply {
                SSID=quote(ssid);hiddenSSID=request.get("hidden")?.asBoolean?:false
                if(request.has("bssid"))BSSID=request.get("bssid").asString
                when(request.get("security").asString){
                    "open"->allowedKeyManagement.set(WifiConfiguration.KeyMgmt.NONE)
                    "wpa3_sae"->{if(Build.VERSION.SDK_INT<29)throw ApiError(400,"WIFI_SECURITY_UNSUPPORTED");allowedKeyManagement.set(WifiConfiguration.KeyMgmt.SAE);preSharedKey=quote(request.get("password").asString);javaClass.getField("requirePMF").setBoolean(this,true)}
                    else->{allowedKeyManagement.set(WifiConfiguration.KeyMgmt.WPA_PSK);preSharedKey=quote(request.get("password").asString)}
                }
            }
            val previous=wifi.connectionInfo.networkId
            // Persist rollback intent before touching AP/STA. Passwords stay in encrypted core/system stores.
            journal.edit().putInt("previous",previous).putBoolean("switching",true).commit()
            stopHotspot();if(!wifi.isWifiEnabled&&!wifi.setWifiEnabled(true))throw ApiError(503,"WIFI_CONFIGURATION_UNAVAILABLE")
            val target=wifi.addNetwork(configuration);if(target<0)throw ApiError(503,"WIFI_CONFIGURATION_UNAVAILABLE")
            journal.edit().putInt("candidate",target).commit()
            if(!wifi.enableNetwork(target,true)||!wifi.reconnect())throw ApiError(503,"WIFI_CONNECTION_FAILED")
            state="joining";val run=++generation
            val poll=object: Runnable {override fun run(){
                if(closed||run!=generation)return
                if(wifi.connectionInfo.networkId==target&&address()!=null){
                    state="lan_ready";clearSwitchJournal(connected = true);success.accept(JsonObject().apply {addProperty("address",address());addProperty("service_port",18100)})
                }else main.postDelayed(this,1000)
            }}
            main.post(poll);main.postDelayed({if(run==generation&&state=="joining"){generation++;failure.accept("WIFI_CONNECTION_TIMEOUT")}},60000)
        }catch(error: Throwable){failure.accept(if(error is ApiError)error.code else "WIFI_CONNECTION_FAILED")}
    }}
    override fun restore(){main.post {
        generation++
        try{val previous=journal.getInt("previous",-1);val candidate=journal.getInt("candidate",-1)
            if(candidate>=0&&candidate!=previous)wifi?.removeNetwork(candidate)
            if(previous>=0){wifi?.enableNetwork(previous,true);wifi?.reconnect()}
            clearSwitchJournal()
        }catch(_: Exception){lastError="WIFI_RESTORE_FAILED"}
        main.postDelayed({if(!closed){if(address()!=null)state="lan_ready" else startHotspot()}},5000)
    }}
    override fun close(){closed=true;main.removeCallbacksAndMessages(null);scanReceiver?.let {runCatching {context.unregisterReceiver(it)}};scanReceiver=null;stopHotspot()}
}

internal class BoardDiscovery(context: Context,terminalId: String) : AutoCloseable {
    private val nsd=context.getSystemService(NsdManager::class.java)
    @Volatile internal var error: String?=null
    private var registered=false
    private val listener=object: NsdManager.RegistrationListener {
        override fun onServiceRegistered(info: NsdServiceInfo){registered=true}
        override fun onRegistrationFailed(info: NsdServiceInfo,code: Int){error="DISCOVERY_REGISTRATION_FAILED"}
        override fun onServiceUnregistered(info: NsdServiceInfo){registered=false}
        override fun onUnregistrationFailed(info: NsdServiceInfo,code: Int){error="DISCOVERY_UNREGISTER_FAILED"}
    }
    init {try{nsd.registerService(NsdServiceInfo().apply {
        serviceName="FamilyHealth-"+terminalId.take(8);serviceType="_family-health._tcp.";port=18100
        setAttribute("terminal_id",terminalId);setAttribute("api_version","2.1.0")
    },NsdManager.PROTOCOL_DNS_SD,listener)}catch(_: Exception){error="DISCOVERY_UNAVAILABLE"}}
    override fun close(){runCatching {nsd.unregisterService(listener)}}
}
