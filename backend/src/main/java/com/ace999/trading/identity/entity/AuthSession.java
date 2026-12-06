package com.ace999.trading.identity.entity;

import jakarta.persistence.*;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "auth_session", indexes = {
        @Index(name = "ix_auth_session_access_hash", columnList = "access_token_hash", unique = true),
        @Index(name = "ix_auth_session_refresh_hash", columnList = "refresh_token_hash", unique = true)
})
public class AuthSession {
    @Id private UUID id;
    @Column(name = "user_id", nullable = false) private UUID userId;
    @Column(name = "access_token_hash", nullable = false, unique = true, length = 64) private String accessTokenHash;
    @Column(name = "refresh_token_hash", nullable = false, unique = true, length = 64) private String refreshTokenHash;
    @Column(name = "access_expires_at", nullable = false) private Instant accessExpiresAt;
    @Column(name = "refresh_expires_at", nullable = false) private Instant refreshExpiresAt;
    @Column(name = "revoked", nullable = false) private boolean revoked;
    @Column(name = "created_at", nullable = false) private Instant createdAt;
    @Column(name = "updated_at", nullable = false) private Instant updatedAt;

    protected AuthSession() {}

    public AuthSession(UUID id, UUID userId, String accessTokenHash, String refreshTokenHash,
                       Instant accessExpiresAt, Instant refreshExpiresAt) {
        this.id = id;
        this.userId = userId;
        this.accessTokenHash = accessTokenHash;
        this.refreshTokenHash = refreshTokenHash;
        this.accessExpiresAt = accessExpiresAt;
        this.refreshExpiresAt = refreshExpiresAt;
        this.createdAt = Instant.now();
        this.updatedAt = this.createdAt;
        this.revoked = false;
    }

    public void rotate(String accessHash, String refreshHash, Instant accessExpiry, Instant refreshExpiry) {
        this.accessTokenHash = accessHash;
        this.refreshTokenHash = refreshHash;
        this.accessExpiresAt = accessExpiry;
        this.refreshExpiresAt = refreshExpiry;
        this.updatedAt = Instant.now();
    }

    public void revoke() { this.revoked = true; this.updatedAt = Instant.now(); }
    public UUID getId() { return id; }
    public UUID getUserId() { return userId; }
    public String getAccessTokenHash() { return accessTokenHash; }
    public String getRefreshTokenHash() { return refreshTokenHash; }
    public Instant getAccessExpiresAt() { return accessExpiresAt; }
    public Instant getRefreshExpiresAt() { return refreshExpiresAt; }
    public boolean isRevoked() { return revoked; }
}
