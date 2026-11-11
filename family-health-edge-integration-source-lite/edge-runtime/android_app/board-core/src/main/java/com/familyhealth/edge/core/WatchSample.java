package com.familyhealth.edge.core;

import java.util.*;
import com.google.gson.*;

/** One normalized scalar. Ambiguous vendor units remain explicitly vendor_defined. */
public class WatchSample {
    public static final Map<String,String> UNITS=Map.ofEntries(
        Map.entry("heart_rate","bpm"),Map.entry("steps","count"),Map.entry("distance","vendor_defined"),Map.entry("calories","vendor_defined"),
        Map.entry("deep_sleep_seconds","s"),Map.entry("light_sleep_seconds","s"),Map.entry("rem_sleep_seconds","s"),
        Map.entry("systolic_blood_pressure","mmHg"),Map.entry("diastolic_blood_pressure","mmHg"),Map.entry("blood_oxygen","%"),
        Map.entry("respiration_rate","breaths/min"),Map.entry("hrv","vendor_defined"),Map.entry("blood_glucose_vendor","vendor_defined"),
        Map.entry("temperature_integer","vendor_defined"),Map.entry("temperature_fraction","vendor_defined"),Map.entry("sdk_record","vendor_defined"));
    public final String deviceId,sourceId,timeSource,metric,unit;
    public final long measuredAt,periodStart;
    public final double value;
    public final boolean simulated;
    public final String source;
    public final JsonObject sdkPayload;
    public final JsonObject sdkPayloads=new JsonObject();
    public final String sourceKind;
    public final boolean recordOnly;
    public WatchSample(String device,String source,long time,double value,String timeSource,String metric) {
        this(device,source,time,value,timeSource,metric,time);
    }
    public WatchSample(String device,String source,long time,double value,String timeSource,String metric,long periodStart) {
        this(device,source,time,value,timeSource,metric,periodStart,false);
    }
    private WatchSample(String device,String sourceId,long time,double value,String timeSource,String metric,long periodStart,boolean simulated) {
        this(device,sourceId,time,value,timeSource,metric,periodStart,simulated,null,null);
    }
    private WatchSample(String device,String sourceId,long time,double value,String timeSource,String metric,long periodStart,boolean simulated,JsonObject payload,String kind) {
        this.deviceId=device;this.sourceId=sourceId;this.measuredAt=time;this.value=value;this.timeSource=timeSource;this.metric=metric;this.unit=UNITS.get(metric);this.periodStart=periodStart;
        this.simulated=simulated;this.source=simulated?"lab_test_input":"yucheng_sdk";
        this.sdkPayload=payload==null?null:payload.deepCopy();this.sourceKind=kind;this.recordOnly=metric.equals("sdk_record");
        if(payload!=null)sdkPayloads.add(kind,payload.deepCopy());
    }
    WatchSample merging(WatchSample previous){WatchSample merged=new WatchSample(deviceId,sourceId,measuredAt,value,timeSource,metric,periodStart,simulated,sdkPayload,sourceKind);for(Map.Entry<String,JsonElement> entry:previous.sdkPayloads.entrySet())merged.sdkPayloads.add(entry.getKey(),entry.getValue().deepCopy());for(Map.Entry<String,JsonElement> entry:sdkPayloads.entrySet())merged.sdkPayloads.add(entry.getKey(),entry.getValue().deepCopy());return merged;}
    public static WatchSample lab(String id,long time,double value,String metric) {
        return new WatchSample("lab-watch","lab:"+id,time,value,"received_at",metric,time,true);
    }
    public boolean valid(long now) {
        return unit!=null&&(recordOnly?sdkPayload!=null:(Double.isFinite(value)&&value>=0&&value<=Integer.MAX_VALUE))
            &&(!metric.equals("heart_rate")||(value>0&&value<=255&&value==Math.rint(value)))
            &&(!metric.equals("blood_oxygen")||(value>0&&value<=100))
            &&(!metric.endsWith("blood_pressure")||value>0)
            &&periodStart>=946684800000L&&periodStart<=measuredAt&&measuredAt<=now+60000&&sourceId!=null&&sourceId.length()<=200;
    }
    public static List<WatchSample> fromSdk(String kind,String device,Object raw,long receivedAt,boolean history) {
        List<WatchSample> result=new ArrayList<>();walk(kind,device,raw,receivedAt,history,0,result);return result;
    }
    private static void walk(String kind,String device,Object raw,long receivedAt,boolean history,int depth,List<WatchSample> out) {
        if(depth>8)throw new ApiError(413,"SDK_BATCH_TOO_DEEP");
        if(raw instanceof Map) {
            Map<?,?> map=(Map<?,?>)raw;
            boolean mapped=Set.of("heart","blood","sport","sleep","combined","blood_oxygen","realtime_combined").contains(kind);
            String timeKey=kind.equals("heart")?"heartStartTime":kind.equals("blood")?"bloodStartTime":kind.equals("sport")?"sportEndTime":kind.equals("sleep")?"endTime":kind.equals("blood_oxygen")?"bloodOxygenStartTime":map.containsKey("time")?"time":map.containsKey("endTime")?"endTime":"startTime";
            boolean leaf=kind.equals("heart")?map.containsKey("heartValue"):kind.equals("blood")?map.containsKey("bloodSBP")||map.containsKey("bloodDBP"):
                kind.equals("sport")?map.containsKey("sportStep"):kind.equals("sleep")?map.containsKey("deepSleepTotal")||map.containsKey("lightSleepTotal"):
                kind.equals("blood_oxygen")?map.containsKey("bloodOxygenValue"):
                kind.equals("realtime_combined")?map.containsKey("heartRate")||map.containsKey("bloodOxygen")||map.containsKey("tempInteger")||map.containsKey("step"):
                kind.equals("combined")?(map.containsKey("startTime")||map.containsKey("OOValue")||map.containsKey("heartValue")||map.containsKey("SBPValue")||map.containsKey("bloodSugarValue")||map.containsKey("tempIntValue")||map.containsKey("hrvValue")||map.containsKey("DBPValue")||map.containsKey("respiratoryRateValue")||map.containsKey("tempFloatValue")||map.containsKey("stepValue")):
                map.containsKey(timeKey)||map.keySet().stream().anyMatch(key->!Set.of("dataType","data","code","error_code").contains(String.valueOf(key))&&!(map.get(key) instanceof Map)&&!(map.get(key) instanceof Iterable));
            if(leaf) {
                JsonObject payload=new Gson().toJsonTree(map).getAsJsonObject();
                if(payload.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8).length>65536)throw new ApiError(413,"SDK_RECORD_TOO_LARGE");
                int before=out.size();
                Object timestamp=map.get(timeKey);long time=receivedAt;String source="received_at";
                if(timestamp instanceof Number) {time=((Number)timestamp).longValue();if(time>=1000000000L&&time<100000000000L)time*=1000;source="device";}
                else if(history){out.add(new WatchSample(device,kind+":payload:"+EdgeStore.sha256(payload.toString()),receivedAt,Double.NaN,"received_at","sdk_record",receivedAt,false,payload,kind));return;}
                if(time<946684800000L||time>receivedAt+60000){out.add(new WatchSample(device,kind+":payload:"+EdgeStore.sha256(payload.toString()),receivedAt,Double.NaN,"received_at","sdk_record",receivedAt,false,payload,kind));return;}
                long periodStart=time;
                String id=(source.equals("device")?"device:":"received:")+time;
                if(kind.equals("sport")||kind.equals("sleep")) {
                    Object start=map.get(kind.equals("sport")?"sportStartTime":"startTime");
                    if(!(start instanceof Number)&&history){out.add(new WatchSample(device,kind+":payload:"+EdgeStore.sha256(payload.toString()),receivedAt,Double.NaN,"received_at","sdk_record",receivedAt,false,payload,kind));return;}
                    if(start instanceof Number){periodStart=((Number)start).longValue();if(periodStart>=1000000000L&&periodStart<100000000000L)periodStart*=1000;}
                    id=kind+":"+periodStart+":"+time;
                }
                if(!mapped&&map.get("startTime") instanceof Number&&map.get("endTime") instanceof Number){periodStart=((Number)map.get("startTime")).longValue();if(periodStart>=1000000000L&&periodStart<100000000000L)periodStart*=1000;}
                if(periodStart<946684800000L||periodStart>time){out.add(new WatchSample(device,kind+":payload:"+EdgeStore.sha256(payload.toString()),receivedAt,Double.NaN,"received_at","sdk_record",receivedAt,false,payload,kind));return;}
                String[][] fields=kind.equals("heart")?new String[][]{{"heartValue","heart_rate"}}:
                    kind.equals("blood")?new String[][]{{"bloodSBP","systolic_blood_pressure"},{"bloodDBP","diastolic_blood_pressure"},{"heartValue","heart_rate"},{"hrvValue","hrv"}}:
                    kind.equals("sport")?new String[][]{{"sportStep","steps"},{"sportDistance","distance"},{"sportCalorie","calories"}}:
                    kind.equals("sleep")?new String[][]{{"deepSleepTotal","deep_sleep_seconds"},{"lightSleepTotal","light_sleep_seconds"},{"rapidEyeMovementTotal","rem_sleep_seconds"}}:
                    kind.equals("blood_oxygen")?new String[][]{{"bloodOxygenValue","blood_oxygen"}}:
                    kind.equals("realtime_combined")?new String[][]{{"heartRate","heart_rate"},{"step","steps"},{"dis","distance"},{"kcal","calories"},{"SBP","systolic_blood_pressure"},{"DBP","diastolic_blood_pressure"},{"bloodOxygen","blood_oxygen"},{"respirationRate","respiration_rate"},{"tempInteger","temperature_integer"},{"tempFloat","temperature_fraction"}}:
                    kind.equals("combined")?new String[][]{{"heartValue","heart_rate"},{"stepValue","steps"},{"SBPValue","systolic_blood_pressure"},{"DBPValue","diastolic_blood_pressure"},{"OOValue","blood_oxygen"},{"respiratoryRateValue","respiration_rate"},{"hrvValue","hrv"},{"bloodSugarValue","blood_glucose_vendor"},{"tempIntValue","temperature_integer"},{"tempFloatValue","temperature_fraction"}}:new String[][]{};
                for(String[] field:fields)if(map.get(field[0]) instanceof Number) {
                    double number=((Number)map.get(field[0])).doubleValue();
                    if(kind.equals("combined")&&number==0)continue; // SDK documents zero combined fields as unavailable.
                    WatchSample sample=new WatchSample(device,id,time,number,source,field[1],periodStart,false,payload,kind);
                    if(sample.valid(receivedAt))out.add(sample);
                }
                if(out.size()==before){WatchSample rawRecord=new WatchSample(device,kind+":"+id,time,Double.NaN,source,"sdk_record",periodStart,false,payload,kind);if(rawRecord.valid(receivedAt))out.add(rawRecord);}
            } else {
                int n=0;for(Object nested:map.values()){if(++n>10000)throw new ApiError(413,"SDK_BATCH_TOO_LARGE");walk(kind,device,nested,receivedAt,history,depth+1,out);}
            }
        } else if(raw instanceof Iterable) {
            int n=0;for(Object nested:(Iterable<?>)raw){if(++n>10000)throw new ApiError(413,"SDK_BATCH_TOO_LARGE");walk(kind,device,nested,receivedAt,history,depth+1,out);}
        }
        if(out.size()>10000)throw new ApiError(413,"SDK_BATCH_TOO_LARGE");
    }
}
