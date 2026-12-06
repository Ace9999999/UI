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
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/admin/users/{userId}/permissions")
public class AdminPermissionController {
    private final IdentityService identity;
    public AdminPermissionController(IdentityService identity) { this.identity = identity; }

    @GetMapping
    public ApiResponse<List<AuthDtos.PermissionView>> get(@PathVariable UUID userId, HttpServletRequest request) {
        AuthContext.require(request, "USER_PERMISSION_ADMIN");
        return ApiResponse.success(identity.getPermissions(userId));
    }

    @PutMapping
    public ApiResponse<AuthDtos.PermissionSet> update(@PathVariable UUID userId,
                                                       @Valid @RequestBody AuthDtos.PermissionChange change,
                                                       HttpServletRequest request) {
        AuthPrincipal operator = AuthContext.require(request, "USER_PERMISSION_ADMIN");
        return ApiResponse.success(identity.changePermissions(operator.userId(), userId, change));
    }

}
