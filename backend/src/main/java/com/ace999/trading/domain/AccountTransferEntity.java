package com.ace999.trading.domain;

import jakarta.persistence.*;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "account_transfer", uniqueConstraints = @UniqueConstraint(name = "uq_transfer_user_idempotency", columnNames = {"user_id", "idempotency_key"}))
public class AccountTransferEntity {
    @Id private UUID id;
    @Column(name = "user_id", nullable = false) private UUID userId;
    @Column(name = "source_account_id", nullable = false) private UUID sourceAccountId;
    @Column(name = "target_account_id", nullable = false) private UUID targetAccountId;
    @Enumerated(EnumType.STRING) @Column(nullable = false, length = 8) private Enums.Currency currency;
    @Column(nullable = false, precision = 24, scale = 8) private BigDecimal amount;
    @Column(nullable = false, length = 16) private String status;
    @Column(name = "idempotency_key", nullable = false, length = 128) private String idempotencyKey;
    @Column(name = "operator_id") private UUID operatorId;
    @Column(name = "created_at", nullable = false) private Instant createdAt = Instant.now();
    protected AccountTransferEntity() {}
    public AccountTransferEntity(UUID id, UUID userId, UUID sourceAccountId, UUID targetAccountId,
                                 Enums.Currency currency, BigDecimal amount, String idempotencyKey, UUID operatorId) {
        this.id = id; this.userId = userId; this.sourceAccountId = sourceAccountId; this.targetAccountId = targetAccountId;
        this.currency = currency; this.amount = amount; this.idempotencyKey = idempotencyKey; this.operatorId = operatorId;
        this.status = "COMPLETED";
    }
    public UUID getId() { return id; }
    public UUID getUserId() { return userId; }
    public UUID getSourceAccountId() { return sourceAccountId; }
    public UUID getTargetAccountId() { return targetAccountId; }
    public Enums.Currency getCurrency() { return currency; }
    public BigDecimal getAmount() { return amount; }
    public String getStatus() { return status; }
    public String getIdempotencyKey() { return idempotencyKey; }
}
