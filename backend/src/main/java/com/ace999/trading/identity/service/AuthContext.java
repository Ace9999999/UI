package com.ace999.trading.identity.service;

import jakarta.servlet.http.HttpServletRequest;
import java.util.UUID;

public final class AuthContext {
    private AuthContext() {}

    public static AuthPrincipal principal(HttpServletRequest request) {
        Object value = request.getAttribute(BearerAuthenticationFilter.PRINCIPAL_ATTRIBUTE);
        if (!(value instanceof AuthPrincipal principal)) throw IdentityException.unauthorized();
        return principal;
    }

    public static UUID requireUserId(HttpServletRequest request) { return principal(request).userId(); }

    public static AuthPrincipal require(HttpServletRequest request, String permission) {
        AuthPrincipal principal = principal(request);
        if (!principal.has(permission)) throw IdentityException.forbidden();
        return principal;
    }
}
