package com.familyhealth.edge.core;
import com.google.gson.*;
import java.util.*;

/** One report/alert pipeline around the original Dart analysis port; no second health algorithm. */
public final class ReportService {
    private final EdgeStore store;private final FamilyService family;
    public ReportService(EdgeStore store){this.store=store;this.family=new FamilyService(store);}
    public JsonObject thresholds(String member){store.member(member);JsonObject value=store.document("thresholds",member);if(value==null){value=new JsonObject();value.addProperty("member_id",member);value.addProperty("version",0);value.add("metrics",new JsonObject());}return value;}
    public JsonObject configure(String member,JsonObject body,String actor,boolean reset){
        synchronized(store){
            FamilyService.keys(body,reset?Set.of("confirmed","version"):Set.of("confirmed","version","metrics"));
            if(!body.has("confirmed")||!body.get("confirmed").isJsonPrimitive()||!body.getAsJsonPrimitive("confirmed").isBoolean()||!body.get("confirmed").getAsBoolean())throw new ApiError(400,"CONFIRMATION_REQUIRED");
            JsonObject value=thresholds(member);int version=value.get("version").getAsInt();
            if(body.has("version")&&body.get("version").getAsInt()!=version)throw new ApiError(409,"CONFIGURATION_CHANGED");
            JsonObject metrics=reset?new JsonObject():value.getAsJsonObject("metrics").deepCopy();
            if(!reset){
                if(!body.has("metrics")||!body.get("metrics").isJsonObject())throw new ApiError(400,"THRESHOLDS_INVALID");
                for(Map.Entry<String,JsonElement> entry:body.getAsJsonObject("metrics").entrySet()){
                    String metric=entry.getKey(),unit=WatchSample.UNITS.get(metric);
                    if(unit==null||unit.equals("vendor_defined"))throw new ApiError(400,"METRIC_UNIT_UNVERIFIED");
                    if(entry.getValue().isJsonNull()){metrics.remove(metric);continue;}
                    if(!entry.getValue().isJsonObject())throw new ApiError(400,"THRESHOLDS_INVALID");JsonObject bounds=entry.getValue().getAsJsonObject();FamilyService.keys(bounds,Set.of("min","max","unit"));
                    if(!bounds.has("min")&&!bounds.has("max"))throw new ApiError(400,"THRESHOLDS_INVALID");
                    for(String key:List.of("min","max"))if(bounds.has(key)&&(!bounds.get(key).isJsonPrimitive()||!bounds.getAsJsonPrimitive(key).isNumber()||!Double.isFinite(bounds.get(key).getAsDouble())||bounds.get(key).getAsDouble()<0))throw new ApiError(400,"THRESHOLDS_INVALID");
                    if(bounds.has("min")&&bounds.has("max")&&bounds.get("min").getAsDouble()>=bounds.get("max").getAsDouble())throw new ApiError(400,"THRESHOLDS_INVALID");
                    if(bounds.has("unit")&&!unit.equals(FamilyService.text(bounds,"unit",32,true)))throw new ApiError(400,"THRESHOLD_UNIT_INVALID");bounds.addProperty("unit",unit);metrics.add(metric,bounds.deepCopy());
                }
            }
            value.add("metrics",metrics);value.addProperty("version",version+1);value.addProperty("updated_by",actor);value.addProperty("updated_at",EdgeStore.instant(store.now()));store.putDocument("thresholds",member,member,value);store.emit(member,"thresholds.updated",member);return value;
        }
    }
    public JsonObject create(String member,JsonObject request,String actor,EdgeApi.Analysis engine){
        FamilyService.keys(request,Set.of("type","from","to"));String type=request.has("type")?FamilyService.text(request,"type",32,true):"weekly";
        if(!Set.of("basic","weekly","special","comparison","monthly").contains(type))throw new ApiError(400,"REPORT_TYPE_INVALID");
        long to=request.has("to")?ApiPage.timestamp(FamilyService.text(request,"to",64,true),"TIME_RANGE_INVALID"):store.now();
        long from=request.has("from")?ApiPage.timestamp(FamilyService.text(request,"from",64,true),"TIME_RANGE_INVALID"):to-(type.equals("monthly")?30L:7L)*86400000;
        if(from>to||to>store.now()+60000||to-from>366L*86400000)throw new ApiError(400,"TIME_RANGE_INVALID");
        JsonObject input;
        synchronized(store){
            input=new JsonObject();input.addProperty("member_id",member);input.addProperty("now",EdgeStore.instant(store.now()));input.add("profile",store.member(member));input.add("medical_history",new Gson().toJsonTree(family.history(member)));input.add("thresholds",thresholds(member));
            input.add("records",new Gson().toJsonTree(store.recordsInRange(member,from,to)));
        }
        if(input.getAsJsonArray("records").size()==0)throw new ApiError(409,"NO_CONFIRMED_DATA");
        if(engine==null)throw new ApiError(503,"ANALYSIS_NOT_READY");
        JsonObject analysis=engine.evaluate(input.deepCopy());
        if(analysis==null||!analysis.has("rule_version")||!analysis.has("measurements")||!analysis.get("measurements").isJsonArray())throw new ApiError(503,"ANALYSIS_INVALID_RESPONSE");
        if(analysis.has("analysis_status")&&analysis.get("analysis_status").getAsString().equals("no_supported_measurements"))throw new ApiError(422,"NO_SUPPORTED_MEASUREMENTS");
        JsonObject report=new JsonObject();String id=FamilyService.id();report.addProperty("report_id",id);report.addProperty("member_id",member);report.addProperty("family_id",store.terminalId());report.addProperty("type",type);report.addProperty("status","complete");report.addProperty("generated_at",EdgeStore.instant(store.now()));report.addProperty("generated_by",actor);report.addProperty("from",EdgeStore.instant(from));report.addProperty("to",EdgeStore.instant(to));report.addProperty("snapshot_sha256",EdgeStore.sha256(input.toString()));
        report.add("profile",input.get("profile").deepCopy());report.add("medical_history",input.get("medical_history").deepCopy());report.add("thresholds",input.get("thresholds").deepCopy());report.add("analysis",analysis.deepCopy());report.add("overall_score",JsonNull.INSTANCE);
        JsonObject quality=new JsonObject();quality.addProperty("record_count",input.getAsJsonArray("records").size());quality.addProperty("profile_context_used",false);quality.addProperty("medical_history_used",false);quality.addProperty("all_inputs_confirmed",true);
        JsonArray recordIds=new JsonArray();boolean simulated=false;for(JsonElement raw:input.getAsJsonArray("records")){JsonObject r=raw.getAsJsonObject();recordIds.add(r.get("record_id"));simulated|=r.has("simulated")&&r.get("simulated").getAsBoolean();}quality.addProperty("simulated_input",simulated);report.add("data_quality",quality);report.add("record_ids",recordIds);
        JsonArray suggestions=new JsonArray();for(JsonElement raw:analysis.getAsJsonArray("measurements")){JsonObject item=raw.getAsJsonObject();if(item.has("triggers")&&!item.getAsJsonArray("triggers").isEmpty()){JsonObject suggestion=new JsonObject();suggestion.add("metric",item.get("metric"));suggestion.addProperty("text","该指标出现规则关注项，请结合测量记录复核并持续关注。");suggestion.add("basis",item.get("triggers").deepCopy());suggestions.add(suggestion);}}
        report.add("suggestions",suggestions);JsonArray limitations=new JsonArray();limitations.add("当前复用原健康规则；年龄、性别和病史作为档案快照保留，尚未作为独立分析因子。");limitations.add("未提供经过确认的评分能力，overall_score 为空；没有关注项不等于健康诊断。");report.add("limitations",limitations);
        store.atomic(()->{store.member(member);store.putDocument("report",id,member,report);generateAlerts(report);store.emit(member,"report.created",id);return null;});
        return report;
    }
    public JsonObject report(String id){JsonObject value=store.document("report",id);if(value==null)throw new ApiError(404,"REPORT_NOT_FOUND");store.member(value.get("member_id").getAsString());return value;}
    public JsonObject reports(String member,Map<String,String> query){
        store.member(member);String type=query.get("type");
        if(type!=null&&!Set.of("basic","weekly","special","comparison","monthly").contains(type))throw new ApiError(400,"REPORT_TYPE_INVALID");
        Long from=ApiPage.optionalTime(query.get("from")),to=ApiPage.optionalTime(query.get("to"));ApiPage.range(from,to);
        List<JsonObject> rows=new ArrayList<>();
        for(JsonObject report:store.documents("report",member)){
            long time=ApiPage.timestamp(report.get("generated_at").getAsString(),"TIME_RANGE_INVALID");
            if((type==null||report.get("type").getAsString().equals(type))&&(from==null||time>=from)&&(to==null||time<=to))rows.add(report);
        }
        String latest=query.getOrDefault("latest","false");if(!Set.of("true","false").contains(latest))throw new ApiError(400,"QUERY_INVALID");
        int limit=latest.equals("true")?1:ApiPage.limit(query.getOrDefault("limit","20"));
        return ApiPage.page(rows,limit,query.get("cursor"),"report_id","generated_at");
    }
    private void generateAlerts(JsonObject report){
        JsonObject analysis=report.getAsJsonObject("analysis");String member=report.get("member_id").getAsString();
        for(JsonElement raw:analysis.getAsJsonArray("measurements")){
            JsonObject item=raw.getAsJsonObject();if(!item.has("triggers"))continue;
            for(JsonElement triggerRaw:item.getAsJsonArray("triggers")){
                JsonObject trigger=triggerRaw.getAsJsonObject();String level=trigger.get("level").getAsString();
                if(!Set.of("ATTENTION","OBSERVE").contains(level))continue;
                String fingerprint=member+":"+item.get("metric")+":"+item.get("measured_at")+":"+analysis.get("rule_version")+":"+trigger.get("code")+":"+report.getAsJsonObject("thresholds").get("version");String id=EdgeStore.sha256(fingerprint).substring(0,32);
                if(store.document("alert",id)!=null)continue;
                JsonObject value=new JsonObject();value.addProperty("alert_id",id);value.addProperty("member_id",member);value.addProperty("family_id",store.terminalId());value.add("member_name",report.getAsJsonObject("profile").get("name"));value.add("metric",item.get("metric"));value.add("value",item.get("value"));value.add("unit",item.get("unit"));value.add("measured_at",item.get("measured_at"));value.addProperty("level",level);value.addProperty("status","unread");value.addProperty("created_at",EdgeStore.instant(store.now()));value.add("trigger",trigger.deepCopy());value.add("report_id",report.get("report_id"));value.addProperty("message","指标触发健康管理关注规则，请复核测量记录。");store.putDocument("alert",id,member,value);store.emit(member,"alert.created",id);
            }
        }
    }
    public JsonObject alerts(Map<String,String> query){String member=query.get("member_id"),status=query.getOrDefault("status","all"),level=query.get("level");if(member!=null)store.member(member);if(!Set.of("all","active","unread","read","ignored").contains(status))throw new ApiError(400,"ALERT_STATUS_INVALID");if(level!=null&&!Set.of("ATTENTION","OBSERVE").contains(level))throw new ApiError(400,"ALERT_LEVEL_INVALID");List<JsonObject> rows=new ArrayList<>();for(JsonObject r:store.documents("alert",member)){try{store.member(r.get("member_id").getAsString());}catch(ApiError removed){continue;}String s=r.get("status").getAsString();if((status.equals("all")||s.equals(status)||(status.equals("active")&&s.equals("unread")))&&(level==null||r.get("level").getAsString().equals(level)))rows.add(r);}return ApiPage.page(rows,ApiPage.limit(query.getOrDefault("limit","100")),query.get("cursor"),"alert_id","created_at");}
    public JsonObject action(String id,JsonObject body,String actor){FamilyService.keys(body,Set.of("action"));String action=FamilyService.text(body,"action",16,true);if(!Set.of("read","ignore").contains(action))throw new ApiError(400,"ALERT_ACTION_INVALID");synchronized(store){JsonObject value=store.document("alert",id);if(value==null)throw new ApiError(404,"ALERT_NOT_FOUND");String member=value.get("member_id").getAsString();store.member(member);value.addProperty("status",action.equals("read")?"read":"ignored");value.addProperty("acted_by",actor);value.addProperty("acted_at",EdgeStore.instant(store.now()));store.putDocument("alert",id,member,value);store.emit(member,"alert.updated",id);return value;}}
}
