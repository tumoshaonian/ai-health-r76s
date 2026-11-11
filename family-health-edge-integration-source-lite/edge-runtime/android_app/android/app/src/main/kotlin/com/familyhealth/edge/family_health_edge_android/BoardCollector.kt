package com.familyhealth.edge.terminal
import com.familyhealth.edge.core.EdgeApi

internal interface BoardCollector : EdgeApi.Control, AutoCloseable {
    fun start()
}
