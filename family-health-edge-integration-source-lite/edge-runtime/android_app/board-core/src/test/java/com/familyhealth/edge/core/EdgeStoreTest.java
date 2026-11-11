package com.familyhealth.edge.core;

import com.google.gson.JsonObject;
import org.junit.*;
import java.nio.file.*;
import java.sql.*;
import java.util.*;
import java.util.concurrent.Callable;
import static org.junit.Assert.*;

public class EdgeStoreTest {
    private Path file;
    private Sql sql;
    private EdgeStore store;
    private long now=1800000000000L;
    private final PayloadCipher cipher = new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES"));
    @Before public void open() throws Exception {
        file = Files.createTempFile("edge-store-", ".db");
        sql = new JdbcSql(file);
        store = new EdgeStore(sql, cipher, () -> now);
    }
    @After public void close() throws Exception { sql.close(); Files.deleteIfExists(file); }
    @Test public void memberSurvivesDatabaseReopenWithoutSeedingDemoMembers() {
        assertEquals(0, store.members().size());
        JsonObject member = store.createMember("家庭成员甲");
        sql.close();
        sql = new JdbcSql(file);
        store = new EdgeStore(sql, cipher, () -> 1800000000000L);
        assertEquals(1, store.members().size());
        assertEquals("家庭成员甲", store.members().get(0).get("name").getAsString());
        assertEquals(member.get("member_id"), store.members().get(0).get("member_id"));
    }
    @Test public void replayThreeTimesDoesNotDuplicateOrCrossMembers() {
        JsonObject first=store.createMember("甲"), second=store.createMember("乙");
        store.device("watch-a","手表"); store.bind("watch-a",first.has("member_id")?first.get("member_id").getAsString():"missing");
        String id=first.has("member_id")?first.get("member_id").getAsString():"missing";
        for(int replay=0;replay<3;replay++) for(int i=0;i<100;i++) store.save(new HeartSample("watch-a","sample-"+i,1800000000000L,72,"device"),true);
        assertEquals(100,store.measurements(id,200,null).size());
        assertEquals(0,store.measurements(second.has("member_id")?second.get("member_id").getAsString():"other",200,null).size());
    }
    @Test public void unconfirmedDataCannotBePersisted() {
        String member=store.createMember("甲").has("member_id")?store.members().get(0).get("member_id").getAsString():"missing";
        store.device("watch-a","手表"); store.bind("watch-a",member);
        try { store.save(new HeartSample("watch-a","sample",1800000000000L,72,"device"),false); fail("unconfirmed data must be rejected"); }
        catch(IllegalArgumentException expected) { assertEquals(0,store.measurements(member,200,null).size()); }
    }
    @Test public void noBindingCannotSilentlyAssignSampleToDefaultMember() {
        store.device("watch-a","手表");
        try { store.save(new HeartSample("watch-a","sample",1800000000000L,72,"device"),true); fail("missing binding must be rejected"); }
        catch(IllegalArgumentException expected) { assertEquals(0,store.members().size()); }
    }
    @Test public void sdkHistoryPreservesDeviceTimeAndRejectsMissingOrZeroValues() {
        HeartSample sample=HeartSample.fromSdk("watch-a",Map.of("heartStartTime",1800000000000L,"heartValue",72),1800000001000L,true);
        assertNotNull(sample); assertEquals(1800000000000L,sample.measuredAt); assertEquals(72,sample.value,0);
        assertEquals("history identity must not depend on its value",sample.sourceId,HeartSample.fromSdk("watch-a",Map.of("heartStartTime",1800000000000L,"heartValue",73),1800000001000L,true).sourceId);
        assertNull(HeartSample.fromSdk("watch-a",Map.of("heartValue",72),1800000001000L,true));
        assertNull(HeartSample.fromSdk("watch-a",Map.of("heartStartTime",1800000000000L,"heartValue",0),1800000001000L,true));
    }
    @Test public void rebindingPreservesHistoricalOwnershipAndClearsCaptureGrant() {
        String a=store.createMember("甲").get("member_id").getAsString(),b=store.createMember("乙").get("member_id").getAsString();
        store.device("watch-a","手表"); store.bind("watch-a",a); store.authorizeCapture("watch-a",true);
        HeartSample old=new HeartSample("watch-a","old",now,72,"device");
        now+=1000; store.bind("watch-a",b);
        assertFalse(store.isCaptureAuthorized(new HeartSample("watch-a","new",now,73,"device")));
        store.save(old,true); store.save(new HeartSample("watch-a","new",now,73,"device"),true);
        assertEquals(72,store.measurements(a,10,null).get(0).get("value").getAsInt());
        assertEquals(73,store.measurements(b,10,null).get(0).get("value").getAsInt());
    }
    @Test public void cursorPaginatesEqualTimestampsWithoutRepeatsAndEventsAreIdempotent() {
        String member=store.createMember("甲").get("member_id").getAsString(); store.device("watch-a","手表"); store.bind("watch-a",member);
        for(int i=0;i<15;i++) store.save(new HeartSample("watch-a","s"+i,now,72,"device"),true);
        Set<String> ids=new HashSet<>(); String cursor=null;
        for(int page=0;page<3;page++) {
            List<JsonObject> records=store.measurements(member,5,cursor); assertEquals(5,records.size());
            for(JsonObject record:records) assertTrue(ids.add(record.get("record_id").getAsString()));
            cursor=EdgeStore.cursor(records.get(4));
        }
        assertTrue(store.measurements(member,5,cursor).isEmpty());
        store.save(new HeartSample("watch-a","s0",now,72,"device"),true);
        assertEquals(15,store.events(0,100).size());
        String payload=(String)sql.query("SELECT payload FROM measurements LIMIT 1").get(0).get("payload");
        assertFalse(payload.contains("heart_rate"));
    }
    static final class JdbcSql implements Sql {
        private final Connection connection;
        JdbcSql(Path path) {
            try { connection = DriverManager.getConnection("jdbc:sqlite:" + path); }
            catch (SQLException e) { throw new IllegalStateException(e); }
        }
        public int execute(String statement, Object... args) {
            try (PreparedStatement query = prepare(statement,args)) { return query.executeUpdate(); }
            catch (SQLException e) { throw new IllegalStateException(e); }
        }
        public List<Map<String,Object>> query(String statement, Object... args) {
            try (PreparedStatement query = prepare(statement,args); ResultSet rows = query.executeQuery()) {
                List<Map<String,Object>> result = new ArrayList<>();
                while (rows.next()) {
                    Map<String,Object> row = new LinkedHashMap<>();
                    for (int i=1; i<=rows.getMetaData().getColumnCount(); i++) row.put(rows.getMetaData().getColumnName(i),rows.getObject(i));
                    result.add(row);
                }
                return result;
            } catch (SQLException e) { throw new IllegalStateException(e); }
        }
        private PreparedStatement prepare(String text,Object... args) throws SQLException {
            PreparedStatement query=connection.prepareStatement(text);
            for(int i=0;i<args.length;i++) query.setObject(i+1,args[i]);
            return query;
        }
        public <T> T transaction(Callable<T> operation) {
            try {
                connection.setAutoCommit(false);
                try { T value=operation.call(); connection.commit(); return value; }
                catch(Exception e) { connection.rollback(); throw e; }
                finally { connection.setAutoCommit(true); }
            } catch(Exception e) { if(e instanceof RuntimeException) throw (RuntimeException)e; throw new IllegalStateException(e); }
        }
        public void close() { try { connection.close(); } catch(SQLException e) { throw new IllegalStateException(e); } }
    }
}
