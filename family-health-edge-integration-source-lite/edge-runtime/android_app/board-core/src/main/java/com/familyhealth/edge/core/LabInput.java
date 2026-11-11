package com.familyhealth.edge.core;
import com.google.gson.*;

/** Explicit development-only source; installed on EdgeApi only by the lab Android flavor. */
public final class LabInput {
    private final EdgeStore store;private final Capture capture;
    public LabInput(EdgeStore store,Capture capture){this.store=store;this.capture=capture;}
    public JsonObject receive(JsonObject body) {
        try {
            if(!body.has("metric")||!body.get("metric").isJsonPrimitive()||!body.getAsJsonPrimitive("metric").isString()
                ||!body.has("source_record_id")||!body.get("source_record_id").isJsonPrimitive()||!body.getAsJsonPrimitive("source_record_id").isString()
                ||!body.has("value")||!body.get("value").isJsonPrimitive()||!body.getAsJsonPrimitive("value").isNumber())throw new ApiError(400,"LAB_SAMPLE_INVALID");
            String id=body.get("source_record_id").getAsString();
            if(!id.matches("[A-Za-z0-9._-]{1,100}"))throw new ApiError(400,"LAB_SOURCE_ID_INVALID");
            long time=body.has("measured_at")?java.time.Instant.parse(body.get("measured_at").getAsString()).toEpochMilli():store.now();
            WatchSample sample=WatchSample.lab(id,time,body.get("value").getAsDouble(),body.get("metric").getAsString());
            if(!sample.valid(store.now()))throw new ApiError(400,"LAB_SAMPLE_INVALID");
            store.device("lab-watch","模拟测试数据入口");capture.receive(sample);
            JsonObject existing=store.existing(sample);if(existing!=null)return existing;
            String pendingId=EdgeStore.sha256(sample.deviceId+":"+sample.metric+":"+sample.sourceId);
            return capture.pending().stream().filter(p->p.get("pending_id").getAsString().equals(pendingId)).findFirst().orElseThrow(()->new ApiError(503,"LAB_SAMPLE_NOT_QUEUED"));
        }catch(ApiError error){throw error;}catch(RuntimeException error){throw new ApiError(400,"LAB_SAMPLE_INVALID");}
    }
}
