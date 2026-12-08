package com.ace999.trading.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import jakarta.persistence.Version;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "payout_withdrawal")
public class PayoutWithdrawalEntity {
    @Id
    private UUID id;

    @Column(name = "user_id", nullable = false)
    private UUID userId;

    @Column(name = "account_id", nullable = false)
    private UUID accountId;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private Enums.Currency currency;

    @Column(nullable = false, precision = 24, scale = 8)
    private BigDecimal amount;

    @Column(nullable = false, precision = 24, scale = 8)
    private BigDecimal fee;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private Enums.WithdrawalStatus status;

    @Column(name = "destination_id", nullable = false)
    private UUID destinationId;

    @Column(name = "idempotency_key", nullable = false)
    private String idempotencyKey;

    @Column(name = "manual_reference", length = 128)
    private String manualReference;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt = Instant.now();

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt = Instant.now();

    @Column(name = "operator_id")
    private UUID operatorId;

    @Version
    private long version;

    protected PayoutWithdrawalEntity() {}

    public PayoutWithdrawalEntity(UUID id, UUID userId, UUID accountId, Enums.Currency currency,
                                  BigDecimal amount, BigDecimal fee, UUID destinationId, String idempotencyKey) {
        this.id = id;
        this.userId = userId;
        this.accountId = accountId;
        this.currency = currency;
        this.amount = amount;
        this.fee = fee;
        this.destinationId = destinationId;
        this.idempotencyKey = idempotencyKey;
        this.status = Enums.WithdrawalStatus.CREATED;
    }

    public void transition(Enums.WithdrawalStatus target, UUID operator, String reference) {
        FundingStateMachine.require(status, target);
        status = target;
        operatorId = operator;
        if (reference != null) manualReference = reference;
        updatedAt = Instant.now();
    }

    public UUID getId() { return id; }
    public UUID getUserId() { return userId; }
    public UUID getAccountId() { return accountId; }
    public Enums.Currency getCurrency() { return currency; }
    public BigDecimal getAmount() { return amount; }
    public BigDecimal getFee() { return fee; }
    public Enums.WithdrawalStatus getStatus() { return status; }
    public UUID getDestinationId() { return destinationId; }
    public String getIdempotencyKey() { return idempotencyKey; }
    public String getManualReference() { return manualReference; }
    public Instant getCreatedAt() { return createdAt; }
    public Instant getUpdatedAt() { return updatedAt; }
    public UUID getOperatorId() { return operatorId; }
}
