package com.ace999.trading.identity.controller;

import com.ace999.trading.api.ApiResponse;
import com.ace999.trading.identity.dto.AuthDtos;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.identity.service.IdentityService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/admin/users")
public class AdminUserController {
    private final IdentityService identity;
    public AdminUserController(IdentityService identity) { this.identity = identity; }

    @PatchMapping("/{userId}/status")
    public ApiResponse<AuthDtos.UserProfile> updateStatus(@PathVariable UUID userId,
                                                           @Valid @RequestBody AuthDtos.UserStatusChange change,
                                                           HttpServletRequest request) {
        AuthPrincipal operator = AuthContext.require(request, "USER_STATUS_ADMIN");
        return ApiResponse.success(identity.changeUserStatus(operator.userId(), userId, change));
    }

}
