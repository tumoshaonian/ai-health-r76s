package com.familyhealth.edge.core;
import com.google.gson.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import javax.net.ssl.SSLSession;
public final class EdgeApi {
    public static final class Reply {
        public final int status;
        public final JsonObject body;
        public Runnable afterSent=()->{};
        public Reply(int status,JsonObject body) { this.status=status; this.body=body; }
    }
    public interface Control {
        JsonObject status();
        JsonObject submit(String type,String device);
        JsonObject command(String id);
        default void stop(String device){submit("disconnect",device);}
    }
    public interface Analysis { JsonObject evaluate(JsonObject input); }
    public interface TestInput { JsonObject receive(JsonObject input); }
    public interface TerminalStatus { JsonObject snapshot(); }
    private volatile TerminalStatus terminalStatus;
    public void setTerminalStatus(TerminalStatus source){terminalStatus=source;}
    private volatile TestInput testInput;
    public void setTestInput(TestInput implementation) { testInput=implementation; }
    private volatile Analysis analysis;
    public void setAnalysis(Analysis implementation) { analysis=implementation; }
    public JsonObject localReport(String member){return reports.create(member,new JsonObject(),"local-terminal",analysis);}
    private final EdgeStore store;
    private final Capture capture;
    private final FamilyService family;
    private final ReportService reports;
    private final RefreshService refreshes;
    private final SessionService sessions;
    private final SetupService setup;
    private volatile WifiSetup wifi;
    public SetupService setup(){return setup;}
    public void setWifi(WifiSetup wifi){this.wifi=wifi;}
    private volatile Control control;
    private String pairingHash;
    private long pairingExpires;
    private int pairingAttempts;
    private String pairingRole="member",pairingMember,pairingIssuer;
    public EdgeApi(EdgeStore store,Capture capture) { this.store=store; this.capture=capture;this.family=new FamilyService(store);this.reports=new ReportService(store);this.refreshes=new RefreshService(store,capture);this.sessions=new SessionService(store);this.setup=new SetupService(store,sessions); }
    public void setControl(Control control) { this.control=control==null?null:new DeviceControl(store,control); }
    public Control control(){return control;}
    /** Only the trusted on-board UI calls this; no unauthenticated HTTP generation route. */
    public synchronized JsonObject newPairing() {
        return newPairing("member",null);
    }
    /** Trusted physical management screen; remote invitations never call this. */
    public synchronized JsonObject newPairing(String role,String member) {
        synchronized(store){
            role=FamilyService.roleValue(role);
            if(role.equals("admin")) {
                if(member!=null)family.setMemberRole(member,"admin");
                else {JsonObject owner=family.accountFor("admin",null);family.setAccountRole(owner.get("account_id").getAsString(),"admin");}
            }
            return openPairing(role,member,null);
        }
    }
    private synchronized JsonObject openPairing(String role,String member,String issuer) {
        role=FamilyService.roleValue(role);if(member!=null)store.member(member);
        if(member!=null)role=store.member(member).get("role").getAsString();
        String code=String.format(Locale.ROOT,"%08d",new SecureRandom().nextInt(100000000));
        pairingHash=EdgeStore.sha256(code); pairingExpires=store.now()+120000; pairingAttempts=0;
        pairingRole=role;pairingMember=member;pairingIssuer=issuer;
        JsonObject value=new JsonObject(); value.addProperty("code",code); value.addProperty("expires_at",EdgeStore.instant(pairingExpires)); value.addProperty("terminal_id",store.terminalId());value.addProperty("role",role);value.addProperty("member_id",member); return value;
    }
    private synchronized String claim(String code) {
        if(pairingHash==null||store.now()>=pairingExpires||++pairingAttempts>5||!MessageDigest.isEqual(pairingHash.getBytes(StandardCharsets.US_ASCII),EdgeStore.sha256(code).getBytes(StandardCharsets.US_ASCII))) throw new ApiError(401,"PAIRING_INVALID");
        pairingHash=null;
        synchronized(store){
            if(pairingIssuer!=null) {
                try{if(!family.role(family.account(pairingIssuer)).equals("admin"))throw new ApiError(401,"PAIRING_INVALID");}
                catch(ApiError invalid){throw new ApiError(401,"PAIRING_INVALID");}
            }
            // A targeted invitation links the identity; it cannot restore a revoked role.
            if(pairingMember!=null)return store.createSession("member",List.of(pairingMember));
            return pairingIssuer==null?store.createSession(pairingRole,List.of()):store.createInvitedSession(pairingRole);
        }
    }
    public Reply dispatch(String method,String target,Map<String,String> headers,String rawBody) {
        return dispatch(method,target,headers,rawBody,null);
    }
    Reply dispatch(String method,String target,Map<String,String> headers,String rawBody,SSLSession tls) {
        try {
            if(target.length()>4096||!target.startsWith("/")) throw new ApiError(400,"TARGET_INVALID");
            URI uri=URI.create(target); String path=uri.getPath();
            if(uri.isAbsolute()||uri.getRawAuthority()!=null||uri.getRawFragment()!=null||!path.startsWith("/v1/")) throw new ApiError(404,"ROUTE_NOT_FOUND");
            Map<String,String> query=new HashMap<>();
            if(uri.getRawQuery()!=null) for(String pair:uri.getRawQuery().split("&")) {
                String[] kv=pair.split("=",2); String key=URLDecoder.decode(kv[0],StandardCharsets.UTF_8.name());
                if(query.containsKey(key)) throw new ApiError(400,"QUERY_INVALID"); query.put(key,kv.length==2?URLDecoder.decode(kv[1],StandardCharsets.UTF_8.name()):"");
            }
            if(method.equals("GET")&&path.equals("/v1/health")) { JsonObject value=new JsonObject(); value.addProperty("status","ok_engineering"); value.addProperty("product_complete",false); return reply(200,value); }
            JsonObject body=new JsonObject();
            if(!rawBody.isEmpty()) { JsonElement parsed=JsonParser.parseString(rawBody); if(!parsed.isJsonObject()) throw new ApiError(400,"BODY_INVALID"); body=parsed.getAsJsonObject(); }
            if(method.equals("GET")&&path.equals("/v1/setup/status")){
                JsonObject status=setup.status(wifi);
                String nonce=query.get("pairing_nonce");
                if(nonce!=null)status.addProperty("pairing_proof",setup.pairingProof(nonce,tls));
                return reply(200,status);
            }
            if(method.equals("POST")&&path.equals("/v1/setup/provisioning-sessions"))return reply(201,setup.startProvisioning(body,wifi));
            if(method.equals("POST")&&Set.of("/v1/setup/claim","/v1/setup/recovery/claim").contains(path)){
                JsonObject result=setup.claim(body,SessionService.key(headers),path.contains("/recovery/"));
                return reply(201,result);
            }
            if(method.equals("POST")&&path.equals("/v1/sessions/refresh"))return reply(200,sessions.refresh(body,SessionService.key(headers)));
            if(method.equals("POST")&&path.equals("/v1/pairings/claim")) { FamilyService.keys(body,Set.of("code"));return reply(201,sessions.issue(claim(string(body,"code")))); }
            String authorization=headers.getOrDefault("authorization",headers.getOrDefault("Authorization",""));
            String token=authorization.startsWith("Bearer ")?authorization.substring(7):null;
            if(path.startsWith("/v1/setup/wifi/")&&token!=null&&token.startsWith(SetupService.PROVISIONING_PREFIX)){
                WifiSetup network=wifi;
                boolean write=method.equals("POST");
                synchronized(store){
                    String owner=setup.provisioningOwner(token,network,write);
                    return wifiRequest(method,path,body,network,owner,()->setup.provisioningOwner(token,network,true));
                }
            }
            JsonObject principal=store.session(token);
            if(path.equals("/v1/setup/pairing-requests")&&method.equals("GET")){
                admin(principal);return reply(200,list(setup.requests()));
            }
            if(path.startsWith("/v1/setup/pairing-requests/")&&method.equals("POST")){
                admin(principal);return reply(200,setup.approve(path.substring("/v1/setup/pairing-requests/".length()),body));
            }
            if(path.startsWith("/v1/setup/wifi/")){
                admin(principal);
                return wifiRequest(method,path,body,wifi,principal.get("account_id").getAsString(),null);
            }
            if(method.equals("GET")&&path.equals("/v1/family"))return reply(200,family.family());
            if(method.equals("GET")&&path.equals("/v1/me"))return reply(200,family.me(principal));
            if(path.equals("/v1/accounts")&&method.equals("GET")){admin(principal);return reply(200,list(family.accounts()));}
            String[] parts=path.split("/");
            if(parts.length==4&&parts[2].equals("reports")&&method.equals("GET"))return reply(200,reports.report(parts[3]));
            if(parts.length==4&&parts[2].equals("refreshes")&&method.equals("GET"))return reply(200,refreshes.result(parts[3],control));
            if(path.equals("/v1/alerts")&&method.equals("GET"))return reply(200,reports.alerts(query));
            if(path.equals("/v1/devices/status")&&method.equals("GET")){
                JsonObject status=new JsonObject();status.add("collector",control==null?JsonParser.parseString("{\"state\":\"not_ready\"}"):control.status());status.add("terminal",terminalStatus==null?new JsonObject():terminalStatus.snapshot());status.add("devices",new Gson().toJsonTree(store.devices()));status.addProperty("family_id",store.terminalId());return reply(200,status);
            }
            if(parts.length==5&&parts[2].equals("alerts")&&parts[4].equals("action")&&method.equals("POST"))return reply(200,reports.action(parts[3],body,principal.get("account_id").getAsString()));
            if(parts.length==5&&parts[2].equals("accounts")&&parts[4].equals("role")&&method.equals("PATCH")){admin(principal);FamilyService.keys(body,Set.of("role"));return reply(200,family.setAccountRole(parts[3],string(body,"role")));}
            if(method.equals("DELETE")&&path.equals("/v1/sessions/current")) { store.revoke(token); return reply(200,new JsonObject()); }
            if(method.equals("GET")&&path.equals("/v1/version")) {
                JsonObject value=new JsonObject(); value.addProperty("contract_version","2.1.0"); value.addProperty("database_schema_version",2); value.addProperty("terminal_id",store.terminalId()); value.addProperty("product_complete",false); value.addProperty("lab_mode",testInput!=null); value.add("measurement_metrics",new Gson().toJsonTree(new TreeSet<>(WatchSample.UNITS.keySet()))); return reply(200,value);
            }
            if(path.equals("/v1/members")) {
                if(method.equals("GET")) return reply(200,list(store.members()));
                if(method.equals("POST")) { admin(principal); return reply(201,family.create(body)); }
            }
            if(parts.length>=4&&parts[1].equals("v1")&&parts[2].equals("members")) {
                String member=parts[3]; if(!permits(principal,member)) throw new ApiError(403,"MEMBER_FORBIDDEN");
                if(parts.length==5&&parts[4].equals("refresh")&&method.equals("POST"))return reply(202,refreshes.start(member,body,control));
                if(parts.length==5&&parts[4].equals("reports")){
                    if(method.equals("POST"))return reply(201,reports.create(member,body,principal.get("account_id").getAsString(),analysis));
                    if(method.equals("GET"))return reply(200,reports.reports(member,query));
                }
                if(parts.length>=5&&parts[4].equals("thresholds")){
                    if(parts.length==5&&method.equals("GET"))return reply(200,reports.thresholds(member));
                    admin(principal);
                    if(parts.length==5&&method.equals("PATCH"))return reply(200,reports.configure(member,body,principal.get("account_id").getAsString(),false));
                    if(parts.length==6&&parts[5].equals("reset")&&method.equals("POST"))return reply(200,reports.configure(member,body,principal.get("account_id").getAsString(),true));
                }
                if(parts.length==4) {
                    if(method.equals("GET")) return reply(200,store.member(member));
                    if(method.equals("PATCH")) { admin(principal); return reply(200,family.patch(member,body)); }
                    if(method.equals("DELETE")) { admin(principal);synchronized(store){family.validateArchive(member);List<String> devices=store.devicesForMember(member);for(String device:devices)if(control!=null)control.stop(device);family.archive(member);for(String device:devices)capture.discardDevice(device);}return reply(200,new JsonObject()); }
                }
                if(parts.length==5&&parts[4].equals("role")&&method.equals("PATCH")){admin(principal);FamilyService.keys(body,Set.of("role"));return reply(200,family.setMemberRole(member,string(body,"role")));}
                if(parts.length>=5&&parts[4].equals("medical-history")){
                    if(parts.length==5&&method.equals("GET"))return reply(200,list(family.history(member)));
                    admin(principal);
                    if(parts.length==5&&method.equals("POST"))return reply(201,family.saveHistory(member,null,body));
                    if(parts.length==6&&method.equals("PATCH"))return reply(200,family.saveHistory(member,parts[5],body));
                    if(parts.length==6&&method.equals("DELETE")){family.deleteHistory(member,parts[5]);return reply(200,new JsonObject());}
                }
                if(method.equals("GET")&&parts.length==5) {
                    if(parts[4].equals("measurements")) {
                        int limit=ApiPage.limit(query.getOrDefault("limit","100"));Long from=ApiPage.optionalTime(query.get("from")),to=ApiPage.optionalTime(query.get("to"));ApiPage.range(from,to);
                        List<JsonObject> records=store.measurements(member,limit+1,query.get("cursor"),query.get("metric"),from,to);boolean more=records.size()>limit;if(more)records=new ArrayList<>(records.subList(0,limit));
                        JsonObject data=list(records); data.add("next_cursor",more?new JsonPrimitive(EdgeStore.cursor(records.get(records.size()-1))):JsonNull.INSTANCE);data.addProperty("member_id",member);data.addProperty("family_id",store.terminalId());data.addProperty("data_source","local_confirmed_history");return reply(200,data);
                    }
                }
            }
            if(method.equals("GET")&&path.equals("/v1/events")) {
                long after=Long.parseLong(query.getOrDefault("after","0")); List<JsonObject> raw=store.events(after,100),allowed=new ArrayList<>();
                allowed.addAll(raw);
                JsonObject data=list(allowed); data.addProperty("next_sequence",raw.isEmpty()?after:raw.get(raw.size()-1).get("sequence").getAsLong()); return reply(200,data);
            }
            if(parts.length==4&&parts[2].equals("devices")&&method.equals("PATCH")){admin(principal);FamilyService.keys(body,Set.of("name"));return reply(200,store.renameDevice(parts[3],string(body,"name")));}
            if(testInput!=null&&method.equals("POST")&&path.equals("/v1/lab/samples")) {admin(principal);return reply(202,testInput.receive(body));}
            if(method.equals("POST")&&path.equals("/v1/pairings")) {admin(principal);FamilyService.keys(body,Set.of("role","member_id"));return reply(201,openPairing(body.has("role")?string(body,"role"):"member",body.has("member_id")?string(body,"member_id"):null,principal.get("account_id").getAsString()));}
            if(method.equals("GET")&&path.equals("/v1/devices")) {admin(principal);return reply(200,list(store.devices()));}
            if(parts.length==5&&parts[2].equals("devices")) {
                String device=parts[3];
                if(parts[4].equals("binding")) {
                    admin(principal);
                    if(method.equals("POST")) {
                        FamilyService.keys(body,Set.of("member_id","capture_authorized","import_history"));
                        String member=string(body,"member_id");
                        boolean authorized=optionalFlag(body,"capture_authorized"),importHistory=optionalFlag(body,"import_history");
                        if(store.bindWithCapture(device,member,authorized,importHistory,()->{
                            Control sdk=control;
                            if(sdk!=null)sdk.stop(device);
                        })){
                            capture.discardDevice(device);
                        }else if(authorized)capture.saveAuthorizedPending(device);
                        return reply(200,new JsonObject());
                    }
                    if(method.equals("DELETE")) {if(control!=null)control.stop(device);store.unbind(device); capture.discardDevice(device); return reply(200,new JsonObject()); }
                }
                if(method.equals("POST")&&parts[4].equals("capture-authorization")) {admin(principal); if(!body.has("confirmed")||!body.get("confirmed").isJsonPrimitive()||!body.get("confirmed").getAsJsonPrimitive().isBoolean()) throw new ApiError(400,"CONFIRMATION_REQUIRED"); store.authorizeCapture(device,body.get("confirmed").getAsBoolean()); return reply(200,new JsonObject()); }
            }
            if(method.equals("GET")&&path.equals("/v1/pending-measurements")) {admin(principal);return reply(200,list(capture.pending()));}
            if(method.equals("POST")&&parts.length==5&&parts[2].equals("pending-measurements")&&parts[4].equals("confirm")) {
                admin(principal);
                if(!body.has("confirmed")||!body.get("confirmed").isJsonPrimitive()||!body.get("confirmed").getAsJsonPrimitive().isBoolean()||!body.get("confirmed").getAsBoolean()) throw new ApiError(400,"CONFIRMATION_REQUIRED"); return reply(201,capture.confirm(parts[3],body.has("member_id")?string(body,"member_id"):null));
            }
            if(method.equals("POST")&&path.equals("/v1/device-commands")) {admin(principal); if(control==null) throw new ApiError(503,"SDK_NOT_READY"); return reply(202,control.submit(string(body,"type"),body.has("device_id")?string(body,"device_id"):null)); }
            if(method.equals("GET")&&parts.length==4&&parts[2].equals("device-commands")) {admin(principal); if(control==null) throw new ApiError(503,"SDK_NOT_READY"); return reply(200,control.command(parts[3])); }
            throw new ApiError(404,"ROUTE_NOT_FOUND");
        } catch(ApiError error) { return error(error.status,error.code); }
        catch(IllegalArgumentException|JsonParseException error) { return error(400,"INPUT_INVALID"); }
        catch(Exception error) { return error(503,"SERVICE_UNAVAILABLE"); }
    }
    private Reply wifiRequest(String method,String path,JsonObject body,WifiSetup network,String owner,Runnable authorize){
        if(network==null)throw new ApiError(503,"WIFI_CONFIGURATION_UNAVAILABLE");
        boolean setupOnly=authorize!=null;
        if(method.equals("POST")&&path.equals("/v1/setup/wifi/scans"))return reply(202,network.scan(body,setupOnly?owner:null));
        if(method.equals("POST")&&path.equals("/v1/setup/wifi/connections")){
            JsonObject task=network.connection(body,owner);
            Reply response=reply(202,task);
            response.afterSent=()->network.acknowledged(task.get("connection_id").getAsString(),authorize);
            return response;
        }
        String[] taskPath=path.split("/");
        if(method.equals("GET")&&taskPath.length==6&&Set.of("scans","connections").contains(taskPath[4]))
            return reply(200,network.result(taskPath[4].equals("scans")?"wifi_scan":"wifi_connection",taskPath[5],setupOnly?owner:null));
        throw new ApiError(404,"ROUTE_NOT_FOUND");
    }
    private static String string(JsonObject body,String name) { if(!body.has(name)||!body.get(name).isJsonPrimitive()||!body.get(name).getAsJsonPrimitive().isString()) throw new ApiError(400,"INPUT_INVALID"); return body.get(name).getAsString(); }
    private static boolean optionalFlag(JsonObject body,String name) {
        if(!body.has(name))return false;
        JsonElement value=body.get(name);
        if(!value.isJsonPrimitive()||!value.getAsJsonPrimitive().isBoolean())throw new ApiError(400,"INPUT_INVALID");
        return value.getAsBoolean();
    }
    private static boolean permits(JsonObject principal,String member) { return principal.has("family_id"); }
    private static void admin(JsonObject principal) { if(!principal.get("role").getAsString().equals("admin")) throw new ApiError(403,"ADMIN_REQUIRED"); }
    private static JsonObject list(List<JsonObject> items) { JsonObject value=new JsonObject(); JsonArray array=new JsonArray(); for(JsonObject item:items) array.add(item); value.add("items",array); return value; }
    private static Reply reply(int status,JsonObject data) { JsonObject body=new JsonObject(); body.addProperty("status","ok"); body.addProperty("request_id",UUID.randomUUID().toString()); body.add("data",data); return new Reply(status,body); }
    public static Reply error(int status,String code) { JsonObject body=new JsonObject(),error=new JsonObject(); body.addProperty("status","error"); body.addProperty("request_id",UUID.randomUUID().toString()); error.addProperty("code",code); body.add("error",error); return new Reply(status,body); }
}
