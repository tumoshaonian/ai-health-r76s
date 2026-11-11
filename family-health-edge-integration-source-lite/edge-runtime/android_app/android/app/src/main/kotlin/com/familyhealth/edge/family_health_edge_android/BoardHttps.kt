package com.familyhealth.edge.terminal

import com.familyhealth.edge.core.EdgeApi
import com.familyhealth.edge.core.TlsEndpoint
import java.net.InetAddress
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocket

internal class BoardHttps(context: SSLContext, private val api: EdgeApi) : AutoCloseable {
    private val endpoint = TlsEndpoint(context, api, InetAddress.getByName("0.0.0.0"), 18100)
    override fun close() = endpoint.close()
}
