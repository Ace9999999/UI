package com.ace999.trading.identity.service;

public class IdentityException extends RuntimeException {
    private final int code;
    private final String errorKey;
    private final int httpStatus;

    public IdentityException(int code, String errorKey, String message) {
        this(code, errorKey, message, code >= 40900 && code < 41000 ? 409 : 400);
    }
    public IdentityException(int code, String errorKey, String message, int httpStatus) {
        super(message);
        this.code = code;
        this.errorKey = errorKey;
        this.httpStatus = httpStatus;
    }
    public int getCode() { return code; }
    public String getErrorKey() { return errorKey; }
    public int getHttpStatus() { return httpStatus; }
    public static IdentityException unauthorized() { return new IdentityException(40101, "UNAUTHENTICATED", "authentication required or session expired", 401); }
    public static IdentityException forbidden() { return new IdentityException(40301, "FORBIDDEN", "permission denied", 403); }
    public static IdentityException notFound() { return new IdentityException(40401, "USER_NOT_FOUND", "user not found", 404); }
}
