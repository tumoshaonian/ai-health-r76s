package com.familyhealth.edge.core;
import java.util.Map;
/** Compatibility constructor for existing heart-only fixtures and callers. */
public final class HeartSample extends WatchSample {
    public HeartSample(String deviceId,String sourceId,long measuredAt,int value,String timeSource) {
        super(deviceId,sourceId,measuredAt,value,timeSource,"heart_rate");
    }
    public static HeartSample fromSdk(String device, Map<?,?> raw, long receivedAt, boolean history) {
        java.util.List<WatchSample> samples=WatchSample.fromSdk("heart",device,raw,receivedAt,history);
        WatchSample sample=samples.stream().filter(s->s.metric.equals("heart_rate")).findFirst().orElse(null);
        if(sample==null)return null;
        return new HeartSample(device,sample.sourceId,sample.measuredAt,(int)sample.value,sample.timeSource);
    }
}
