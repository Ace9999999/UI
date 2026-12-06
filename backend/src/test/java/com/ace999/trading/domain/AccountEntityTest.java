package com.ace999.trading.domain;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class AccountEntityTest {
    @Test
    void freezeUnfreezeDebitAndCreditPreserveExpectedBalanceInvariants() {
        AccountEntity account = new AccountEntity(UUID.randomUUID(), UUID.randomUUID(), Enums.Currency.USD,
                new BigDecimal("100.00"));

        account.freeze(new BigDecimal("30.00"));
        assertMoney("70.00", account.getAvailable());
        assertMoney("30.00", account.getFrozen());
        assertMoney("100.00", account.getTotal());

        account.unfreeze(new BigDecimal("10.00"));
        assertMoney("80.00", account.getAvailable());
        assertMoney("20.00", account.getFrozen());
        assertMoney("100.00", account.getTotal());

        account.debitFrozen(new BigDecimal("5.00"));
        account.credit(new BigDecimal("2.00"));
        assertMoney("82.00", account.getAvailable());
        assertMoney("15.00", account.getFrozen());
        assertMoney("97.00", account.getTotal());
    }

    @Test
    void rejectsNonPositiveAndInsufficientBalanceOperationsWithoutMutation() {
        AccountEntity account = new AccountEntity(UUID.randomUUID(), UUID.randomUUID(), Enums.Currency.MXN,
                new BigDecimal("100.00"));
        account.freeze(new BigDecimal("20.00"));

        assertThrows(IllegalArgumentException.class, () -> account.freeze(BigDecimal.ZERO));
        assertThrows(IllegalArgumentException.class, () -> account.credit(new BigDecimal("-1.00")));
        assertThrows(IllegalStateException.class, () -> account.freeze(new BigDecimal("81.00")));
        assertThrows(IllegalStateException.class, () -> account.unfreeze(new BigDecimal("21.00")));
        assertThrows(IllegalStateException.class, () -> account.debitFrozen(new BigDecimal("21.00")));

        assertMoney("80.00", account.getAvailable());
        assertMoney("20.00", account.getFrozen());
        assertMoney("100.00", account.getTotal());
    }

    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }
}
