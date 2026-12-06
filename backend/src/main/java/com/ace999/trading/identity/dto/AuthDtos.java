package com.ace999.trading.identity.dto;

import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.identity.entity.UserPermission;
import com.ace999.trading.identity.entity.UserStatus;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

public final class AuthDtos {
    private AuthDtos() {}

    public record Credentials(
            @NotBlank @Size(min = 3, max = 190) String loginId,
            @NotBlank @Size(min = 12, max = 128) String password) {}

    public record RefreshRequest(@NotBlank String refreshToken) {}

    public record ChangePasswordRequest(
            @NotBlank String currentPassword,
            @NotBlank @Size(min = 12, max = 128) String newPassword) {}

    public record TokenResponse(String accessToken, String refreshToken, long expiresInSeconds,
                                UserProfile user) {}

    public record UserProfile(UUID id, String loginId, UserStatus status, boolean tradeEnabled,
                              String vipTierCode, Instant createdAt) {
        public static UserProfile from(AppUserEntity user) {
            return new UserProfile(user.getId(), user.getEmail(), UserStatus.valueOf(user.getStatus().name()),
                    user.isTradeEnabled(), user.getVipLevel(), user.getCreatedAt());
        }
    }

    public record PermissionView(String code, String grantedBy, Instant grantedAt) {
        public static PermissionView from(UserPermission permission) {
            return new PermissionView(permission.getPermissionCode(), permission.getGrantedBy(), permission.getGrantedAt());
        }
    }

    public record PermissionChange(@Size(max = 40) List<@NotBlank String> grant,
                                   @Size(max = 40) List<@NotBlank String> revoke) {}

    public record PermissionSet(UUID userId, List<String> permissions) {}

    public record UserStatusChange(@NotNull UserStatus status, boolean tradeEnabled,
                                   @Size(max = 500) String reason) {}
}
