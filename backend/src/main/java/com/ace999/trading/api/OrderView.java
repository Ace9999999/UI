package com.ace999.trading.api;

import com.ace999.trading.domain.TradeOrderEntity;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

/** Stable customer-facing order representation; internal idempotency and operator fields are omitted. */
public record OrderView(
        UUID id,
        UUID userId,
        UUID accountId,
        String symbol,
        String market,
        String currency,
        String side,
        String type,
        String status,
        String quantity,
        String filledQuantity,
        String remainingQuantity,
        String limitPrice,
        String reservedAmount,
        Instant createdAt,
        Instant updatedAt) {

    public static OrderView from(TradeOrderEntity order) {
        return new OrderView(order.getId(), order.getUserId(), order.getAccountId(), order.getSymbol(),
                order.getMarket(), order.getCurrency().name(), order.getSide().name(), order.getType().name(),
                order.getStatus().name(), decimal(order.getQuantity()), decimal(order.getFilled()),
                decimal(order.remaining()), decimal(order.getLimitPrice()), decimal(order.getReserved()),
                order.getCreatedAt(), order.getUpdatedAt());
    }

    private static String decimal(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
