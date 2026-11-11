package com.familyhealth.edge.core;
import java.io.*;
import java.net.*;
import java.util.*;
import java.util.concurrent.*;

/** Local-only development adapter, sharing the exact HTTP router used by TLS. */
public final class LabHttpEndpoint implements AutoCloseable {
    private final ServerSocket listener;
    private final Set<Socket> clients=ConcurrentHashMap.newKeySet();
    private final ThreadPoolExecutor workers=new ThreadPoolExecutor(4,4,0,TimeUnit.SECONDS,new ArrayBlockingQueue<>(8),r->{Thread t=new Thread(r,"lab-http");t.setDaemon(true);return t;});
    public LabHttpEndpoint(EdgeApi api,int port) throws IOException {
        listener=new ServerSocket(port,8,InetAddress.getByName("127.0.0.1"));
        Thread acceptor=new Thread(()->{
            while(!listener.isClosed())try{
                Socket client=listener.accept();client.setSoTimeout(10000);clients.add(client);
                try {workers.execute(()->{try(Socket socket=client){HttpTransport.handle(socket,api);}catch(Exception ignored){}finally{clients.remove(client);}});}
                catch(RejectedExecutionException busy){clients.remove(client);client.close();}
            }catch(IOException error){if(listener.isClosed())break;}
        },"lab-http-accept");acceptor.setDaemon(true);acceptor.start();
    }
    public int port(){return listener.getLocalPort();}
    public InetAddress address(){return listener.getInetAddress();}
    public void close() throws IOException {listener.close();for(Socket client:clients)try{client.close();}catch(IOException ignored){}workers.shutdownNow();}
}
