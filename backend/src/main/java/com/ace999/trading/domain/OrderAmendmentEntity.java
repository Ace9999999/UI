package com.ace999.trading.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import jakarta.persistence.UniqueConstraint;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "order_amendment", uniqueConstraints = @UniqueConstraint(
        name = "uq_order_amendment_user_key", columnNames = {"user_id", "idempotency_key"}))
public class OrderAmendmentEntity {
    @Id
    private UUID id;
    @Column(name = "user_id", nullable = false)
    private UUID userId;
    @Column(name = "order_id", nullable = false)
    private UUID orderId;
    @Column(name = "idempotency_key", nullable = false, length = 128)
    private String idempotencyKey;
    @Column(name = "previous_limit_price", nullable = false, precision = 24, scale = 8)
    private BigDecimal previousLimitPrice;
    @Column(name = "new_limit_price", nullable = false, precision = 24, scale = 8)
    private BigDecimal newLimitPrice;
    @Column(name = "reserve_before", nullable = false, precision = 24, scale = 8)
    private BigDecimal reserveBefore;
    @Column(name = "reserve_after", nullable = false, precision = 24, scale = 8)
    private BigDecimal reserveAfter;
    @Column(name = "created_at", nullable = false)
    private Instant createdAt = Instant.now();

    protected OrderAmendmentEntity() {}

    public OrderAmendmentEntity(UUID id, UUID userId, UUID orderId, String idempotencyKey,
                                BigDecimal previousLimitPrice, BigDecimal newLimitPrice,
                                BigDecimal reserveBefore, BigDecimal reserveAfter) {
        this.id = id;
        this.userId = userId;
        this.orderId = orderId;
        this.idempotencyKey = idempotencyKey;
        this.previousLimitPrice = previousLimitPrice;
        this.newLimitPrice = newLimitPrice;
        this.reserveBefore = reserveBefore;
        this.reserveAfter = reserveAfter;
    }

    public UUID getId() { return id; }
    public UUID getUserId() { return userId; }
    public UUID getOrderId() { return orderId; }
    public String getIdempotencyKey() { return idempotencyKey; }
    public BigDecimal getPreviousLimitPrice() { return previousLimitPrice; }
    public BigDecimal getNewLimitPrice() { return newLimitPrice; }
    public BigDecimal getReserveBefore() { return reserveBefore; }
    public BigDecimal getReserveAfter() { return reserveAfter; }
    public Instant getCreatedAt() { return createdAt; }
}
