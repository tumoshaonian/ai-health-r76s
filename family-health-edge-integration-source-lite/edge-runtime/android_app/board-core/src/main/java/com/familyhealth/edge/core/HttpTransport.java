package com.familyhealth.edge.core;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.charset.*;
import java.util.*;
import java.net.Socket;
import javax.net.ssl.SSLSocket;
public final class HttpTransport {
    public static void handle(InputStream input,OutputStream output,EdgeApi api) throws IOException {
        handle(input,output,api,null);
    }
    public static void handle(Socket client,EdgeApi api) throws IOException {
        handle(client.getInputStream(),client.getOutputStream(),api,client);
    }
    private static void handle(InputStream input,OutputStream output,EdgeApi api,Socket client) throws IOException {
        EdgeApi.Reply reply;
        try {
            String[] request=line(input,4096).split(" ");
            if(request.length!=3||!request[2].equals("HTTP/1.1")||!Set.of("GET","POST","PATCH","DELETE").contains(request[0])) throw new ApiError(400,"HTTP_REQUEST_INVALID");
            Map<String,String> headers=new HashMap<>(); int total=0;
            while(true) {
                String header=line(input,8192); if(header.isEmpty()) break;
                total+=header.length(); if(total>16384) throw new ApiError(431,"HEADERS_TOO_LARGE");
                int colon=header.indexOf(':'); if(colon<1) throw new ApiError(400,"HEADER_INVALID");
                String key=header.substring(0,colon).toLowerCase(Locale.ROOT);
                if(!key.matches("[a-z0-9-]+")||headers.put(key,header.substring(colon+1).trim())!=null) throw new ApiError(400,"HEADER_INVALID");
            }
            if(headers.containsKey("transfer-encoding")) throw new ApiError(400,"TRANSFER_ENCODING_UNSUPPORTED");
            String lengthText=headers.getOrDefault("content-length","0");
            if(!lengthText.matches("[0-9]{1,9}")) throw new ApiError(400,"CONTENT_LENGTH_INVALID");
            int length=Integer.parseInt(lengthText); if(length>65536) throw new ApiError(413,"BODY_TOO_LARGE");
            if(request[0].equals("GET")&&length!=0) throw new ApiError(400,"GET_BODY_UNSUPPORTED");
            byte[] body=new byte[length]; int read=0;
            while(read<length) { int count=input.read(body,read,length-read); if(count<0) throw new ApiError(400,"BODY_INCOMPLETE"); read+=count; }
            String json=StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(body)).toString();
            if(headers.containsKey("upgrade")) {
                if(client==null||!request[0].equals("GET")||length!=0) throw new ApiError(400,"WEBSOCKET_INVALID");
                EventWebSocket.serve(client,api,request[1],headers);
                return;
            }
            reply=api.dispatch(request[0],request[1],headers,json,
                client instanceof SSLSocket tls ? tls.getSession() : null);
        } catch(ApiError error) { reply=EdgeApi.error(error.status,error.code); }
        catch(IllegalArgumentException|CharacterCodingException error) { reply=EdgeApi.error(400,"HTTP_REQUEST_INVALID"); }
        byte[] response=reply.body.toString().getBytes(StandardCharsets.UTF_8);
        output.write(("HTTP/1.1 "+reply.status+" Response\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: "+response.length+"\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
        output.write(response); output.flush();
        reply.afterSent.run();
    }
    private static String line(InputStream input,int limit) throws IOException {
        ByteArrayOutputStream value=new ByteArrayOutputStream();
        while(true) {
            int next=input.read(); if(next<0) throw new ApiError(400,"HTTP_INCOMPLETE");
            if(next=='\r') { if(input.read()!='\n') throw new ApiError(400,"HTTP_LINE_INVALID"); break; }
            if(next<' '||next>126||value.size()>=limit) throw new ApiError(400,"HTTP_LINE_INVALID"); value.write(next);
        } return value.toString(StandardCharsets.US_ASCII.name());
    }
}
