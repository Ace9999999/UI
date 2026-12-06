package com.ace999.trading.api;

public class BusinessException extends RuntimeException {
    private final int code;
    public BusinessException(int code, String message) { super(message); this.code = code; }
    public int getCode() { return code; }
    public static BusinessException notFound(String message) { return new BusinessException(40401, message); }
    public static BusinessException conflict(String message) { return new BusinessException(40901, message); }
    public static BusinessException invalid(String message) { return new BusinessException(40001, message); }
}
