package com.familyhealth.edge.core;

import com.google.gson.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Consumer;

/** Network tasks survive address changes. Only the Android adapter touches network configuration. */
public final class WifiSetup implements AutoCloseable {
    public interface Backend {
        JsonObject status();
        void scan(Consumer<JsonArray> success,Consumer<String> failure);
        void connect(JsonObject request,Consumer<JsonObject> success,Consumer<String> failure);
        void restore();
    }
    private final EdgeStore store;private final Backend backend;
    private final ScheduledExecutorService timer=Executors.newSingleThreadScheduledExecutor(r->{Thread t=new Thread(r,"wifi-timeout");t.setDaemon(true);return t;});
    public WifiSetup(EdgeStore store,Backend backend){this.store=store;this.backend=backend;
        synchronized(store){for(String kind:List.of("wifi_scan","wifi_connection"))for(JsonObject task:store.documents(kind,null)){
            if(active(task)){fail(kind,task,"NETWORK_TASK_INTERRUPTED");backend.restore();}
        }}
    }
    public JsonObject status(){return backend.status().deepCopy();}
    private void require(String capability){JsonObject status=backend.status();JsonObject caps=status.getAsJsonObject("capabilities");
        if(caps==null||!caps.has(capability)||caps.get(capability).isJsonNull()||!caps.get(capability).getAsBoolean())throw new ApiError(503,capability.equals("wifi_scan")?"WIFI_SCAN_UNAVAILABLE":"WIFI_CONFIGURATION_UNAVAILABLE");}
    private static boolean active(JsonObject t){return Set.of("accepted","running","connecting").contains(t.get("status").getAsString());}
    private void sweep(){for(String kind:List.of("wifi_scan","wifi_connection"))for(JsonObject task:store.documents(kind,null)){
        long age=store.now()-task.get("created_ms").getAsLong();String id=task.get(kind.equals("wifi_scan")?"scan_id":"connection_id").getAsString();
        if(age>86400000L)store.removeDocument(kind,id);
        else if(active(task)&&age>(kind.equals("wifi_scan")?15000:65000)){boolean switched=task.get("status").getAsString().equals("connecting");fail(kind,task,"NETWORK_TASK_TIMEOUT");if(switched)backend.restore();}
    }}
    public JsonObject scan(JsonObject body,String owner){FamilyService.keys(body,Set.of());require("wifi_scan");synchronized(store){sweep();
        for(JsonObject existing:store.documents("wifi_scan",null))if(active(existing)){
            if(owner!=null&&(!existing.has("account_id")||!owner.equals(existing.get("account_id").getAsString())))throw new ApiError(409,"NETWORK_BUSY");
            return visible(existing);
        }
        for(JsonObject existing:store.documents("wifi_connection",null))if(active(existing))throw new ApiError(409,"NETWORK_BUSY");
        JsonObject task=task("scan_id");if(owner!=null)task.addProperty("account_id",owner);task.addProperty("status","running");String id=task.get("scan_id").getAsString();store.putDocument("wifi_scan",id,null,task);
        try{backend.scan(networks->{synchronized(store){JsonObject current=store.document("wifi_scan",id);if(current==null||!active(current))return;
            JsonArray clean=new JsonArray();for(JsonElement raw:networks){JsonObject item=raw.getAsJsonObject(),out=new JsonObject();for(String key:List.of("ssid","bssid","security","signal_dbm","connectable"))if(item.has(key))out.add(key,item.get(key).deepCopy());clean.add(out);}
            current.add("networks",clean);finish("wifi_scan",current,"succeeded",null);
        }},error->{synchronized(store){JsonObject current=store.document("wifi_scan",id);if(current!=null&&active(current))fail("wifi_scan",current,error);}});}catch(Exception e){fail("wifi_scan",task,"WIFI_SCAN_FAILED");}
        timer.schedule(()->timeout("wifi_scan",id,"WIFI_SCAN_TIMEOUT"),15,TimeUnit.SECONDS);return visible(task);
    }}
    public JsonObject connection(JsonObject body,String account){require("wifi_configure");
        FamilyService.keys(body,Set.of("client_request_id","ssid","security","password","hidden","bssid"));
        String request=FamilyService.text(body,"client_request_id",128,true),ssid=rawText(body,"ssid",true),security=FamilyService.text(body,"security",32,true);
        if(!request.matches("[A-Za-z0-9_-]{16,128}")||ssid.getBytes(StandardCharsets.UTF_8).length>32)throw new ApiError(400,"WIFI_PARAMETERS_INVALID");
        if(!Set.of("open","wpa2_psk","wpa3_sae","wpa2_wpa3_transition").contains(security))throw new ApiError(400,"WIFI_SECURITY_UNSUPPORTED");
        String password=rawText(body,"password",false);
        if(security.equals("open")?password!=null&&!password.isEmpty():password==null||password.getBytes(StandardCharsets.UTF_8).length<8||password.getBytes(StandardCharsets.UTF_8).length>63)throw new ApiError(400,"WIFI_PASSWORD_INVALID");
        if(body.has("hidden")&&(!body.get("hidden").isJsonPrimitive()||!body.get("hidden").getAsJsonPrimitive().isBoolean()))throw new ApiError(400,"WIFI_PARAMETERS_INVALID");
        if(body.has("bssid")&&!rawText(body,"bssid",true).matches("(?i)([0-9a-f]{2}:){5}[0-9a-f]{2}"))throw new ApiError(400,"WIFI_PARAMETERS_INVALID");
        synchronized(store){sweep();String hash=EdgeStore.sha256(canonical(body));
            for(JsonObject existing:store.documents("wifi_connection",null))if(existing.get("client_request_id").getAsString().equals(request)){
                if(!account.equals(existing.get("account_id").getAsString()))throw new ApiError(409,"IDEMPOTENCY_CONFLICT");
                if(!existing.get("request_hash").getAsString().equals(hash))throw new ApiError(409,"IDEMPOTENCY_CONFLICT");return visible(existing);
            }
            for(String kind:List.of("wifi_scan","wifi_connection"))for(JsonObject existing:store.documents(kind,null))if(active(existing))throw new ApiError(409,"NETWORK_BUSY");
            JsonObject task=task("connection_id");task.addProperty("client_request_id",request);task.addProperty("target_ssid",ssid);task.addProperty("ap_may_disconnect",true);
            task.addProperty("account_id",account);task.addProperty("request_hash",hash);task.add("request",body.deepCopy());store.putDocument("wifi_connection",task.get("connection_id").getAsString(),null,task);return visible(task);
        }
    }
    private static String canonical(JsonObject body){JsonObject sorted=new JsonObject();for(String key:new TreeSet<>(body.keySet()))sorted.add(key,body.get(key));return sorted.toString();}
    private static String rawText(JsonObject body,String key,boolean required){JsonElement value=body.get(key);if(value==null||value.isJsonNull()){if(required)throw new ApiError(400,"WIFI_PARAMETERS_INVALID");return null;}if(!value.isJsonPrimitive()||!value.getAsJsonPrimitive().isString()||(required&&value.getAsString().isEmpty()))throw new ApiError(400,"WIFI_PARAMETERS_INVALID");return value.getAsString();}
    /** Called by the HTTP transport only after its accepted response has been flushed. */
    public void acknowledged(String id,Runnable authorize){synchronized(store){JsonObject task=store.document("wifi_connection",id);if(task==null||!task.get("status").getAsString().equals("accepted"))return;
        try{
            if(authorize!=null)authorize.run();
            else {JsonObject account=new FamilyService(store).account(task.get("account_id").getAsString());if(!new FamilyService(store).role(account).equals("admin"))throw new ApiError(403,"ADMIN_REQUIRED");}
        }
        catch(ApiError e){fail("wifi_connection",task,authorize==null?"ADMIN_AUTHORIZATION_REVOKED":e.code);return;}
        task.addProperty("status","connecting");store.putDocument("wifi_connection",id,null,task);
        try{backend.connect(task.getAsJsonObject("request").deepCopy(),result->{synchronized(store){JsonObject current=store.document("wifi_connection",id);if(current==null||!active(current))return;for(String key:List.of("address","service_port"))if(result.has(key))current.add(key,result.get(key));finish("wifi_connection",current,"succeeded",null);}},error->{synchronized(store){JsonObject current=store.document("wifi_connection",id);if(current!=null&&active(current)){fail("wifi_connection",current,error);backend.restore();}}});}
        catch(Exception e){fail("wifi_connection",task,"WIFI_CONNECTION_FAILED");backend.restore();}
        timer.schedule(()->timeout("wifi_connection",id,"WIFI_CONNECTION_TIMEOUT"),65,TimeUnit.SECONDS);
    }}
    private void timeout(String kind,String id,String error){synchronized(store){JsonObject current=store.document(kind,id);if(current!=null&&active(current)){fail(kind,current,error);if(kind.equals("wifi_connection"))backend.restore();}}}
    public JsonObject result(String kind,String id,String owner){synchronized(store){JsonObject task=store.document(kind,id);if(task==null||(owner!=null&&(!task.has("account_id")||!owner.equals(task.get("account_id").getAsString()))))throw new ApiError(404,"NETWORK_TASK_NOT_FOUND");long age=store.now()-task.get("created_ms").getAsLong();if(age>(kind.equals("wifi_scan")?60000:86400000))throw new ApiError(410,"NETWORK_TASK_EXPIRED");return visible(task);}}
    private JsonObject task(String key){JsonObject task=new JsonObject();task.addProperty(key,FamilyService.id());task.addProperty("status","accepted");task.addProperty("created_at",EdgeStore.instant(store.now()));task.addProperty("created_ms",store.now());return task;}
    private void fail(String kind,JsonObject task,String error){finish(kind,task,"failed",error);}
    private void finish(String kind,JsonObject task,String status,String error){task.addProperty("status",status);task.addProperty("finished_at",EdgeStore.instant(store.now()));if(error!=null)task.addProperty("error_code",error);task.remove("request");store.putDocument(kind,task.get(kind.equals("wifi_scan")?"scan_id":"connection_id").getAsString(),null,task);}
    private JsonObject visible(JsonObject task){JsonObject out=task.deepCopy();for(String key:List.of("created_ms","account_id","request_hash","request"))out.remove(key);return out;}
    public void close(){timer.shutdownNow();}
}
