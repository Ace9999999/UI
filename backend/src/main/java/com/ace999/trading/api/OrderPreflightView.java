package com.ace999.trading.api;

import com.ace999.trading.service.OrderService;

import java.math.BigDecimal;
import java.util.List;

public record OrderPreflightView(
        boolean canSubmit,
        List<String> reasons,
        String dataMode,
        String market,
        String currency,
        String estimatedPrice,
        String estimatedNotional,
        String estimatedFee,
        String requiredReserve,
        String availableBalance,
        String availableQuantity) {

    public OrderPreflightView {
        reasons = List.copyOf(reasons);
    }

    public static OrderPreflightView from(OrderService.PreflightResult result) {
        return new OrderPreflightView(result.canSubmit(), result.reasons(), "DEMO", result.market(),
                result.currency() == null ? null : result.currency().name(), decimal(result.estimatedPrice()),
                decimal(result.estimatedNotional()), decimal(result.estimatedFee()),
                decimal(result.requiredReserve()), decimal(result.availableBalance()), decimal(result.availableQuantity()));
    }

    private static String decimal(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
