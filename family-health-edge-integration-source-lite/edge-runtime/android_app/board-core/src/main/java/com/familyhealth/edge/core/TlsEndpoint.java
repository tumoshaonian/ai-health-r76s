package com.familyhealth.edge.core;
import java.net.*;
import javax.net.ssl.*;
import java.util.Set;
import java.util.concurrent.*;
public final class TlsEndpoint implements AutoCloseable {
    private final SSLServerSocket server;
    private final ThreadPoolExecutor workers=new ThreadPoolExecutor(2,4,30,TimeUnit.SECONDS,new ArrayBlockingQueue<>(8));
    private final Set<SSLSocket> clients=ConcurrentHashMap.newKeySet();
    private final Thread acceptor;
    private volatile boolean closed;
    public TlsEndpoint(SSLContext context,EdgeApi api,InetAddress address,int port) throws Exception {
        server=(SSLServerSocket)context.getServerSocketFactory().createServerSocket(port,8,address);
        server.setEnabledProtocols(java.util.Arrays.stream(server.getSupportedProtocols()).filter(p->p.equals("TLSv1.2")||p.equals("TLSv1.3")).toArray(String[]::new));
        acceptor=new Thread(()->{
            while(!closed) {
                SSLSocket socket;
                try{socket=(SSLSocket)server.accept();}catch(Exception error){break;}
                clients.add(socket);
                try{workers.execute(()->{
                    try(SSLSocket client=socket){client.setSoTimeout(10000);client.startHandshake();HttpTransport.handle(client,api);}
                    catch(Exception ignored){}finally{clients.remove(socket);}
                });}catch(RejectedExecutionException error){clients.remove(socket);try{socket.close();}catch(Exception ignored){}}
            }
        },"board-https");
        acceptor.setDaemon(true); acceptor.start();
    }
    public int port() { return server.getLocalPort(); }
    public void close() {
        closed=true;
        try{server.close();}catch(Exception ignored){}
        for(SSLSocket client:clients)try{client.close();}catch(Exception ignored){}
        workers.shutdownNow();
        try{workers.awaitTermination(12,TimeUnit.SECONDS);acceptor.join(1000);}catch(InterruptedException error){Thread.currentThread().interrupt();}
    }
}
