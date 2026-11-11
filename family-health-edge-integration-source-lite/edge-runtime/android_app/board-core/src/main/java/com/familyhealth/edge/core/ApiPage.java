package com.familyhealth.edge.core;
import com.google.gson.*;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.*;

/** Opaque document pagination; clients never supply page numbers as cursors. */
final class ApiPage {
    static long timestamp(String value,String error){try{return Instant.parse(value).toEpochMilli();}catch(Exception e){throw new ApiError(400,error);}}
    static Long optionalTime(String value){return value==null?null:timestamp(value,"TIME_RANGE_INVALID");}
    static void range(Long from,Long to){if(from!=null&&to!=null&&from>to)throw new ApiError(400,"TIME_RANGE_INVALID");}
    static int limit(String text){try{int n=Integer.parseInt(text);if(n<1||n>200)throw new Exception();return n;}catch(Exception e){throw new ApiError(400,"PAGE_LIMIT_INVALID");}}
    static JsonObject page(List<JsonObject> source,int limit,String cursor,String idField,String timeField){
        if(limit<1||limit>200)throw new ApiError(400,"PAGE_LIMIT_INVALID");
        String afterTime=null,afterId=null;
        if(cursor!=null&&!cursor.isEmpty())try{String[] parts=new String(Base64.getUrlDecoder().decode(cursor),StandardCharsets.UTF_8).split("\\|",2);timestamp(parts[0],"CURSOR_INVALID");if(!parts[1].matches("[a-f0-9]{32}"))throw new Exception();afterTime=parts[0];afterId=parts[1];}catch(Exception e){throw new ApiError(400,"CURSOR_INVALID");}
        List<JsonObject> rows=new ArrayList<>(source);rows.sort(Comparator.<JsonObject,String>comparing(v->v.get(timeField).getAsString()).thenComparing(v->v.get(idField).getAsString()).reversed());
        JsonArray items=new JsonArray();boolean more=false;
        for(JsonObject row:rows){String time=row.get(timeField).getAsString(),id=row.get(idField).getAsString();if(afterTime!=null&&(time.compareTo(afterTime)>0||(time.equals(afterTime)&&id.compareTo(afterId)>=0)))continue;if(items.size()==limit){more=true;break;}items.add(row);}
        JsonObject result=new JsonObject();result.add("items",items);result.add("next_cursor",JsonNull.INSTANCE);
        if(more){JsonObject last=items.get(items.size()-1).getAsJsonObject();result.addProperty("next_cursor",Base64.getUrlEncoder().withoutPadding().encodeToString((last.get(timeField).getAsString()+"|"+last.get(idField).getAsString()).getBytes(StandardCharsets.UTF_8)));}return result;
    }
}
