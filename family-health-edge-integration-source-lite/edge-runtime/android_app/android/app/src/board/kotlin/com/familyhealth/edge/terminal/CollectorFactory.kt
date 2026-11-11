package com.familyhealth.edge.terminal
import android.content.Context
import com.familyhealth.edge.core.*
import java.util.concurrent.Executor

internal object CollectorFactory {
    fun create(context: Context,store: EdgeStore,capture: Capture,io: Executor): BoardCollector = YuchengCollector(context,store,capture,io)
}
