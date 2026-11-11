package com.familyhealth.edge.core;

import com.google.gson.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.time.Instant;
import java.util.*;
import java.util.function.LongSupplier;

/** Single-household store shared by Android SQLite and actual SQLite JVM tests. */
public final class EdgeStore {
    private final Sql sql;
    private final PayloadCipher cipher;
    private final LongSupplier clock;
    public EdgeStore(Sql sql,PayloadCipher cipher,LongSupplier clock) {
        this.sql=sql; this.cipher=cipher; this.clock=clock;
        sql.execute("PRAGMA foreign_keys=ON");
        sql.transaction(()->{
            sql.execute("CREATE TABLE IF NOT EXISTS board_meta (key TEXT PRIMARY KEY,value TEXT NOT NULL)");
            sql.execute("CREATE TABLE IF NOT EXISTS members (id TEXT PRIMARY KEY,payload TEXT NOT NULL,created_at INTEGER NOT NULL,deleted INTEGER NOT NULL DEFAULT 0)");
            sql.execute("CREATE TABLE IF NOT EXISTS devices (id TEXT PRIMARY KEY,payload TEXT NOT NULL,authorized_since INTEGER)");
            sql.execute("CREATE TABLE IF NOT EXISTS bindings (id TEXT PRIMARY KEY,device_id TEXT NOT NULL REFERENCES devices(id),member_id TEXT NOT NULL REFERENCES members(id),since INTEGER NOT NULL,until_at INTEGER)");
            sql.execute("CREATE UNIQUE INDEX IF NOT EXISTS binding_current ON bindings(device_id) WHERE until_at IS NULL");
            sql.execute("CREATE TABLE IF NOT EXISTS measurements (id TEXT PRIMARY KEY,member_id TEXT NOT NULL REFERENCES members(id),device_id TEXT NOT NULL,metric TEXT NOT NULL,source_id TEXT NOT NULL,measured_at INTEGER NOT NULL,received_at INTEGER NOT NULL,payload TEXT NOT NULL,UNIQUE(device_id,metric,source_id))");
            sql.execute("CREATE INDEX IF NOT EXISTS member_measurements ON measurements(member_id,measured_at,id)");
            sql.execute("CREATE TABLE IF NOT EXISTS sessions (hash TEXT PRIMARY KEY,payload TEXT NOT NULL,expires_at INTEGER NOT NULL)");
            sql.execute("CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT,member_id TEXT,type TEXT NOT NULL,record_id TEXT NOT NULL,created_at INTEGER NOT NULL)");
            sql.execute("CREATE TABLE IF NOT EXISTS documents (kind TEXT NOT NULL,id TEXT NOT NULL,member_id TEXT,created_at INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(kind,id))");
            sql.execute("CREATE INDEX IF NOT EXISTS document_member ON documents(kind,member_id,created_at,id)");
            sql.execute("INSERT OR IGNORE INTO board_meta(key,value) VALUES('terminal_id',?)",id());
            sql.execute("INSERT OR IGNORE INTO board_meta(key,value) VALUES('schema_version','1')");
            return null;
        });
        String version=(String)sql.query("SELECT value FROM board_meta WHERE key='schema_version'").get(0).get("value");
        if(!Set.of("1","2").contains(version)) throw new IllegalStateException("unsupported schema");
        sql.execute("UPDATE board_meta SET value='2' WHERE key='schema_version'");
        if(sql.query("SELECT value FROM board_meta WHERE key='history_projection_migrated'").isEmpty()){
            for(Map<String,Object> row:sql.query("SELECT id,payload FROM members WHERE deleted=0")){
                JsonObject profile=decode(row);if(profile.has("medical_history")&&!profile.get("medical_history").isJsonNull())writeHistorySummary((String)row.get("id"),profile.get("medical_history").getAsString());
            }
            sql.execute("INSERT INTO board_meta(key,value) VALUES('history_projection_migrated','1')");
        }
        // Migrate all old identities before any role can be changed. A dormant old
        // admin token must never recreate its privileges on its first later use.
        FamilyService family=new FamilyService(this);
        for(Map<String,Object> row:sql.query("SELECT hash,payload FROM sessions")){
            JsonObject session=decode(row);if(session.has("account_id"))continue;
            String linked=null;
            if(session.has("member_ids")&&session.getAsJsonArray("member_ids").size()>0)linked=session.getAsJsonArray("member_ids").get(0).getAsString();
            try{JsonObject account=family.accountFor(session.get("role").getAsString(),linked);session.addProperty("account_id",account.get("account_id").getAsString());sql.execute("UPDATE sessions SET payload=? WHERE hash=?",encode(session),row.get("hash"));}
            catch(ApiError removed){sql.execute("DELETE FROM sessions WHERE hash=?",row.get("hash"));}
        }
        migrateFamilyAdministrators();
    }
    private void migrateFamilyAdministrators() {
        sql.transaction(()->{
            if(!sql.query("SELECT value FROM board_meta WHERE key='family_admin_defaults_migrated'").isEmpty())return null;
            for(JsonObject profile:decodeRows(sql.query("SELECT payload FROM members WHERE deleted=0"))){
                if("admin".equals(FamilyService.text(profile,"role",16,false)))continue;
                String member=profile.get("member_id").getAsString();
                profile.addProperty("role","admin");
                writeMember(profile);
                emit(member,"member.role_changed",member);
            }
            for(JsonObject account:decodeRows(sql.query("SELECT payload FROM documents WHERE kind='account' AND member_id IS NULL"))){
                if(!account.get("active").getAsBoolean()||"admin".equals(account.get("role").getAsString()))continue;
                String id=account.get("account_id").getAsString();
                account.addProperty("role","admin");
                sql.execute("UPDATE documents SET payload=? WHERE kind='account' AND id=?",encode(account),id);
                emit(null,"account.role_changed",id);
            }
            sql.execute("INSERT INTO board_meta(key,value) VALUES('family_admin_defaults_migrated','1')");
            return null;
        });
    }
    public synchronized String terminalId() { return (String)sql.query("SELECT value FROM board_meta WHERE key='terminal_id'").get(0).get("value"); }
    public synchronized JsonObject createMember(String name) {
        validateName(name); JsonObject value=new JsonObject(); value.addProperty("member_id",id()); value.addProperty("name",name.trim());
        value.addProperty("id",value.get("member_id").getAsString());value.addProperty("family_id",terminalId());value.addProperty("role","admin");
        sql.execute("INSERT INTO members(id,payload,created_at) VALUES(?,?,?)",value.get("member_id").getAsString(),encode(value),now()); return value;
    }
    public synchronized List<JsonObject> members() { return decodeRows(sql.query("SELECT payload FROM members WHERE deleted=0 ORDER BY created_at,id")).stream().map(this::profileDefaults).collect(java.util.stream.Collectors.toList()); }
    public synchronized JsonObject member(String member) {
        List<Map<String,Object>> rows=sql.query("SELECT payload FROM members WHERE id=? AND deleted=0",member);
        if(rows.isEmpty()) throw new ApiError(404,"MEMBER_NOT_FOUND"); return profileDefaults(decode(rows.get(0)));
    }
    public synchronized JsonObject updateMember(String member,String name) {
        JsonObject value=member(member); validateName(name); value.addProperty("name",name.trim());
        sql.execute("UPDATE members SET payload=? WHERE id=?",encode(value),member); return value;
    }
    public synchronized void deleteMember(String member) {
        member(member); sql.transaction(()->{
            sql.execute("UPDATE devices SET authorized_since=NULL WHERE id IN (SELECT device_id FROM bindings WHERE member_id=? AND until_at IS NULL)",member);
            sql.execute("UPDATE bindings SET until_at=? WHERE member_id=? AND until_at IS NULL",now(),member);
            sql.execute("UPDATE members SET deleted=1 WHERE id=?",member); return null;
        });
    }
    public synchronized void device(String device,String name) {
        if(device==null||!device.matches("[A-Za-z0-9:._-]{1,128}")) throw new ApiError(400,"DEVICE_ID_INVALID");
        List<Map<String,Object>> existing=sql.query("SELECT payload FROM devices WHERE id=?",device);
        JsonObject object=existing.isEmpty()?new JsonObject():decode(existing.get(0));object.addProperty("device_id",device);object.addProperty("sdk_name",name==null?"":name);
        if(!object.has("custom_name")||!object.get("custom_name").getAsBoolean())object.addProperty("name",name==null?"":name);
        object.addProperty("type","watch");object.addProperty("simulated",device.equals("lab-watch"));
        if(!object.has("battery_level"))object.add("battery_level",JsonNull.INSTANCE);
        sql.execute("INSERT OR IGNORE INTO devices(id,payload) VALUES(?,?)",device,encode(object)); sql.execute("UPDATE devices SET payload=? WHERE id=?",encode(object),device);
    }
    public synchronized List<JsonObject> devices() {
        List<JsonObject> result=new ArrayList<>();
        for(Map<String,Object> row:sql.query("SELECT id,payload,authorized_since FROM devices ORDER BY id")) {
            JsonObject value=decode(row); String device=(String)row.get("id");
            List<Map<String,Object>> bindings=sql.query("SELECT member_id FROM bindings WHERE device_id=? AND until_at IS NULL",device);
            if(bindings.isEmpty()) value.add("member_id",JsonNull.INSTANCE); else value.addProperty("member_id",(String)bindings.get(0).get("member_id"));
            value.addProperty("capture_authorized",row.get("authorized_since")!=null); result.add(value);
        } return result;
    }
    public synchronized JsonObject renameDevice(String id,String name){requireDevice(id);validateName(name);JsonObject value=decode(sql.query("SELECT payload FROM devices WHERE id=?",id).get(0));value.addProperty("name",name.trim());value.addProperty("custom_name",true);sql.execute("UPDATE devices SET payload=? WHERE id=?",encode(value),id);emit(null,"device.updated",id);return value;}
    public synchronized boolean databaseHealthy(){try{return !sql.query("SELECT 1 AS ok").isEmpty();}catch(Exception e){return false;}}
    public synchronized void bind(String device,String member) {
        member(member); requireDevice(device);
        List<Map<String,Object>> current=sql.query("SELECT member_id FROM bindings WHERE device_id=? AND until_at IS NULL",device);
        if(!current.isEmpty()&&member.equals(current.get(0).get("member_id"))) return;
        sql.transaction(()->{
            writeBinding(device,member);
            return null;
        });
    }
    private void writeBinding(String device,String member) {
        long boundary=now();
        sql.execute("UPDATE bindings SET until_at=? WHERE device_id=? AND until_at IS NULL",boundary,device);
        sql.execute("INSERT INTO bindings(id,device_id,member_id,since) VALUES(?,?,?,?)",id(),device,member,boundary);
        sql.execute("UPDATE devices SET authorized_since=NULL WHERE id=?",device);
    }
    public synchronized void unbind(String device) {
        requireDevice(device); sql.transaction(()->{ sql.execute("UPDATE bindings SET until_at=? WHERE device_id=? AND until_at IS NULL",now(),device); sql.execute("UPDATE devices SET authorized_since=NULL WHERE id=?",device); return null; });
    }
    synchronized boolean bindWithCapture(String device,String member,boolean authorized,boolean importHistory,Runnable stopBeforeTransfer) {
        return sql.transaction(()->{
            requireDevice(device); member(member);
            List<Map<String,Object>> history=sql.query("SELECT member_id,until_at FROM bindings WHERE device_id=?",device);
            if(importHistory&&(!authorized||history.size()>1||(!history.isEmpty()&&
                    (!member.equals(history.get(0).get("member_id"))||history.get(0).get("until_at")!=null))))
                throw new ApiError(409,"HISTORY_IMPORT_REQUIRES_FIRST_BINDING");
            String currentOwner=history.stream().filter(row->row.get("until_at")==null)
                    .map(row->(String)row.get("member_id")).findFirst().orElse(null);
            boolean changedOwner=currentOwner!=null&&!member.equals(currentOwner);
            if(changedOwner)stopBeforeTransfer.run();
            if(!member.equals(currentOwner))writeBinding(device,member);
            if(importHistory){
                sql.execute("UPDATE bindings SET since=0 WHERE device_id=? AND until_at IS NULL",device);
                sql.execute("UPDATE devices SET authorized_since=0 WHERE id=?",device);
            }else if(authorized){
                sql.execute("UPDATE devices SET authorized_since=COALESCE(authorized_since,?) WHERE id=?",now(),device);
            }
            return changedOwner;
        });
    }
    public synchronized void authorizeCapture(String device,boolean allowed) {
        requireDevice(device);
        if(allowed&&sql.query("SELECT id FROM bindings WHERE device_id=? AND until_at IS NULL",device).isEmpty()) throw new ApiError(409,"DEVICE_NOT_BOUND");
        sql.execute("UPDATE devices SET authorized_since=? WHERE id=?",allowed?now():null,device);
    }
    public synchronized boolean isCaptureAuthorized(WatchSample sample) {
        List<Map<String,Object>> rows=sql.query("SELECT authorized_since FROM devices WHERE id=?",sample.deviceId);
        return !rows.isEmpty()&&rows.get(0).get("authorized_since") instanceof Number&&sample.periodStart>=((Number)rows.get(0).get("authorized_since")).longValue();
    }
    public synchronized JsonObject saveIfAuthorized(WatchSample sample) { return isCaptureAuthorized(sample)?save(sample,true):null; }
    public synchronized JsonObject existing(WatchSample sample) {
        List<Map<String,Object>> rows=sql.query("SELECT payload FROM measurements WHERE device_id=? AND metric=? AND source_id=?",sample.deviceId,sample.metric,sample.sourceId);
        if(rows.isEmpty()) return null;
        JsonObject record=decode(rows.get(0));
        verifyReplay(record,sample);
        augmentSdkPayload(record,sample);
        return record;
    }
    public synchronized JsonObject save(WatchSample sample,boolean confirmed) {
        return save(sample,confirmed,null);
    }
    public synchronized JsonObject save(WatchSample sample,boolean confirmed,String confirmedMember) {
        if(!confirmed) throw new ApiError(409,"TASK_NOT_CONFIRMED");
        if(sample==null||!sample.valid(now())) throw new ApiError(400,"MEASUREMENT_INVALID");
        List<Map<String,Object>> existing=sql.query("SELECT payload FROM measurements WHERE device_id=? AND metric=? AND source_id=?",sample.deviceId,sample.metric,sample.sourceId);
        if(!existing.isEmpty()) {
            JsonObject record=decode(existing.get(0));
            if(confirmedMember!=null&&!record.get("member_id").getAsString().equals(confirmedMember)) throw new ApiError(409,"SOURCE_OWNER_CONFLICT");
            verifyReplay(record,sample);augmentSdkPayload(record,sample); return record;
        }
        List<Map<String,Object>> bindings=sql.query("SELECT b.member_id FROM bindings b JOIN members m ON m.id=b.member_id WHERE b.device_id=? AND b.since<=? AND (b.until_at IS NULL OR b.until_at>?) AND m.deleted=0 ORDER BY b.since DESC LIMIT 1",sample.deviceId,sample.periodStart,sample.measuredAt);
        if(bindings.isEmpty()&&confirmedMember==null) throw new ApiError(409,"NO_BINDING_AT_MEASUREMENT_TIME");
        if(confirmedMember!=null) {
            member(confirmedMember); requireDevice(sample.deviceId);
            if(!bindings.isEmpty()&&!confirmedMember.equals(bindings.get(0).get("member_id"))) throw new ApiError(409,"SOURCE_OWNER_CONFLICT");
        }
        String member=bindings.isEmpty()?confirmedMember:(String)bindings.get(0).get("member_id"); JsonObject value=new JsonObject();
        value.addProperty("record_id",id()); value.addProperty("member_id",member); value.addProperty("device_id",sample.deviceId);
        value.addProperty("metric",sample.metric); if(sample.recordOnly)value.add("value",JsonNull.INSTANCE);else value.addProperty("value",sample.value); value.addProperty("unit",sample.unit);
        if(sample.sdkPayload!=null){value.add("sdk_payload",sample.sdkPayload.deepCopy());value.addProperty("source_kind",sample.sourceKind);}
        if(!sample.sdkPayloads.entrySet().isEmpty())value.add("sdk_payloads",sample.sdkPayloads.deepCopy());
        value.addProperty("record_kind",sample.recordOnly?"sdk_record":"measurement");
        value.addProperty("measured_at",instant(sample.measuredAt)); value.addProperty("received_at",instant(now()));
        if(sample.periodStart!=sample.measuredAt)value.addProperty("period_start",instant(sample.periodStart));
        value.addProperty("source",sample.source); value.addProperty("simulated",sample.simulated); value.addProperty("source_record_id",sample.sourceId); value.addProperty("time_source",sample.timeSource);
        value.addProperty("quality",sample.recordOnly?(sample.timeSource.equals("received_at")?"timestamp_unverified":"unmapped_sdk_record"):"valid"); value.addProperty("confirmed",true); value.addProperty("version",1);
        value.addProperty("ownership_source",bindings.isEmpty()?"user_confirmed_assignment":"binding_at_measurement_time");
        return sql.transaction(()->{
            sql.execute("INSERT INTO measurements(id,member_id,device_id,metric,source_id,measured_at,received_at,payload) VALUES(?,?,?,?,?,?,?,?)",value.get("record_id").getAsString(),member,sample.deviceId,sample.metric,sample.sourceId,sample.measuredAt,now(),encode(value));
            sql.execute("INSERT INTO events(member_id,type,record_id,created_at) VALUES(?,'measurement.created',?,?)",member,value.get("record_id").getAsString(),now()); return value;
        });
    }
    public synchronized List<JsonObject> measurements(String member,int limit,String cursor) { return measurements(member,limit,cursor,null); }
    public synchronized List<JsonObject> measurements(String member,int limit,String cursor,String metric) {
        return measurements(member,limit,cursor,metric,null,null);
    }
    public synchronized List<JsonObject> measurements(String member,int limit,String cursor,String metric,Long from,Long to) {
        if(metric!=null&&!WatchSample.UNITS.containsKey(metric))throw new ApiError(400,"METRIC_UNSUPPORTED");
        member(member); if(limit<1||limit>201) throw new ApiError(400,"PAGE_LIMIT_INVALID");
        long time=Long.MAX_VALUE; String record="~";
        if(cursor!=null&&!cursor.isEmpty()) {
            try { String[] parts=new String(Base64.getUrlDecoder().decode(cursor),StandardCharsets.UTF_8).split(":",2); time=Long.parseLong(parts[0]); record=parts[1]; if(!record.matches("[a-f0-9]{32}")) throw new Exception(); }
            catch(Exception e) { throw new ApiError(400,"CURSOR_INVALID"); }
        }
        return decodeRows(sql.query("SELECT payload FROM measurements WHERE member_id=? AND (? IS NULL OR metric=?) AND (? IS NULL OR measured_at>=?) AND (? IS NULL OR measured_at<=?) AND (measured_at<? OR (measured_at=? AND id<?)) ORDER BY measured_at DESC,id DESC LIMIT ?",member,metric,metric,from,from,to,to,time,time,record,limit));
    }
    /** Snapshot under the store lock; Dart evaluation runs after releasing it. */
    public synchronized JsonObject analysisInput(String member) {
        member(member); JsonObject input=new JsonObject();input.addProperty("member_id",member);input.addProperty("now",instant(now()));
        List<JsonObject> records=new ArrayList<>();
        // One bounded history per metric: no recent step records can evict all heart/pressure data.
        for(String metric:new TreeSet<>(WatchSample.UNITS.keySet())) records.addAll(decodeRows(sql.query("SELECT payload FROM measurements WHERE member_id=? AND metric=? ORDER BY measured_at DESC,id DESC LIMIT 366",member,metric)));
        input.add("records",new Gson().toJsonTree(records));return input;
    }
    public synchronized List<JsonObject> recordsInRange(String member,long from,long to) {
        member(member);List<JsonObject> records=decodeRows(sql.query("SELECT payload FROM measurements WHERE member_id=? AND measured_at>=? AND measured_at<=? ORDER BY measured_at,id LIMIT 10001",member,from,to));
        if(records.size()>10000)throw new ApiError(413,"ANALYSIS_RANGE_TOO_LARGE");return records;
    }
    public synchronized int measurementCount(String member){return ((Number)sql.query("SELECT COUNT(*) AS n FROM measurements WHERE member_id=?",member).get(0).get("n")).intValue();}
    public synchronized int measurementCount(String member,String device){return ((Number)sql.query("SELECT COUNT(*) AS n FROM measurements WHERE member_id=? AND device_id=?",member,device).get(0).get("n")).intValue();}
    synchronized boolean sourceConfirmed(String device,String metric,String source){return !sql.query("SELECT id FROM measurements WHERE device_id=? AND metric=? AND source_id=?",device,metric,source).isEmpty();}
    private static void verifyReplay(JsonObject record,WatchSample sample) {
        if(sample.recordOnly){if(!record.get("value").isJsonNull())throw new ApiError(409,"SOURCE_RECORD_CONFLICT");}
        else if(record.get("value").isJsonNull()||Double.compare(record.get("value").getAsDouble(),sample.value)!=0)throw new ApiError(409,"SOURCE_RECORD_CONFLICT");
        if(!(sample.recordOnly&&sample.timeSource.equals("received_at"))&&!record.get("measured_at").getAsString().equals(instant(sample.measuredAt)))throw new ApiError(409,"SOURCE_RECORD_CONFLICT");
    }
    private void augmentSdkPayload(JsonObject record,WatchSample sample){
        if(sample.sdkPayload==null)return;
        JsonObject sources=record.has("sdk_payloads")?record.getAsJsonObject("sdk_payloads").deepCopy():new JsonObject();
        if(sources.entrySet().isEmpty()&&record.has("sdk_payload")&&record.has("source_kind"))sources.add(record.get("source_kind").getAsString(),record.get("sdk_payload").deepCopy());
        JsonObject before=sources.deepCopy();
        for(Map.Entry<String,JsonElement> entry:sample.sdkPayloads.entrySet())sources.add(entry.getKey(),entry.getValue().deepCopy());
        if(!sources.equals(before)||!record.has("sdk_payload")){
            record.add("sdk_payloads",sources);record.add("sdk_payload",sample.sdkPayload.deepCopy());record.addProperty("source_kind",sample.sourceKind);record.addProperty("version",record.has("version")?record.get("version").getAsInt()+1:2);
            sql.execute("UPDATE measurements SET payload=? WHERE id=?",encode(record),record.get("record_id").getAsString());emit(record.get("member_id").getAsString(),"measurement.updated",record.get("record_id").getAsString());
        }
    }
    public static String cursor(JsonObject record) { return Base64.getUrlEncoder().withoutPadding().encodeToString((Instant.parse(record.get("measured_at").getAsString()).toEpochMilli()+":"+record.get("record_id").getAsString()).getBytes(StandardCharsets.UTF_8)); }
    public synchronized List<JsonObject> events(long after,int limit) {
        if(after<0||limit<1||limit>200) throw new ApiError(400,"PAGE_LIMIT_INVALID"); List<JsonObject> out=new ArrayList<>();
        for(Map<String,Object> row:sql.query("SELECT seq,member_id,type,record_id,created_at FROM events WHERE seq>? ORDER BY seq LIMIT ?",after,limit)) {
            JsonObject value=new JsonObject(); value.addProperty("sequence",((Number)row.get("seq")).longValue()); value.addProperty("member_id",(String)row.get("member_id")); value.addProperty("type",(String)row.get("type")); value.addProperty("record_id",(String)row.get("record_id")); value.addProperty("created_at",instant(((Number)row.get("created_at")).longValue())); out.add(value);
        } return out;
    }
    public synchronized JsonObject session(String token) {
        if(token==null||token.length()<32||token.length()>256) throw new ApiError(401,"AUTH_REQUIRED");
        List<Map<String,Object>> rows=sql.query("SELECT payload FROM sessions WHERE hash=? AND expires_at>?",sha256(token),now());
        if(rows.isEmpty()) throw new ApiError(401,"AUTH_REQUIRED");
        JsonObject value=decode(rows.get(0));FamilyService family=new FamilyService(this);
        if(!value.has("account_id")) {
            String linked=null;
            if(value.has("member_ids")&&value.getAsJsonArray("member_ids").size()>0)linked=value.getAsJsonArray("member_ids").get(0).getAsString();
            JsonObject account=family.accountFor(value.get("role").getAsString(),linked);
            value.addProperty("account_id",account.get("account_id").getAsString());
            sql.execute("UPDATE sessions SET payload=? WHERE hash=?",encode(value),sha256(token));
        }
        if(value.has("chain")&&!chainActive(value.get("chain").getAsString()))throw new ApiError(401,"AUTH_REQUIRED");
        JsonObject account=family.account(value.get("account_id").getAsString());
        value.addProperty("role",family.role(account));value.addProperty("family_id",terminalId());
        value.add("member_id",account.get("member_id"));return value;
    }
    public synchronized String createSession(String role,List<String> memberIds) {
        return createSession(role,memberIds,false);
    }
    synchronized String createInvitedSession(String role) {
        return createSession(role,List.of(),true);
    }
    private String createSession(String role,List<String> memberIds,boolean separateIdentity) {
        if(!Set.of("admin","viewer","member").contains(role)) throw new ApiError(400,"ROLE_INVALID");
        JsonObject value=new JsonObject(); value.addProperty("role",role); value.add("member_ids",new Gson().toJsonTree(memberIds));
        JsonObject account=new FamilyService(this).accountFor(role,memberIds.isEmpty()?null:memberIds.get(0),separateIdentity);
        value.addProperty("account_id",account.get("account_id").getAsString());
        String token=randomToken(); sql.execute("INSERT INTO sessions(hash,payload,expires_at) VALUES(?,?,?)",sha256(token),encode(value),now()+30L*86400000); return token;
    }
    synchronized long sessionExpiry(String token){return ((Number)sql.query("SELECT expires_at FROM sessions WHERE hash=?",sha256(token)).get(0).get("expires_at")).longValue();}
    synchronized boolean chainActive(String chain){JsonObject value=document("session_chain",chain);return value!=null&&value.get("active").getAsBoolean();}
    synchronized void attachSessionChain(String token,String chain){JsonObject value=decode(sql.query("SELECT payload FROM sessions WHERE hash=?",sha256(token)).get(0));value.addProperty("chain",chain);sql.execute("UPDATE sessions SET payload=? WHERE hash=?",encode(value),sha256(token));}
    synchronized String issueForAccount(String account,String chain){
        new FamilyService(this).account(account);JsonObject value=new JsonObject();value.addProperty("account_id",account);value.addProperty("chain",chain);
        String token=randomToken();sql.execute("INSERT INTO sessions(hash,payload,expires_at) VALUES(?,?,?)",sha256(token),encode(value),now()+SessionService.ACCESS_MS);return token;
    }
    public synchronized void revoke(String token) {
        List<Map<String,Object>> rows=sql.query("SELECT payload FROM sessions WHERE hash=?",sha256(token));
        if(!rows.isEmpty()){JsonObject value=decode(rows.get(0));if(value.has("chain")){JsonObject chain=new JsonObject();chain.addProperty("active",false);putDocument("session_chain",value.get("chain").getAsString(),null,chain);}}
        sql.execute("DELETE FROM sessions WHERE hash=?",sha256(token));
    }
    synchronized void revokeAllSessions(){sql.execute("DELETE FROM sessions");sql.execute("DELETE FROM documents WHERE kind IN ('refresh_token','session_chain','credential_replay')");}
    synchronized void pruneExpiredCredentials(){
        sql.execute("DELETE FROM sessions WHERE expires_at<=?",now());
        for(Map<String,Object> row:sql.query("SELECT kind,id,payload FROM documents WHERE kind IN ('refresh_token','credential_replay')")){
            JsonObject value=decode(row);String kind=(String)row.get("kind");String expiry=kind.equals("refresh_token")?"expires":"until";
            if(value.get(expiry).getAsLong()<=now())removeDocument(kind,(String)row.get("id"));
        }
    }
    private JsonObject profileDefaults(JsonObject profile) {
        profile.addProperty("id",profile.get("member_id").getAsString());profile.addProperty("family_id",terminalId());
        if(!profile.has("role"))profile.addProperty("role","member");
        for(String field:List.of("relation","gender","age","birth_date","medical_history","height_cm","weight_kg","blood_type","phone","wechat","email")) if(!profile.has(field))profile.add(field,JsonNull.INSTANCE);
        List<String> history=new ArrayList<>();for(JsonObject entry:documents("medical_history",profile.get("member_id").getAsString()))history.add(entry.has("summary_text")?entry.get("summary_text").getAsString():entry.get("name").getAsString());
        if(history.isEmpty())profile.add("medical_history",JsonNull.INSTANCE);else profile.addProperty("medical_history",String.join("；",history));
        profile.addProperty("has_device",devicesForMember(profile.get("member_id").getAsString()).size()>0);return profile;
    }
    synchronized void writeHistorySummary(String member,String text) {
        String id=sha256(member+":profile-history-summary").substring(0,32);
        if(text==null||text.trim().isEmpty()){removeDocument("medical_history",id);return;}
        JsonObject entry=new JsonObject();entry.addProperty("id",id);entry.addProperty("member_id",member);entry.addProperty("name",text.length()>256?"用户填写的病史摘要":text.trim());entry.addProperty("summary_text",text.trim());entry.addProperty("source","user_entered_summary");entry.addProperty("updated_at",instant(now()));putDocument("medical_history",id,member,entry);
    }
    public synchronized List<String> devicesForMember(String member) {
        List<String> ids=new ArrayList<>();for(Map<String,Object> row:sql.query("SELECT device_id FROM bindings WHERE member_id=? AND until_at IS NULL ORDER BY device_id",member))ids.add((String)row.get("device_id"));return ids;
    }
    synchronized void writeMember(JsonObject value) {sql.execute("UPDATE members SET payload=? WHERE id=? AND deleted=0",encode(value),value.get("member_id").getAsString());}
    synchronized void putDocument(String kind,String id,String member,JsonObject value) {
        sql.execute("INSERT OR REPLACE INTO documents(kind,id,member_id,created_at,payload) VALUES(?,?,?,?,?)",kind,id,member,now(),encode(value));
    }
    synchronized JsonObject document(String kind,String id) {
        List<Map<String,Object>> rows=sql.query("SELECT payload FROM documents WHERE kind=? AND id=?",kind,id);return rows.isEmpty()?null:decode(rows.get(0));
    }
    synchronized List<JsonObject> documents(String kind,String member) {
        List<Map<String,Object>> rows=sql.query("SELECT payload FROM documents WHERE kind=? AND (? IS NULL OR member_id=?) ORDER BY created_at DESC,id DESC LIMIT 10001",kind,member,member);
        if(rows.size()>10000)throw new ApiError(413,"DOCUMENT_RANGE_TOO_LARGE");return decodeRows(rows);
    }
    synchronized void removeDocument(String kind,String id) {sql.execute("DELETE FROM documents WHERE kind=? AND id=?",kind,id);}
    synchronized <T>T atomic(java.util.concurrent.Callable<T> operation){return sql.transaction(operation);}
    public synchronized void emit(String member,String type,String record) {sql.execute("INSERT INTO events(member_id,type,record_id,created_at) VALUES(?,?,?,?)",member,type,record,now());}
    private void requireDevice(String id) { if(sql.query("SELECT id FROM devices WHERE id=?",id).isEmpty()) throw new ApiError(404,"DEVICE_NOT_FOUND"); }
    private static void validateName(String name) { if(name==null||name.trim().isEmpty()||name.length()>64) throw new ApiError(400,"NAME_INVALID"); }
    private JsonObject decode(Map<String,Object> row) { return JsonParser.parseString(cipher.decrypt((String)row.get("payload"))).getAsJsonObject(); }
    private List<JsonObject> decodeRows(List<Map<String,Object>> rows) { List<JsonObject> out=new ArrayList<>(); for(Map<String,Object> row:rows) out.add(decode(row)); return out; }
    private String encode(JsonObject value) { return cipher.encrypt(value.toString()); }
    public long now() { return clock.getAsLong(); }
    private static String id() { return UUID.randomUUID().toString().replace("-",""); }
    public static String randomToken() { byte[] bytes=new byte[32]; new SecureRandom().nextBytes(bytes); return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes); }
    public static String sha256(String value) { try { return hex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8))); } catch(NoSuchAlgorithmException e) { throw new IllegalStateException(e); } }
    static String hex(byte[] bytes) {
        StringBuilder out=new StringBuilder(bytes.length*2);
        for(byte value:bytes) out.append(String.format(Locale.ROOT,"%02x",value&255));
        return out.toString();
    }
    public static String instant(long time) { return Instant.ofEpochMilli(time).toString(); }
}
