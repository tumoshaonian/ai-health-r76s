package com.familyhealth.edge.core;

import com.google.gson.*;
import java.util.*;

/** Rotating client credentials. SQLite transaction includes response-loss replay state. */
public final class SessionService {
    private final EdgeStore store;
    static final long ACCESS_MS=30L*86400000, REFRESH_MS=180L*86400000, REPLAY_MS=120000;
    public SessionService(EdgeStore store){this.store=store;}
    static String key(Map<String,String> headers){
        String key=headers.entrySet().stream().filter(e->e.getKey().equalsIgnoreCase("Idempotency-Key")).map(Map.Entry::getValue).findFirst().orElse("");
        if(!key.matches("[A-Za-z0-9_-]{22,128}"))throw new ApiError(400,"IDEMPOTENCY_KEY_REQUIRED");return key;
    }
    public JsonObject issue(String token){
        synchronized(store){store.pruneExpiredCredentials();return store.atomic(()->issueInTransaction(token));}
    }
    JsonObject issueInTransaction(String token){
            JsonObject principal=store.session(token);String chain=FamilyService.id();
            JsonObject session=new JsonObject();session.addProperty("active",true);store.putDocument("session_chain",chain,null,session);
            store.attachSessionChain(token,chain);return credentials(token,principal.get("account_id").getAsString(),chain);
    }
    private JsonObject credentials(String token,String account,String chain){
        String refresh=EdgeStore.randomToken();long expiry=store.now()+REFRESH_MS;
        JsonObject saved=new JsonObject();saved.addProperty("account_id",account);saved.addProperty("chain",chain);saved.addProperty("expires",expiry);
        store.putDocument("refresh_token",EdgeStore.sha256(refresh),null,saved);
        JsonObject value=new JsonObject();value.addProperty("token",token);value.addProperty("expires_at",EdgeStore.instant(store.sessionExpiry(token)));
        value.addProperty("refresh_token",refresh);value.addProperty("refresh_expires_at",EdgeStore.instant(expiry));value.addProperty("terminal_id",store.terminalId());
        value.add("identity",new FamilyService(store).me(store.session(token)));return value;
    }
    public JsonObject refresh(JsonObject body,String key){
        FamilyService.keys(body,Set.of("refresh_token"));String token=FamilyService.text(body,"refresh_token",256,true);
        synchronized(store){store.pruneExpiredCredentials();return store.atomic(()->{
            String hash=EdgeStore.sha256(token);JsonObject saved=store.document("refresh_token",hash);
            if(saved==null||saved.get("expires").getAsLong()<=store.now()||!store.chainActive(saved.get("chain").getAsString()))throw new ApiError(401,"REFRESH_INVALID");
            String account=saved.get("account_id").getAsString();new FamilyService(store).account(account);
            if(saved.has("used_key")){
                if(saved.get("used_key").getAsString().equals(EdgeStore.sha256(key))&&store.now()<saved.get("replay_until").getAsLong()){
                    JsonObject response=saved.getAsJsonObject("response").deepCopy();response.add("identity",new FamilyService(store).me(store.session(response.get("token").getAsString())));return response;
                }
                throw new ApiError(401,"REFRESH_INVALID");
            }
            String chain=saved.get("chain").getAsString();String access=store.issueForAccount(account,chain);
            JsonObject response=credentials(access,account,chain);saved.addProperty("used_key",EdgeStore.sha256(key));saved.addProperty("replay_until",store.now()+REPLAY_MS);saved.add("response",response);
            // Used refresh values are kept only for the retry window, not the entire rolling lifetime.
            saved.addProperty("expires",store.now()+REPLAY_MS);store.putDocument("refresh_token",hash,null,saved);return response;
        });}
    }
}
