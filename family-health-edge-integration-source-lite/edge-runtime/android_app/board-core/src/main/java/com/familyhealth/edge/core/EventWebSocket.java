package com.familyhealth.edge.core;

import java.io.*;
import java.net.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;
import com.google.gson.JsonObject;

/** Read-only event references; authorization is rechecked on every poll, not only at handshake. */
final class EventWebSocket {
    private static final AtomicInteger streams=new AtomicInteger();
    static void serve(Socket client,EdgeApi api,String target,Map<String,String> headers) throws IOException {
        if(!URI.create(target).getPath().equals("/v1/events")||!"websocket".equalsIgnoreCase(headers.get("upgrade"))||!"13".equals(headers.get("sec-websocket-version"))||!Arrays.asList(headers.getOrDefault("connection","").toLowerCase(Locale.ROOT).split("\\s*,\\s*")).contains("upgrade")) throw new ApiError(400,"WEBSOCKET_INVALID");
        String key=headers.getOrDefault("sec-websocket-key","");
        try { if(Base64.getDecoder().decode(key).length!=16) throw new IllegalArgumentException(); } catch(Exception error) { throw new ApiError(400,"WEBSOCKET_KEY_INVALID"); }
        EdgeApi.Reply initial=api.dispatch("GET",target,headers,"");
        if(initial.status!=200) throw new ApiError(initial.status,initial.body.getAsJsonObject("error").get("code").getAsString());
        if(streams.incrementAndGet()>2) { streams.decrementAndGet(); throw new ApiError(503,"EVENT_STREAM_LIMIT"); }
        try {
            InputStream input=client.getInputStream();OutputStream output=client.getOutputStream();
            String accept;
            try { accept=Base64.getEncoder().encodeToString(MessageDigest.getInstance("SHA-1").digest((key+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").getBytes(StandardCharsets.US_ASCII))); }
            catch(Exception error) { throw new IOException(error); }
            output.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: "+accept+"\r\n\r\n").getBytes(StandardCharsets.US_ASCII));output.flush();
            client.setSoTimeout(1000);
            long cursor=initial.body.getAsJsonObject("data").get("next_sequence").getAsLong();
            write(output,1,initial.body.toString().getBytes(StandardCharsets.UTF_8));
            long ping=System.currentTimeMillis();
            while(!Thread.currentThread().isInterrupted()&&!client.isClosed()) {
                EdgeApi.Reply reply=api.dispatch("GET","/v1/events?after="+cursor,headers,"");
                if(reply.status!=200) { write(output,8,new byte[]{3,(byte)240}); return; }
                JsonObject data=reply.body.getAsJsonObject("data");long next=data.get("next_sequence").getAsLong();
                if(next!=cursor) { write(output,1,reply.body.toString().getBytes(StandardCharsets.UTF_8));cursor=next; }
                if(System.currentTimeMillis()-ping>15000) { write(output,9,new byte[0]);ping=System.currentTimeMillis(); }
                int first;
                try { first=input.read(); } catch(SocketTimeoutException timeout) { continue; }
                if(first<0) return;
                int second=input.read();
                if(second<0||(first&128)==0||(first&112)!=0||(second&128)==0||(second&127)>125) { write(output,8,new byte[]{3,(byte)234});return; }
                int opcode=first&15;byte[] mask=read(input,4),payload=read(input,second&127);
                for(int i=0;i<payload.length;i++)payload[i]=(byte)(payload[i]^mask[i%4]);
                if(opcode==8){write(output,8,payload);return;}
                if(opcode==9)write(output,10,payload);
                else if(opcode!=10){write(output,8,new byte[]{3,(byte)235});return;}
            }
        } finally { streams.decrementAndGet(); }
    }
    private static byte[] read(InputStream input,int length) throws IOException {
        byte[] bytes=new byte[length];int count=0;
        while(count<length){int n=input.read(bytes,count,length-count);if(n<0)throw new EOFException();count+=n;}return bytes;
    }
    private static void write(OutputStream output,int opcode,byte[] payload) throws IOException {
        output.write(128|opcode);
        if(payload.length<126)output.write(payload.length);
        else if(payload.length<=65535){output.write(126);output.write(payload.length>>8);output.write(payload.length&255);}
        else{output.write(127);output.write(ByteBuffer.allocate(8).putLong(payload.length).array());}
        output.write(payload);output.flush();
    }
}
