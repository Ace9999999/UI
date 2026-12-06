package com.ace999.trading.identity.entity;

import jakarta.persistence.*;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "admin_audit", indexes = @Index(name = "ix_admin_audit_target_time", columnList = "target_type,target_id,created_at"))
public class AdminAudit {
    @Id private UUID id;
    @Column(name = "operator_id", nullable = false, length = 128) private String operatorId;
    @Column(nullable = false, length = 80) private String action;
    @Column(name = "target_type", nullable = false, length = 80) private String targetType;
    @Column(name = "target_id", nullable = false, length = 128) private String targetId;
    @Column(name = "before_json", columnDefinition = "text") private String beforeJson;
    @Column(name = "after_json", columnDefinition = "text") private String afterJson;
    @Column(length = 500) private String reason;
    @Column(name = "created_at", nullable = false) private Instant createdAt;

    protected AdminAudit() {}
}
