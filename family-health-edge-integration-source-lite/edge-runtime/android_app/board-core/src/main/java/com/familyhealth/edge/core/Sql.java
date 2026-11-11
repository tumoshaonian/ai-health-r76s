package com.familyhealth.edge.core;

import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;

public interface Sql extends AutoCloseable {
    int execute(String statement, Object... args);
    List<Map<String,Object>> query(String statement, Object... args);
    <T> T transaction(Callable<T> operation);
    void close();
}
