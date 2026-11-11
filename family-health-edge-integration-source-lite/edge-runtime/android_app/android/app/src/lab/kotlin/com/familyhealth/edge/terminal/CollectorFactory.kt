package com.familyhealth.edge.terminal
import android.content.Context
import com.familyhealth.edge.core.*
import com.google.gson.JsonObject
import java.util.concurrent.Executor

/** Deliberately no dependency on or initialization of the vendor Bluetooth SDK. */
internal object CollectorFactory {
    @Suppress("UNUSED_PARAMETER")
    fun create(context: Context,store: EdgeStore,capture: Capture,io: Executor): BoardCollector = object : BoardCollector {
        override fun start() {}
        override fun close() {}
        override fun stop(device: String) {} // No BLE operation exists to cancel in this adapter.
        override fun status()=JsonObject().apply {addProperty("sdk","LAB_TEST_INPUT");addProperty("state","lab_ready");addProperty("simulated",true)}
        override fun submit(type: String,device: String?): JsonObject = throw ApiError(409,"LAB_HAS_NO_BLUETOOTH")
        override fun command(id: String): JsonObject = throw ApiError(404,"COMMAND_NOT_FOUND")
    }
}
