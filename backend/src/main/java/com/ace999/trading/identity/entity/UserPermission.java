package com.ace999.trading.identity.entity;

import jakarta.persistence.*;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "user_permission", uniqueConstraints = @UniqueConstraint(name = "uk_user_permission", columnNames = {"user_id", "permission_code"}))
public class UserPermission {
    @Id private UUID id;
    @Column(name = "user_id", nullable = false) private UUID userId;
    @Column(name = "permission_code", nullable = false, length = 80) private String permissionCode;
    @Column(name = "granted_by", length = 128) private String grantedBy;
    @Column(name = "granted_at", nullable = false) private Instant grantedAt;

    protected UserPermission() {}
    public UserPermission(UUID id, UUID userId, String permissionCode, String grantedBy) {
        this.id = id;
        this.userId = userId;
        this.permissionCode = permissionCode;
        this.grantedBy = grantedBy;
        this.grantedAt = Instant.now();
    }
    public UUID getId() { return id; }
    public UUID getUserId() { return userId; }
    public String getPermissionCode() { return permissionCode; }
    public String getGrantedBy() { return grantedBy; }
    public Instant getGrantedAt() { return grantedAt; }
}
