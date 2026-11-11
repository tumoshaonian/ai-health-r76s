package com.familyhealth.edge.core;

import com.google.gson.*;
import java.util.*;

/** One device model for single/multiple connections; adapter declares its actual capacity. */
final class DeviceControl implements EdgeApi.Control {
    private final EdgeStore store;private final EdgeApi.Control backend;
    DeviceControl(EdgeStore store,EdgeApi.Control backend){this.store=store;this.backend=backend;}
    private static String text(JsonObject object,String key){return object.has(key)&&!object.get(key).isJsonNull()?object.get(key).getAsString():null;}
    private Set<String> targets(JsonObject snapshot){
        Set<String> targets=new LinkedHashSet<>();
        for(JsonObject value:store.documents("device_target",null))if(value.get("auto_connect").getAsBoolean())targets.add(value.get("device_id").getAsString());
        String legacy=text(snapshot,"desired_device_id");if(legacy!=null)targets.add(legacy);
        if(snapshot.has("connections"))for(JsonElement raw:snapshot.getAsJsonArray("connections")){JsonObject c=raw.getAsJsonObject();if(c.has("auto_connect")&&c.get("auto_connect").getAsBoolean())targets.add(c.get("device_id").getAsString());}
        return targets;
    }
    private void target(String device,boolean enabled){if(device==null)return;JsonObject value=new JsonObject();value.addProperty("device_id",device);value.addProperty("auto_connect",enabled);store.putDocument("device_target",device,null,value);}
    public JsonObject status(){synchronized(store){
        JsonObject value=backend.status().deepCopy();Set<String> wanted=targets(value);Map<String,JsonObject> actual=new LinkedHashMap<>();
        if(value.has("connections"))for(JsonElement raw:value.getAsJsonArray("connections")){JsonObject entry=raw.getAsJsonObject();actual.put(entry.get("device_id").getAsString(),entry.deepCopy());}
        String current=text(value,"device_id"),desired=text(value,"desired_device_id");
        JsonArray result=new JsonArray();Set<String> connected=new LinkedHashSet<>();
        List<JsonObject> devices=store.devices();Set<String> known=new LinkedHashSet<>(wanted);known.addAll(actual.keySet());if(current!=null)known.add(current);for(JsonObject d:devices)known.add(d.get("device_id").getAsString());
        for(String id:known){JsonObject entry=actual.getOrDefault(id,new JsonObject());entry.addProperty("device_id",id);
            if(!entry.has("state"))entry.addProperty("state",id.equals(current)?"connected":id.equals(desired)?text(value,"state"):"disconnected");
            entry.addProperty("auto_connect",wanted.contains(id));entry.add("member_id",JsonNull.INSTANCE);
            for(JsonObject device:devices)if(device.get("device_id").getAsString().equals(id))entry.add("member_id",device.get("member_id"));
            if(!entry.has("active_command_id"))entry.add("active_command_id",id.equals(current)||id.equals(desired)?value.get("active_command_id"):JsonNull.INSTANCE);
            if(!entry.has("last_error"))entry.add("last_error",id.equals(current)||id.equals(desired)?value.get("last_error"):JsonNull.INSTANCE);
            if(!entry.has("last_sync_at"))entry.add("last_sync_at",JsonNull.INSTANCE);
            if(entry.get("state")!=null&&entry.get("state").getAsString().equals("connected"))connected.add(id);result.add(entry);
        }
        value.add("connections",result);value.addProperty("connected_count",connected.size());
        value.addProperty("device_id",connected.size()==1?connected.iterator().next():null);value.addProperty("desired_device_id",wanted.size()==1?wanted.iterator().next():null);return value;
    }}
    public JsonObject submit(String type,String device){synchronized(store){JsonObject snapshot=backend.status();Set<String> wanted=targets(snapshot);
        if(Set.of("sync","disconnect").contains(type)&&device==null){Set<String> choices=new LinkedHashSet<>(wanted);String current=text(snapshot,"device_id");if(current!=null)choices.add(current);if(choices.size()>1)throw new ApiError(409,"DEVICE_SELECTION_REQUIRED");if(choices.size()==1)device=choices.iterator().next();}
        if(type.equals("connect")){
            JsonElement cap=snapshot.get("simultaneous_connections");
            if(cap!=null&&!cap.isJsonNull()&&!wanted.contains(device)&&wanted.size()>=cap.getAsInt())throw new ApiError(409,"CONNECTION_CAPACITY_REACHED");
        }
        JsonObject command=backend.submit(type,device);if(type.equals("connect"))target(device,true);if(type.equals("disconnect"))target(device,false);return command;
    }}
    public void stop(String device){synchronized(store){backend.stop(device);target(device,false);}}
    public JsonObject command(String id){return backend.command(id);}
}
