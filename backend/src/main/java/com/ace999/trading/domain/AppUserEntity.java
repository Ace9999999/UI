package com.ace999.trading.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.Id;
import jakarta.persistence.PrePersist;
import jakarta.persistence.PreUpdate;
import jakarta.persistence.Table;
import java.time.Instant;
import java.util.Locale;
import java.util.UUID;

@Entity
@Table(name = "app_user")
public class AppUserEntity {
    @Id
    private UUID id;

    @Column(nullable = false, unique = true, length = 320)
    private String email;

    @Column(name = "email_normalized", nullable = false, unique = true, length = 320)
    private String emailNormalized;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 24)
    private Enums.UserStatus status;

    @Column(name = "trade_permission", nullable = false)
    private boolean tradePermission;

    @Column(name = "vip_level", nullable = false, length = 16)
    private String vipLevel;

    @Column(name = "password_hash", length = 100)
    private String passwordHash;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    protected AppUserEntity() {}

    public AppUserEntity(UUID id, String email, Enums.UserStatus status, boolean tradePermission, String vipLevel) {
        this.id = id;
        this.email = email;
        this.emailNormalized = normalizeEmail(email);
        this.status = status;
        this.tradePermission = tradePermission;
        this.vipLevel = vipLevel;
        this.createdAt = Instant.now();
    }

    @PrePersist
    @PreUpdate
    private void normalizeIdentifiers() {
        this.emailNormalized = normalizeEmail(this.email);
    }

    private static String normalizeEmail(String value) {
        return value == null ? null : value.trim().toLowerCase(Locale.ROOT);
    }

    public UUID getId() { return id; }
    public String getEmail() { return email; }
    public Enums.UserStatus getStatus() { return status; }
    public void setStatus(Enums.UserStatus status) { this.status = status; }
    public boolean canTrade() { return tradePermission && status == Enums.UserStatus.ACTIVE; }
    public boolean isTradePermission() { return tradePermission; }
    public boolean isTradeEnabled() { return tradePermission; }
    public void setTradePermission(boolean enabled) { this.tradePermission = enabled; }
    public void setTradeEnabled(boolean enabled) { this.tradePermission = enabled; }
    public String getVipLevel() { return vipLevel; }
    public String getVipTierCode() { return vipLevel; }
    public Instant getCreatedAt() { return createdAt; }
    public String getPasswordHash() { return passwordHash; }
    public void setPasswordHash(String hash) { this.passwordHash = hash; }
}
