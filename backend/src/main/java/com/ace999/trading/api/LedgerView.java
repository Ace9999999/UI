package com.ace999.trading.api;

import com.ace999.trading.domain.LedgerEntryEntity;
import com.ace999.trading.domain.Enums;
import java.time.Instant;
import java.util.UUID;

/** Stable ledger response; monetary values are decimal strings to avoid JS precision loss. */
public record LedgerView(
        UUID id,
        UUID userId,
        UUID accountId,
        Enums.Currency currency,
        Enums.LedgerType type,
        Enums.Direction direction,
        String amount,
        String fee,
        String balanceBefore,
        String balanceAfter,
        UUID businessId,
        Instant createdAt) {

    public static LedgerView from(LedgerEntryEntity entry) {
        return new LedgerView(entry.getId(), entry.getUserId(), entry.getAccountId(), entry.getCurrency(),
                entry.getType(), entry.getDirection(), decimal(entry.getAmount()), decimal(entry.getFee()),
                decimal(entry.getBefore()), decimal(entry.getAfter()), entry.getBusinessId(), entry.getCreatedAt());
    }

    private static String decimal(java.math.BigDecimal value) {
        return value.stripTrailingZeros().toPlainString();
    }
}
