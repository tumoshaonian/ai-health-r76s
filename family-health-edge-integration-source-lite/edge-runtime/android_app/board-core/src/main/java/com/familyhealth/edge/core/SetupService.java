package com.familyhealth.edge.core;

import com.google.gson.*;
import java.security.MessageDigest;
import java.security.GeneralSecurityException;
import java.security.cert.Certificate;
import java.nio.charset.StandardCharsets;
import java.util.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.SSLSession;

/** Headless ownership; factory code is never exposed by HTTP or discovery. */
public final class SetupService {
    private final EdgeStore store;
    private final SessionService sessions;
    private final Map<String,Long> provisioning=new HashMap<>();
    static final String PROVISIONING_PREFIX="provisioning_";
    public SetupService(EdgeStore store,SessionService sessions){this.store=store;this.sessions=sessions;}
    public boolean claimed(){synchronized(store){return store.document("setup","claimed")!=null||!store.documents("account",null).isEmpty();}}
    public JsonObject status(WifiSetup wifi){
        JsonObject value=wifi==null?new JsonObject():wifi.status();
        value.addProperty("terminal_id",store.terminalId());value.addProperty("claimed",claimed());value.addProperty("api_version","2.1.0");
        if(!value.has("setup_state"))value.addProperty("setup_state","unavailable");
        if(!value.has("capabilities"))value.add("capabilities",JsonParser.parseString("{\"wifi_scan\":false,\"wifi_configure\":false,\"ap_sta_concurrent\":null}"));return value;
    }
    String pairingProof(String nonce,SSLSession tls) throws GeneralSecurityException {
        if(!nonce.matches("[A-Za-z0-9_-]{43}"))throw new ApiError(400,"QUERY_INVALID");
        Certificate[] chain=tls==null?null:tls.getLocalCertificates();
        if(chain==null||chain.length==0)throw new ApiError(400,"HTTPS_REQUIRED");
        JsonObject factory=store.document("setup","factory");
        String code=factory==null||!factory.has("code")?"":factory.get("code").getAsString();
        // Only the random 256-bit factory code can serve as a key for a public challenge.
        if(!code.matches("[A-Za-z0-9_-]{43}"))throw new ApiError(503,"DEVICE_NOT_PROVISIONED");
        String fingerprint=EdgeStore.hex(MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded()));
        String message="family-health-lan-pair-v1\n"+nonce+"\n"+store.terminalId()+"\n"+fingerprint;
        Mac mac=Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(code.getBytes(StandardCharsets.US_ASCII),"HmacSHA256"));
        return EdgeStore.hex(mac.doFinal(message.getBytes(StandardCharsets.US_ASCII)));
    }
    /** Trusted factory/USB entry. Call once on first installation, export only through local tooling. */
    public JsonObject factoryMaterial(){synchronized(store){return store.atomic(()->{
        JsonObject value=store.document("setup","factory");
        if(value==null){value=new JsonObject();String code=EdgeStore.randomToken();value.addProperty("code",code);value.addProperty("code_hash",EdgeStore.sha256(code));
            value.addProperty("ap_ssid","FamilyHealth-"+store.terminalId().substring(0,8));value.addProperty("ap_password",EdgeStore.randomToken().substring(0,20));}
        if(!value.has("setup_key")){
            value.addProperty("setup_key",EdgeStore.randomToken());
            store.putDocument("setup","factory",null,value);
        }
        JsonObject out=value.deepCopy();out.remove("code_hash");out.addProperty("terminal_id",store.terminalId());return out;
    });}}
    public JsonObject startProvisioning(JsonObject body,WifiSetup wifi){
        FamilyService.keys(body,Set.of("setup_key"));
        String key=FamilyService.text(body,"setup_key",128,true);
        synchronized(store){
            if(claimed())throw new ApiError(409,"DEVICE_ALREADY_CLAIMED");
            requireHotspot(wifi);
            JsonObject factory=store.document("setup","factory");
            if(factory==null||!factory.has("setup_key"))throw new ApiError(503,"DEVICE_NOT_PROVISIONED");
            if(!MessageDigest.isEqual(key.getBytes(StandardCharsets.UTF_8),factory.get("setup_key").getAsString().getBytes(StandardCharsets.UTF_8)))
                throw new ApiError(401,"PROVISIONING_KEY_INVALID");
            long now=store.now();
            provisioning.values().removeIf(until->until<=now);
            if(provisioning.size()>=16)throw new ApiError(429,"PROVISIONING_BUSY");
            String token=PROVISIONING_PREFIX+EdgeStore.randomToken();
            long until=now+600000;
            provisioning.put(EdgeStore.sha256(token),until);
            JsonObject result=new JsonObject();
            result.addProperty("token",token);result.addProperty("expires_at",EdgeStore.instant(until));return result;
        }
    }
    public String provisioningOwner(String token,WifiSetup wifi,boolean write){
        synchronized(store){
            String digest=EdgeStore.sha256(token);
            Long until=provisioning.get(digest);
            if(claimed()||until==null||until<=store.now())throw new ApiError(401,"PROVISIONING_SESSION_INVALID");
            if(write)requireHotspot(wifi);
            return PROVISIONING_PREFIX+digest;
        }
    }
    private static void requireHotspot(WifiSetup wifi){
        if(wifi==null||!wifi.status().has("setup_state")||!"ap_ready".equals(wifi.status().get("setup_state").getAsString()))
            throw new ApiError(409,"PROVISIONING_HOTSPOT_REQUIRED");
    }
    public void openRecoveryWindow(){synchronized(store){JsonObject window=new JsonObject();window.addProperty("until",store.now()+300000);store.putDocument("setup","recovery_window",null,window);}}
    public JsonObject claim(JsonObject body,String key,boolean recovery){
        FamilyService.keys(body,recovery?Set.of("code"):Set.of("code","client_name"));
        String code=FamilyService.text(body,"code",128,true);
        if(body.has("client_name"))FamilyService.text(body,"client_name",64,true);
        synchronized(store){
            store.pruneExpiredCredentials();
            // Persist failed-attempt limits outside the ownership transaction (rollback must not erase them).
            JsonObject factory=store.document("setup","factory");if(factory==null)throw new ApiError(503,"DEVICE_NOT_PROVISIONED");
            JsonObject attempts=store.document("setup","claim_attempts");
            if(attempts!=null&&attempts.get("until").getAsLong()>store.now()&&attempts.get("count").getAsInt()>=5)throw new ApiError(429,"PAIRING_RATE_LIMITED");
            if(!MessageDigest.isEqual(factory.get("code_hash").getAsString().getBytes(StandardCharsets.US_ASCII),EdgeStore.sha256(code).getBytes(StandardCharsets.US_ASCII))){
                if(attempts==null||attempts.get("until").getAsLong()<=store.now()){attempts=new JsonObject();attempts.addProperty("count",0);attempts.addProperty("until",store.now()+60000);}
                attempts.addProperty("count",attempts.get("count").getAsInt()+1);store.putDocument("setup","claim_attempts",null,attempts);throw new ApiError(401,"PAIRING_INVALID");
            }
            return store.atomic(()->{
                String replayId=(recovery?"recovery:":"claim:")+EdgeStore.sha256(key);JsonObject replay=store.document("credential_replay",replayId);
                if(replay!=null&&store.now()<replay.get("until").getAsLong()){
                    JsonObject response=replay.getAsJsonObject("response").deepCopy();response.add("identity",new FamilyService(store).me(store.session(response.get("token").getAsString())));return response;
                }
                boolean alreadyClaimed=claimed();
                if(recovery){
                    JsonObject window=store.document("setup","recovery_window");
                    if(!alreadyClaimed||window==null||window.get("until").getAsLong()<=store.now())throw new ApiError(409,"RECOVERY_WINDOW_REQUIRED");
                    store.revokeAllSessions();store.removeDocument("setup","recovery_window");
                    for(JsonObject request:activeRequests())store.removeDocument("pairing_request",request.get("request_id").getAsString());
                }else if(alreadyClaimed){
                    store.removeDocument("pairing_request",EdgeStore.sha256(key));
                }
                String token=alreadyClaimed&&!recovery?store.createInvitedSession("admin"):store.createSession("admin",List.of());
                if(recovery){JsonObject account=store.session(token);new FamilyService(store).setAccountRole(account.get("account_id").getAsString(),"admin");}
                JsonObject response=sessions.issueInTransaction(token);response.addProperty("claimed",true);
                JsonObject claimed=new JsonObject();claimed.addProperty("claimed",true);store.putDocument("setup","claimed",null,claimed);
                JsonObject saved=new JsonObject();saved.addProperty("until",store.now()+120000);saved.add("response",response);store.putDocument("credential_replay",replayId,null,saved);return response;
            });
        }
    }

    public List<JsonObject> requests(){
        synchronized(store){
            return activeRequests().stream().filter(r->r.get("status").getAsString().equals("pending_approval")).toList();
        }
    }

    public JsonObject approve(String id,JsonObject body){
        FamilyService.keys(body,Set.of());
        synchronized(store){
            activeRequests();
            JsonObject request=store.document("pairing_request",id);
            if(request==null)throw new ApiError(404,"PAIRING_REQUEST_NOT_FOUND");
            request.addProperty("status","approved");
            store.putDocument("pairing_request",id,null,request);
            return request;
        }
    }

    private List<JsonObject> activeRequests(){
        List<JsonObject> active=new ArrayList<>();
        for(JsonObject request:store.documents("pairing_request",null)){
            if(java.time.Instant.parse(request.get("expires_at").getAsString()).toEpochMilli()>store.now())active.add(request);
            else store.removeDocument("pairing_request",request.get("request_id").getAsString());
        }
        return active;
    }
}
