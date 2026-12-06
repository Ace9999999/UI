package com.ace999.trading.domain;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class PositionEntityTest {
    @Test
    void buyFreezeUnfreezeAndSellMaintainQuantitiesAndProfit() {
        PositionEntity position = new PositionEntity(UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(),
                "AAPL", "US", Enums.Currency.USD);
        position.buy(new BigDecimal("10"), new BigDecimal("10.00"), new BigDecimal("10.00"));

        assertMoney("11.00", position.getAveragePrice());
        assertMoney("10", position.getQuantity());
        assertMoney("10", position.getAvailable());
        assertMoney("-10.00", position.getUnrealized());

        position.freeze(new BigDecimal("4"));
        position.unfreeze(new BigDecimal("1"));
        position.sellFrozen(new BigDecimal("2"), new BigDecimal("12.00"), new BigDecimal("1.00"));

        assertMoney("8", position.getQuantity());
        assertMoney("7", position.getAvailable());
        assertMoney("1", position.getFrozen());
        assertMoney("1.00", position.getRealized());
        assertMoney("96.00", position.getMarketValue());
        assertMoney("8.00", position.getUnrealized());
    }

    @Test
    void weightedAverageIncludesFeesAndCannotFreezeOrSellMoreThanAvailable() {
        PositionEntity position = new PositionEntity(UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(),
                "AAPL", "US", Enums.Currency.USD);
        position.buy(new BigDecimal("2"), new BigDecimal("10.00"), new BigDecimal("2.00"));
        position.buy(new BigDecimal("1"), new BigDecimal("13.00"), new BigDecimal("1.00"));

        // (2 * 10 + 2 fee + 1 * 13 + 1 fee) / 3 = 12.00
        assertMoney("12.00", position.getAveragePrice());
        assertMoney("3", position.getQuantity());

        position.freeze(new BigDecimal("2"));
        assertThrows(IllegalStateException.class, () -> position.freeze(new BigDecimal("2")));
        assertThrows(IllegalStateException.class,
                () -> position.sellFrozen(new BigDecimal("3"), new BigDecimal("14.00"), BigDecimal.ZERO));

        position.unfreeze(new BigDecimal("2"));
        assertMoney("3", position.getAvailable());
        assertMoney("0", position.getFrozen());
    }

    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }
}
