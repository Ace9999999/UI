package com.ace999.trading.api;

import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.Enums;
import java.time.Instant;
import java.util.UUID;

/** Stable, precision-safe account response for client APIs. */
public record AccountView(
        UUID accountId,
        UUID userId,
        Enums.Currency currency,
        String accountKind,
        String availableBalance,
        String frozenBalance,
        String occupiedBalance,
        String totalBalance,
        Instant updatedAt) {

    public static AccountView from(AccountEntity account) {
        return new AccountView(account.getId(), account.getUserId(), account.getCurrency(),
                account.getAccountKind().name(), decimal(account.getAvailable()), decimal(account.getFrozen()),
                decimal(account.getOccupied()), decimal(account.getTotal()), account.getUpdatedAt());
    }

    private static String decimal(java.math.BigDecimal value) {
        return value.stripTrailingZeros().toPlainString();
    }
}
