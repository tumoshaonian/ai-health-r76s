package com.familyhealth.edge.terminal

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.familyhealth.edge.core.ApiError
import com.familyhealth.edge.core.EdgeApi
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import io.flutter.FlutterInjector
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.embedding.engine.dart.DartExecutor
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.Semaphore

/** Runs the original Dart rules in a service-owned isolate; no second Java rule engine. */
internal class DartAnalysis(private val context: Context) : EdgeApi.Analysis, AutoCloseable {
    private val main = Handler(Looper.getMainLooper())
    private var engine: FlutterEngine? = null
    private var channel: MethodChannel? = null
    private val slots = Semaphore(2)
    @Volatile private var ready = false
    @Volatile private var closed = false
    fun start() { main.post {
        if (closed) return@post
        try {
            val worker = FlutterEngine(context.applicationContext).also { engine = it }
            val bridge = MethodChannel(worker.dartExecutor.binaryMessenger, "com.familyhealth.edge/analysis").also { channel = it }
            bridge.setMethodCallHandler { call, reply ->
                when (call.method) {
                    "ready" -> { ready = true; reply.success(null) }
                    "failed" -> { ready = false; reply.success(null) }
                    else -> reply.notImplemented()
                }
            }
            val bundle = FlutterInjector.instance().flutterLoader().findAppBundlePath()
            worker.dartExecutor.executeDartEntrypoint(DartExecutor.DartEntrypoint(bundle, "boardAnalysisMain"))
        } catch (_: Throwable) { ready = false }
    } }
    override fun evaluate(input: JsonObject): JsonObject {
        if (!ready || closed) throw ApiError(503, "ANALYSIS_NOT_READY")
        if (!slots.tryAcquire()) throw ApiError(503, "ANALYSIS_BUSY")
        val result = CompletableFuture<JsonObject>()
        try {
            main.post {
                if (!ready || closed) { result.completeExceptionally(ApiError(503,"ANALYSIS_NOT_READY")); return@post }
                channel!!.invokeMethod("evaluate", input.toString(), object : MethodChannel.Result {
                    override fun success(value: Any?) {
                        try { result.complete(JsonParser.parseString(value as String).asJsonObject) }
                        catch (_: Exception) { result.completeExceptionally(ApiError(503,"ANALYSIS_INVALID_RESPONSE")) }
                    }
                    override fun error(code: String, message: String?, details: Any?) { result.completeExceptionally(ApiError(422,code)) }
                    override fun notImplemented() { result.completeExceptionally(ApiError(503,"ANALYSIS_NOT_READY")) }
                })
            }
            return result.get(15,TimeUnit.SECONDS)
        } catch (error: java.util.concurrent.ExecutionException) {
            throw (error.cause as? ApiError ?: ApiError(503,"ANALYSIS_FAILED"))
        } catch (_: Exception) { throw ApiError(503,"ANALYSIS_TIMEOUT") }
        finally { slots.release() }
    }
    override fun close() { closed = true; ready = false; main.post { channel?.setMethodCallHandler(null); engine?.destroy(); engine=null; channel=null } }
}
