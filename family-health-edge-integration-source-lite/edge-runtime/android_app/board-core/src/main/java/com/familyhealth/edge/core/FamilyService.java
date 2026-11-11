package com.familyhealth.edge.core;

import com.google.gson.*;
import java.time.*;
import java.util.*;

/** Household identity and profile rules, backed by the same encrypted store. */
public final class FamilyService {
    private final EdgeStore store;
    public FamilyService(EdgeStore store){this.store=store;}
    static String id(){return UUID.randomUUID().toString().replace("-","");}
    static String text(JsonObject object,String key,int max,boolean required) {
        JsonElement value=object.get(key);
        if(value==null||value.isJsonNull()){if(required)throw new ApiError(400,"INPUT_INVALID");return null;}
        if(!value.isJsonPrimitive()||!value.getAsJsonPrimitive().isString())throw new ApiError(400,"INPUT_INVALID");
        String s=value.getAsString().trim();if(s.length()>max||(required&&s.isEmpty()))throw new ApiError(400,"INPUT_INVALID");return s;
    }
    static void keys(JsonObject body,Set<String> allowed){for(String key:body.keySet())if(!allowed.contains(key))throw new ApiError(400,"FIELD_NOT_ALLOWED");}
    static String roleValue(String role){if(role.equals("viewer"))return "member";if(!Set.of("admin","member").contains(role))throw new ApiError(400,"ROLE_INVALID");return role;}
    public JsonObject family() {
        JsonObject result=new JsonObject();result.addProperty("family_id",store.terminalId());result.addProperty("terminal_id",store.terminalId());
        result.addProperty("member_count",store.members().size());result.addProperty("administrator_count",administratorKeys().size());result.addProperty("ordinary_member_can_view","whole_family");return result;
    }
    JsonObject accountFor(String requestedRole,String member) {
        return accountFor(requestedRole,member,false);
    }
    JsonObject accountFor(String requestedRole,String member,boolean separateIdentity) {
        synchronized(store){
            String role=roleValue(requestedRole),key=member==null?(role.equals("admin")&&!separateIdentity?"local-owner":id()):"member-"+member;
            JsonObject profile=member==null?null:store.member(member);
            JsonObject account=store.document("account",key);
            if(account==null){account=new JsonObject();account.addProperty("account_id",key);account.addProperty("member_id",member);account.addProperty("role",role);account.addProperty("active",true);}
            if(!account.get("active").getAsBoolean())throw new ApiError(401,"AUTH_REQUIRED");
            if(profile!=null&&role.equals("admin")){profile.addProperty("role","admin");store.writeMember(profile);}
            store.putDocument("account",key,member,account);return account;
        }
    }
    JsonObject account(String id) {
        JsonObject account=store.document("account",id);
        if(account==null||!account.get("active").getAsBoolean())throw new ApiError(401,"AUTH_REQUIRED");
        if(!account.get("member_id").isJsonNull())try{store.member(account.get("member_id").getAsString());}catch(ApiError removed){throw new ApiError(401,"AUTH_REQUIRED");}
        account.addProperty("family_id",store.terminalId());
        return account;
    }
    String role(JsonObject account){return account.get("member_id").isJsonNull()?account.get("role").getAsString():store.member(account.get("member_id").getAsString()).get("role").getAsString();}
    public JsonObject me(JsonObject principal) {
        JsonObject account=account(principal.get("account_id").getAsString());account.addProperty("role",role(account));account.addProperty("family_id",store.terminalId());
        JsonObject permissions=new JsonObject();permissions.addProperty("read_family_health",true);permissions.addProperty("manage_family",role(account).equals("admin"));account.add("permissions",permissions);return account;
    }
    public List<JsonObject> accounts(){List<JsonObject> result=new ArrayList<>();for(JsonObject account:store.documents("account",null))if(account.get("active").getAsBoolean())try{account.addProperty("role",role(account));account.addProperty("family_id",store.terminalId());result.add(account);}catch(ApiError removed){}return result;}
    private Set<String> administratorKeys(){Set<String> keys=new HashSet<>();for(JsonObject a:accounts())if(a.get("role").getAsString().equals("admin"))keys.add(a.get("member_id").isJsonNull()?a.get("account_id").getAsString():"member-"+a.get("member_id").getAsString());for(JsonObject p:store.members())if(p.get("role").getAsString().equals("admin"))keys.add("member-"+p.get("member_id").getAsString());return keys;}
    public JsonObject setAccountRole(String accountId,String requested) {
        synchronized(store){JsonObject account=account(accountId);String role=roleValue(requested);
            if(!account.get("member_id").isJsonNull()){setMemberRole(account.get("member_id").getAsString(),role);account.addProperty("role",role);return account;}
            if(role(account).equals("admin")&&role.equals("member")&&administratorKeys().size()<=1)throw new ApiError(409,"LAST_ADMIN_REQUIRED");
            account.addProperty("role",role);store.putDocument("account",accountId,null,account);store.emit(null,"account.role_changed",accountId);return account;
        }
    }
    public JsonObject setMemberRole(String member,String requested) {
        synchronized(store){JsonObject profile=store.member(member);String role=roleValue(requested);
            if(profile.get("role").getAsString().equals("admin")&&role.equals("member")&&administratorKeys().size()<=1)throw new ApiError(409,"LAST_ADMIN_REQUIRED");
            profile.addProperty("role",role);store.writeMember(profile);store.emit(member,"member.role_changed",member);return profile;
        }
    }
    private static final Set<String> PROFILE=Set.of("name","relation","gender","age","birth_date","medical_history","height_cm","weight_kg","blood_type","phone","wechat","email");
    public JsonObject create(JsonObject body){keys(body,PROFILE);String name=text(body,"name",64,true);validateProfile(body);synchronized(store){JsonObject profile=store.createMember(name);return patch(profile.get("member_id").getAsString(),body);}}
    public JsonObject patch(String member,JsonObject body){keys(body,PROFILE);validateProfile(body);synchronized(store){JsonObject profile=store.member(member);for(Map.Entry<String,JsonElement> field:body.entrySet())profile.add(field.getKey(),field.getValue().deepCopy());
        profile.addProperty("name",profile.get("name").getAsString().trim());
        if(profile.has("birth_date")&&!profile.get("birth_date").isJsonNull())profile.addProperty("age",Period.between(LocalDate.parse(profile.get("birth_date").getAsString()),Instant.ofEpochMilli(store.now()).atZone(ZoneId.of("Asia/Shanghai")).toLocalDate()).getYears());
        profile.addProperty("updated_at",EdgeStore.instant(store.now()));store.writeMember(profile);
        if(body.has("medical_history"))store.writeHistorySummary(member,text(body,"medical_history",8000,false));
        store.emit(member,"member.updated",member);return store.member(member);
    }}
    private void validateProfile(JsonObject body){
        for(String key:body.keySet()){
            JsonElement value=body.get(key);if(value.isJsonNull()){if(key.equals("name"))throw new ApiError(400,"NAME_INVALID");continue;}
            if(Set.of("age","height_cm","weight_kg").contains(key)){
                if(!value.isJsonPrimitive()||!value.getAsJsonPrimitive().isNumber())throw new ApiError(400,"PROFILE_INVALID");double n=value.getAsDouble();double max=key.equals("age")?130: key.equals("height_cm")?300:1000;
                if(!Double.isFinite(n)||n<0||n>max||(key.equals("age")&&n!=Math.rint(n)))throw new ApiError(400,"PROFILE_INVALID");
            }else text(body,key,key.equals("medical_history")?8000:256,key.equals("name"));
        }
        if(body.has("name"))text(body,"name",64,true);
        if(body.has("birth_date")&&!body.get("birth_date").isJsonNull())try{LocalDate date=LocalDate.parse(body.get("birth_date").getAsString());LocalDate today=Instant.ofEpochMilli(store.now()).atZone(ZoneId.of("Asia/Shanghai")).toLocalDate();if(date.isAfter(today)||date.isBefore(today.minusYears(130)))throw new Exception();}catch(Exception e){throw new ApiError(400,"BIRTH_DATE_INVALID");}
    }
    void validateArchive(String member){JsonObject profile=store.member(member);if(profile.get("role").getAsString().equals("admin")&&administratorKeys().size()<=1)throw new ApiError(409,"LAST_ADMIN_REQUIRED");}
    public void archive(String member){synchronized(store){validateArchive(member);store.deleteMember(member);for(JsonObject a:store.documents("account",member)){a.addProperty("active",false);store.putDocument("account",a.get("account_id").getAsString(),member,a);}store.emit(member,"member.archived",member);}}
    public List<JsonObject> history(String member){store.member(member);return store.documents("medical_history",member);}
    public JsonObject saveHistory(String member,String entry,JsonObject body){
        store.member(member);keys(body,Set.of("name","category","diagnosed_at","note"));
        JsonObject value=entry==null?new JsonObject():historyEntry(member,entry);
        for(Map.Entry<String,JsonElement> field:body.entrySet()){text(body,field.getKey(),field.getKey().equals("note")?4000:256,false);value.add(field.getKey(),field.getValue().deepCopy());}
        text(value,"name",256,true);
        if(value.has("diagnosed_at")&&!value.get("diagnosed_at").isJsonNull())try{LocalDate.parse(value.get("diagnosed_at").getAsString());}catch(Exception e){throw new ApiError(400,"HISTORY_DATE_INVALID");}
        if(body.has("name"))value.remove("summary_text");
        if(entry==null)entry=id();value.addProperty("id",entry);value.addProperty("member_id",member);value.addProperty("source","user_entered");value.addProperty("updated_at",EdgeStore.instant(store.now()));store.putDocument("medical_history",entry,member,value);store.emit(member,"medical_history.updated",entry);return value;
    }
    private JsonObject historyEntry(String member,String entry){JsonObject value=store.document("medical_history",entry);if(value==null||!value.get("member_id").getAsString().equals(member))throw new ApiError(404,"HISTORY_NOT_FOUND");return value;}
    public void deleteHistory(String member,String entry){store.member(member);historyEntry(member,entry);store.removeDocument("medical_history",entry);store.emit(member,"medical_history.deleted",entry);}
}
