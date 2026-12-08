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
@Table(name = "payment_deposit")
public class PaymentDepositEntity {
    @Id private UUID id;
    @Column(name = "user_id", nullable = false) private UUID userId;
    @Column(name = "account_id", nullable = false) private UUID accountId;
    @Enumerated(EnumType.STRING) @Column(nullable = false, length = 8) private Enums.Currency currency;
    @Column(nullable = false, precision = 24, scale = 8) private BigDecimal amount;
    @Enumerated(EnumType.STRING) @Column(nullable = false, length = 24) private Enums.DepositStatus status;
    @Column(name = "provider_ref", length = 128) private String providerRef;
    @Column(name = "manual_reference", length = 128) private String manualReference;
    @Column(name = "idempotency_key", nullable = false, unique = true, length = 128) private String idempotencyKey;
    @Column(name = "created_at", nullable = false) private Instant createdAt = Instant.now();
    @Column(name = "updated_at", nullable = false) private Instant updatedAt = Instant.now();
    @Column(name = "operator_id") private UUID operatorId;
    @Version private long version;

    protected PaymentDepositEntity() {}
    public PaymentDepositEntity(UUID id, UUID userId, UUID accountId, Enums.Currency currency,
                                BigDecimal amount, String idempotencyKey, UUID operatorId) {
        this.id = id; this.userId = userId; this.accountId = accountId; this.currency = currency;
        this.amount = amount; this.idempotencyKey = idempotencyKey; this.operatorId = operatorId;
        this.status = Enums.DepositStatus.WAITING_PAYMENT;
    }
    public void complete(String providerRef) {
        if (status != Enums.DepositStatus.WAITING_PAYMENT && status != Enums.DepositStatus.PAYMENT_RECEIVED)
            throw new IllegalStateException("充值记录当前状态不可入账");
        this.providerRef = providerRef; this.status = Enums.DepositStatus.COMPLETED; this.updatedAt = Instant.now();
    }
    public void receive(String manualReference) {
        FundingStateMachine.require(status, Enums.DepositStatus.PAYMENT_RECEIVED);
        this.manualReference = manualReference; this.status = Enums.DepositStatus.PAYMENT_RECEIVED;
        FundingStateMachine.require(status, Enums.DepositStatus.PENDING_REVIEW);
        this.status = Enums.DepositStatus.PENDING_REVIEW; this.updatedAt = Instant.now();
    }
    public void approve() {
        FundingStateMachine.require(status, Enums.DepositStatus.APPROVED);
        this.status = Enums.DepositStatus.APPROVED; this.updatedAt = Instant.now();
    }
    public void settle() {
        FundingStateMachine.require(status, Enums.DepositStatus.COMPLETED);
        this.status = Enums.DepositStatus.COMPLETED; this.updatedAt = Instant.now();
    }
    public void rejectManual(String manualReference) {
        FundingStateMachine.require(status, Enums.DepositStatus.REJECTED);
        this.manualReference = manualReference; this.status = Enums.DepositStatus.REJECTED; this.updatedAt = Instant.now();
    }
    public void reject(String providerRef) {
        if (status != Enums.DepositStatus.WAITING_PAYMENT && status != Enums.DepositStatus.PAYMENT_RECEIVED)
            throw new IllegalStateException("充值记录当前状态不可拒绝");
        this.providerRef = providerRef; this.status = Enums.DepositStatus.REJECTED; this.updatedAt = Instant.now();
    }
    public UUID getId() { return id; }
    public UUID getUserId() { return userId; }
    public UUID getAccountId() { return accountId; }
    public Enums.Currency getCurrency() { return currency; }
    public BigDecimal getAmount() { return amount; }
    public Enums.DepositStatus getStatus() { return status; }
    public String getProviderRef() { return providerRef; }
    public String getManualReference() { return manualReference; }
    public String getIdempotencyKey() { return idempotencyKey; }
}
