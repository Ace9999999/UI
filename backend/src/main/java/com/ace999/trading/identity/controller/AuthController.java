package com.ace999.trading.identity.controller;

import com.ace999.trading.api.ApiResponse;
import com.ace999.trading.identity.dto.AuthDtos;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.identity.service.IdentityService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;
import java.util.List;

@RestController
@RequestMapping("/api/v1")
public class AuthController {
    private final IdentityService identity;
    public AuthController(IdentityService identity) { this.identity = identity; }

    @PostMapping("/auth/register")
    public ApiResponse<AuthDtos.TokenResponse> register(@Valid @RequestBody AuthDtos.Credentials request, HttpServletRequest servletRequest) {
        return ApiResponse.success(identity.register(request));
    }

    @PostMapping("/auth/login")
    public ApiResponse<AuthDtos.TokenResponse> login(@Valid @RequestBody AuthDtos.Credentials request, HttpServletRequest servletRequest) {
        return ApiResponse.success(identity.login(request));
    }

    @PostMapping("/auth/token/refresh")
    public ApiResponse<AuthDtos.TokenResponse> refresh(@Valid @RequestBody AuthDtos.RefreshRequest request, HttpServletRequest servletRequest) {
        return ApiResponse.success(identity.refresh(request.refreshToken()));
    }

    @PostMapping("/auth/logout")
    public ApiResponse<Void> logout(HttpServletRequest servletRequest) {
        identity.logout(bearer(servletRequest));
        return ApiResponse.success(null);
    }

    @PostMapping("/auth/password")
    public ApiResponse<Void> changePassword(@Valid @RequestBody AuthDtos.ChangePasswordRequest request, HttpServletRequest servletRequest) {
        identity.changePassword(AuthContext.requireUserId(servletRequest), request);
        return ApiResponse.success(null);
    }

    @GetMapping("/users/me")
    public ApiResponse<AuthDtos.UserProfile> me(HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, "USER_PROFILE_READ");
        return ApiResponse.success(identity.getProfile(principal.userId()));
    }

    @GetMapping("/users/me/permissions")
    public ApiResponse<List<AuthDtos.PermissionView>> permissions(HttpServletRequest servletRequest) {
        return ApiResponse.success(identity.getPermissions(AuthContext.requireUserId(servletRequest)));
    }

    private static String bearer(HttpServletRequest request) {
        String header = request.getHeader("Authorization");
        return header == null || header.length() < 8 ? "" : header.substring(7).trim();
    }
}
