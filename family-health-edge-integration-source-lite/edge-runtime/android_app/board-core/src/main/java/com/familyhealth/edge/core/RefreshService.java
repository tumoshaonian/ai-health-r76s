package com.familyhealth.edge.core;
import com.google.gson.*;
import java.util.*;

/** Shares one SDK operation across phone/TV refresh requests, without blocking HTTP for BLE. */
public final class RefreshService {
    private final EdgeStore store;private final Capture capture;
    public RefreshService(EdgeStore store,Capture capture){this.store=store;this.capture=capture;}
    public JsonObject start(String member,JsonObject body,EdgeApi.Control sdk){
        FamilyService.keys(body,Set.of("device_id"));store.member(member);if(sdk==null)throw new ApiError(503,"SDK_NOT_READY");
        List<String> devices=store.devicesForMember(member);String device=body.has("device_id")?FamilyService.text(body,"device_id",128,true):null;
        if(device==null){if(devices.isEmpty())throw new ApiError(409,"MEMBER_HAS_NO_DEVICE");if(devices.size()>1)throw new ApiError(409,"DEVICE_SELECTION_REQUIRED");device=devices.get(0);}
        if(!devices.contains(device))throw new ApiError(409,"DEVICE_MEMBER_MISMATCH");
        synchronized(this){
            for(JsonObject existing:store.documents("refresh",member))if(existing.get("device_id").getAsString().equals(device)&&Set.of("accepted","running").contains(existing.get("status").getAsString())){
                JsonObject current=result(existing.get("refresh_id").getAsString(),sdk);
                if(Set.of("accepted","running").contains(current.get("status").getAsString()))return current;
            }
            int before=store.measurementCount(member,device);JsonObject command;
            try{command=sdk.submit("sync",device);}catch(ApiError error){
                JsonObject status=sdk.status();
                if(!error.code.equals("SDK_BUSY")||!status.has("active_command_id")||status.get("active_command_id").isJsonNull()||!status.has("active_command_type")||!status.get("active_command_type").getAsString().equals("sync")||!status.has("device_id")||!device.equals(status.get("device_id").getAsString()))throw error;
                command=sdk.command(status.get("active_command_id").getAsString());
            }
            JsonObject value=new JsonObject();String id=FamilyService.id();value.addProperty("refresh_id",id);value.addProperty("member_id",member);value.addProperty("device_id",device);value.addProperty("family_id",store.terminalId());value.add("command_id",command.get("command_id"));value.addProperty("status","accepted");value.addProperty("created_at",EdgeStore.instant(store.now()));value.addProperty("baseline_count",before);value.addProperty("saved_count",0);value.addProperty("pending_count",0);value.addProperty("source","board_sdk");store.putDocument("refresh",id,member,value);store.emit(member,"refresh.started",id);return value;
        }
    }
    public JsonObject result(String id,EdgeApi.Control sdk){
        synchronized(this){
            JsonObject value=store.document("refresh",id);if(value==null)throw new ApiError(404,"REFRESH_NOT_FOUND");
            String member=value.get("member_id").getAsString(),device=value.get("device_id").getAsString();store.member(member);
            String previous=value.get("status").getAsString();
            if(previous.equals("requires_confirmation")){
                List<JsonObject> pending=capture.pendingReferences(device);Set<String> current=new HashSet<>();for(JsonObject p:pending)current.add(p.get("pending_id").getAsString());
                int remaining=0;boolean lost=!value.has("confirmation_sources");
                if(value.has("confirmation_sources"))for(JsonElement raw:value.getAsJsonArray("confirmation_sources")){
                    JsonObject ref=raw.getAsJsonObject();
                    if(current.contains(ref.get("pending_id").getAsString()))remaining++;
                    else if(!store.sourceConfirmed(device,ref.get("metric").getAsString(),ref.get("source_record_id").getAsString()))lost=true;
                }
                value.addProperty("pending_count",remaining);value.addProperty("saved_count",Math.max(0,store.measurementCount(member,device)-value.get("baseline_count").getAsInt()));
                if(lost){value.addProperty("status","failed");value.addProperty("error_code","CONFIRMATION_NOT_COMPLETED");}
                else if(remaining==0)value.addProperty("status","succeeded");
            }else if(Set.of("accepted","running").contains(previous)){
                if(sdk==null)throw new ApiError(503,"SDK_NOT_READY");JsonObject command;
                try{command=sdk.command(value.get("command_id").getAsString());}catch(ApiError error){if(error.status!=404)throw error;command=new JsonObject();command.addProperty("status","failed");command.addProperty("error_code","SYNC_INTERRUPTED");}
                String status=command.get("status").getAsString();
                List<JsonObject> pending=capture.pendingReferences(device);
                value.addProperty("saved_count",Math.max(0,store.measurementCount(member,device)-value.get("baseline_count").getAsInt()));value.addProperty("pending_count",pending.size());
                if(status.equals("failed")&&command.has("error_code")&&!command.get("error_code").isJsonNull()
                        &&command.get("error_code").getAsString().equals("SDK_SYNC_PARTIAL_FAILURE")
                        &&(value.get("saved_count").getAsInt()>0||!pending.isEmpty()||
                        (command.has("successful_history_count")&&command.get("successful_history_count").getAsInt()>0)))status="partial_success";
                if(status.equals("succeeded")||status.equals("partial_success")){
                    value.addProperty("read_finished_at",command.has("finished_at")?command.get("finished_at").getAsString():EdgeStore.instant(store.now()));
                    if(status.equals("succeeded")&&!pending.isEmpty()){status="requires_confirmation";value.add("confirmation_sources",new Gson().toJsonTree(pending));}
                }
                value.addProperty("status",status);if(command.has("error_code"))value.add("error_code",command.get("error_code"));if(command.has("failed_history_types"))value.add("failed_history_types",command.get("failed_history_types").deepCopy());
            }else return value;
            String status=value.get("status").getAsString();
            if(!status.equals(previous)){
                if(status.equals("requires_confirmation"))store.emit(member,"refresh.awaiting_confirmation",id);
                else if(Set.of("succeeded","failed","partial_success").contains(status)){value.addProperty("finished_at",EdgeStore.instant(store.now()));store.emit(member,"refresh.finished",id);}
            }
            store.putDocument("refresh",id,member,value);return value;
        }
    }
}
