package com.familyhealth.edge.core;
public final class ApiError extends IllegalArgumentException {
    public final int status;
    public final String code;
    public ApiError(int status,String code) { super(code); this.status=status; this.code=code; }
}
