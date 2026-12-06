package com.ace999.trading.identity.service;

import com.ace999.trading.identity.entity.UserStatus;
import java.util.Set;
import java.util.UUID;

public record AuthPrincipal(UUID userId, UUID sessionId, UserStatus status, boolean tradeEnabled, Set<String> permissions) {
    public boolean has(String permission) { return permissions.contains(permission); }
}
