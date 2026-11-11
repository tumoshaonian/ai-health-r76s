package com.familyhealth.edge.core;
import com.google.gson.JsonObject;
import java.util.List;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Map;
public final class Capture {
    private final EdgeStore store;
    private final Map<String,WatchSample> samples=new LinkedHashMap<>();
    private final Map<String,Long> received=new LinkedHashMap<>();
    public Capture(EdgeStore store) { this.store=store; }
    public synchronized void receive(WatchSample sample) {
        if(sample==null) return;
        sweep();
        if(store.existing(sample)!=null) return;
        if(store.saveIfAuthorized(sample)!=null) return;
        String id=EdgeStore.sha256(sample.deviceId+":"+sample.metric+":"+sample.sourceId);
        if(samples.size()>=1000&&!samples.containsKey(id)) throw new ApiError(503,"CONFIRMATION_QUEUE_FULL");
        if(samples.containsKey(id))sample=sample.merging(samples.get(id));
        samples.put(id,sample); received.put(id,store.now());
    }
    public synchronized List<JsonObject> pending() {
        sweep(); List<JsonObject> out=new ArrayList<>();
        for(Map.Entry<String,WatchSample> item:samples.entrySet()) {
            WatchSample sample=item.getValue(); JsonObject value=new JsonObject();
            value.addProperty("pending_id",item.getKey()); value.addProperty("device_id",sample.deviceId); value.addProperty("metric",sample.metric);
            if(sample.recordOnly)value.add("value",com.google.gson.JsonNull.INSTANCE);else value.addProperty("value",sample.value); value.addProperty("unit",sample.unit); value.addProperty("measured_at",EdgeStore.instant(sample.measuredAt)); value.addProperty("requires_confirmation",true); out.add(value);
            if(sample.sdkPayload!=null){value.add("sdk_payload",sample.sdkPayload.deepCopy());value.addProperty("source_kind",sample.sourceKind);}
            if(!sample.sdkPayloads.entrySet().isEmpty())value.add("sdk_payloads",sample.sdkPayloads.deepCopy());
            value.addProperty("source",sample.source); value.addProperty("simulated",sample.simulated);
            value.addProperty("source_record_id",sample.sourceId);value.addProperty("time_source",sample.timeSource);
        } return out;
    }
    public synchronized JsonObject confirm(String id) {
        return confirm(id,null);
    }
    synchronized List<JsonObject> pendingReferences(String device){
        sweep();List<JsonObject> result=new ArrayList<>();
        for(Map.Entry<String,WatchSample> entry:samples.entrySet()){WatchSample sample=entry.getValue();if(!sample.deviceId.equals(device))continue;JsonObject ref=new JsonObject();ref.addProperty("pending_id",entry.getKey());ref.addProperty("metric",sample.metric);ref.addProperty("source_record_id",sample.sourceId);result.add(ref);}return result;
    }
    public synchronized JsonObject confirm(String id,String confirmedMember) {
        sweep(); WatchSample sample=samples.get(id);
        if(sample==null) throw new ApiError(404,"PENDING_RECORD_NOT_FOUND");
        JsonObject saved=store.save(sample,true,confirmedMember); samples.remove(id); received.remove(id); return saved;
    }
    public synchronized void discardDevice(String device) {
        for(String id:new ArrayList<>(samples.keySet())) if(samples.get(id).deviceId.equals(device)) { samples.remove(id); received.remove(id); }
    }
    public synchronized void saveAuthorizedPending(String device) {
        sweep();
        for(String id:new ArrayList<>(samples.keySet())) {
            WatchSample sample=samples.get(id);
            if(sample.deviceId.equals(device)&&store.saveIfAuthorized(sample)!=null) {
                samples.remove(id);received.remove(id);
            }
        }
    }
    private void sweep() { for(String id:new ArrayList<>(received.keySet())) if(store.now()-received.get(id)>15*60000L) { samples.remove(id); received.remove(id); } }
}
