package com.ace999.trading.domain;

import jakarta.persistence.*;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity
@Table(name = "trade_execution")
public class TradeExecutionEntity {
    @Id @Column(name = "execution_id") private UUID executionId;
    @Column(name = "order_id", nullable = false) private UUID orderId;
    @Column(name = "user_id", nullable = false) private UUID userId;
    @Column(nullable = false, precision = 24, scale = 8) private BigDecimal quantity;
    @Column(nullable = false, precision = 24, scale = 8) private BigDecimal price;
    @Column(nullable = false, precision = 24, scale = 8) private BigDecimal gross;
    @Column(nullable = false, precision = 24, scale = 8) private BigDecimal fee;
    @Column(name = "created_at", nullable = false) private Instant createdAt = Instant.now();
    protected TradeExecutionEntity() {}
    public TradeExecutionEntity(UUID executionId, UUID orderId, UUID userId, BigDecimal quantity,
                                BigDecimal price, BigDecimal gross, BigDecimal fee) {
        this.executionId = executionId; this.orderId = orderId; this.userId = userId;
        this.quantity = quantity; this.price = price; this.gross = gross; this.fee = fee;
    }
    public UUID getExecutionId() { return executionId; }
    public UUID getOrderId() { return orderId; }
    public UUID getUserId() { return userId; }
    public BigDecimal getQuantity() { return quantity; }
    public BigDecimal getPrice() { return price; }
    public BigDecimal getGross() { return gross; }
    public BigDecimal getFee() { return fee; }
}
