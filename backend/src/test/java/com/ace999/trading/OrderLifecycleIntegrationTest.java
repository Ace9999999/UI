package com.ace999.trading;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.PositionEntity;
import com.ace999.trading.domain.TradeOrderEntity;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.LedgerRepository;
import com.ace999.trading.repository.OrderRepository;
import com.ace999.trading.repository.PositionRepository;
import com.ace999.trading.repository.UserRepository;
import com.ace999.trading.service.OrderService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.math.BigDecimal;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

@SpringBootTest
class OrderLifecycleIntegrationTest {
    @Autowired UserRepository users;
    @Autowired AccountRepository accounts;
    @Autowired OrderRepository orders;
    @Autowired PositionRepository positions;
    @Autowired LedgerRepository ledger;
    @Autowired OrderService orderService;

    @Test
    void buyOrderIsIdempotentAndCancelReleasesOnlyUnfilledReserve() {
        Fixture fixture = createFixture(new BigDecimal("1000.00"), Enums.UserStatus.ACTIVE, true);
        UUID operatorId = UUID.randomUUID();
        OrderService.CreateOrder request = request(fixture, Enums.Side.BUY, new BigDecimal("2"),
                new BigDecimal("235.20"), "partial-" + fixture.userId(), operatorId);

        TradeOrderEntity created = orderService.create(request);
        assertEquals(Enums.OrderStatus.APPROVED, created.getStatus());
        assertEquals(created.getId(), orderService.create(request).getId());
        assertEquals(1, orders.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());

        OrderService.CreateOrder conflicting = new OrderService.CreateOrder(fixture.userId(), fixture.accountId(),
                "AAPL", Enums.Side.BUY, Enums.OrderType.LIMIT, new BigDecimal("3"),
                new BigDecimal("235.20"), request.idempotencyKey(), operatorId);
        assertThrows(BusinessException.class, () -> orderService.create(conflicting));

        orderService.fill(created.getId(), new OrderService.FillOrder(new BigDecimal("1"),
                new BigDecimal("235.20"), UUID.randomUUID(), operatorId));
        TradeOrderEntity partial = orders.findById(created.getId()).orElseThrow();
        assertEquals(Enums.OrderStatus.PARTIAL_FILLED, partial.getStatus());
        assertMoney("1", partial.getFilled());
        assertThrows(BusinessException.class, () -> orderService.settle(created.getId(), operatorId));

        orderService.cancel(created.getId(), operatorId);
        AccountEntity finalAccount = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("763.80", finalAccount.getAvailable());
        assertMoney("0", finalAccount.getFrozen());
        PositionEntity position = positions.findByUserIdAndSymbol(fixture.userId(), "AAPL").orElseThrow();
        assertMoney("1", position.getQuantity());
        assertMoney("0", position.getFrozen());
        assertEquals(3, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
        assertEquals(Enums.OrderStatus.CANCELLED, orders.findById(created.getId()).orElseThrow().getStatus());

        assertThrows(BusinessException.class, () -> orderService.cancel(created.getId(), operatorId));
        assertEquals(3, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
    }

    @Test
    void duplicateExecutionAndInvalidFillAreRejectedWithoutChangingOrderOrBalances() {
        Fixture fixture = createFixture(new BigDecimal("10000.00"), Enums.UserStatus.ACTIVE, true);
        UUID operatorId = UUID.randomUUID();
        TradeOrderEntity order = orderService.create(request(fixture, Enums.Side.BUY, new BigDecimal("2"),
                new BigDecimal("1000.00"), "full-" + fixture.userId(), operatorId));

        assertThrows(BusinessException.class, () -> orderService.fill(order.getId(),
                new OrderService.FillOrder(BigDecimal.ONE, new BigDecimal("2100.00"), UUID.randomUUID(), operatorId)));
        assertMoney("0", orders.findById(order.getId()).orElseThrow().getFilled());
        assertMoney("10000.00", accounts.findById(fixture.accountId()).orElseThrow().getTotal());
        assertEquals(1, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());

        UUID executionId = UUID.randomUUID();
        OrderService.FillOrder firstFill = new OrderService.FillOrder(BigDecimal.ONE,
                new BigDecimal("1000.00"), executionId, operatorId);
        orderService.fill(order.getId(), firstFill);
        AccountEntity afterFirstFill = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("7997.00", afterFirstFill.getAvailable());
        assertMoney("1001.50", afterFirstFill.getFrozen());

        assertEquals(order.getId(), orderService.fill(order.getId(), firstFill).getId());
        assertThrows(BusinessException.class, () -> orderService.fill(order.getId(),
                new OrderService.FillOrder(new BigDecimal("1"), new BigDecimal("999.00"), executionId, operatorId)));
        assertThrows(BusinessException.class, () -> orderService.fill(order.getId(),
                new OrderService.FillOrder(new BigDecimal("2"), new BigDecimal("1000.00"),
                        UUID.randomUUID(), operatorId)));

        TradeOrderEntity afterReplay = orders.findById(order.getId()).orElseThrow();
        assertEquals(Enums.OrderStatus.PARTIAL_FILLED, afterReplay.getStatus());
        assertMoney("1", afterReplay.getFilled());
        assertMoney("7997.00", accounts.findById(fixture.accountId()).orElseThrow().getAvailable());
        assertMoney("1001.50", accounts.findById(fixture.accountId()).orElseThrow().getFrozen());
        assertEquals(2, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());

        orderService.fill(order.getId(), new OrderService.FillOrder(BigDecimal.ONE,
                new BigDecimal("1000.00"), UUID.randomUUID(), operatorId));
        assertEquals(Enums.OrderStatus.FILLED, orders.findById(order.getId()).orElseThrow().getStatus());
        orderService.settle(order.getId(), operatorId);

        TradeOrderEntity settled = orders.findById(order.getId()).orElseThrow();
        assertEquals(Enums.OrderStatus.SETTLED, settled.getStatus());
        assertMoney("2", positions.findByUserIdAndSymbol(fixture.userId(), "AAPL").orElseThrow().getQuantity());
        AccountEntity finalAccount = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("7997.00", finalAccount.getAvailable());
        assertMoney("0", finalAccount.getFrozen());
        assertEquals(3, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
    }

    @Test
    void sellOrderFreezesSharesCreditsNetProceedsAndCancelReleasesRemainder() {
        Fixture fixture = createFixture(BigDecimal.ZERO, Enums.UserStatus.ACTIVE, true);
        UUID operatorId = UUID.randomUUID();
        PositionEntity seeded = new PositionEntity(UUID.randomUUID(), fixture.userId(), fixture.accountId(),
                "AAPL", "US", Enums.Currency.USD);
        seeded.buy(new BigDecimal("5"), new BigDecimal("200.00"), BigDecimal.ZERO);
        positions.save(seeded);

        TradeOrderEntity order = orderService.create(request(fixture, Enums.Side.SELL, new BigDecimal("4"),
                new BigDecimal("235.20"), "sell-" + fixture.userId(), operatorId));
        PositionEntity reserved = positions.findByUserIdAndSymbol(fixture.userId(), "AAPL").orElseThrow();
        assertMoney("1", reserved.getAvailable());
        assertMoney("4", reserved.getFrozen());

        orderService.fill(order.getId(), new OrderService.FillOrder(new BigDecimal("2"),
                new BigDecimal("235.00"), UUID.randomUUID(), operatorId));
        AccountEntity credited = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("469.00", credited.getAvailable());
        PositionEntity afterFill = positions.findByUserIdAndSymbol(fixture.userId(), "AAPL").orElseThrow();
        assertMoney("3", afterFill.getQuantity());
        assertMoney("1", afterFill.getAvailable());
        assertMoney("2", afterFill.getFrozen());
        assertMoney("69.00", afterFill.getRealized());

        orderService.cancel(order.getId(), operatorId);
        PositionEntity afterCancel = positions.findByUserIdAndSymbol(fixture.userId(), "AAPL").orElseThrow();
        assertMoney("3", afterCancel.getAvailable());
        assertMoney("0", afterCancel.getFrozen());
        assertMoney("3", afterCancel.getQuantity());
        assertMoney("469.00", accounts.findById(fixture.accountId()).orElseThrow().getAvailable());
        assertEquals(Enums.OrderStatus.CANCELLED, orders.findById(order.getId()).orElseThrow().getStatus());
        assertEquals(1, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
    }

    @Test
    void insufficientFundsOrInactiveUserCannotCreateOrReserveAnOrder() {
        Fixture poor = createFixture(new BigDecimal("100.00"), Enums.UserStatus.ACTIVE, true);
        UUID operatorId = UUID.randomUUID();
        assertThrows(BusinessException.class, () -> orderService.create(request(poor, Enums.Side.BUY,
                BigDecimal.ONE, new BigDecimal("235.20"), "poor-" + poor.userId(), operatorId)));
        assertEquals(0, orders.findByUserIdOrderByCreatedAtDesc(poor.userId()).size());
        assertEquals(0, ledger.findByUserIdOrderByCreatedAtDesc(poor.userId()).size());
        assertMoney("100.00", accounts.findById(poor.accountId()).orElseThrow().getAvailable());

        Fixture frozen = createFixture(new BigDecimal("1000.00"), Enums.UserStatus.FROZEN, true);
        assertThrows(BusinessException.class, () -> orderService.create(request(frozen, Enums.Side.BUY,
                BigDecimal.ONE, new BigDecimal("235.20"), "frozen-" + frozen.userId(), operatorId)));
        assertEquals(0, orders.findByUserIdOrderByCreatedAtDesc(frozen.userId()).size());
        assertEquals(0, ledger.findByUserIdOrderByCreatedAtDesc(frozen.userId()).size());
        assertMoney("1000.00", accounts.findById(frozen.accountId()).orElseThrow().getAvailable());
    }

    @Test
    void minimumFeeIsChargedOnceAcrossManyPartialFills() {
        Fixture fixture = createFixture(new BigDecimal("100.00"), Enums.UserStatus.ACTIVE, true);
        UUID operatorId = UUID.randomUUID();
        TradeOrderEntity order = orderService.create(request(fixture, Enums.Side.BUY, new BigDecimal("2"),
                BigDecimal.ONE, "small-partials-" + fixture.userId(), operatorId));
        orderService.fill(order.getId(), new OrderService.FillOrder(BigDecimal.ONE, BigDecimal.ONE, UUID.randomUUID(), operatorId));
        orderService.fill(order.getId(), new OrderService.FillOrder(BigDecimal.ONE, BigDecimal.ONE, UUID.randomUUID(), operatorId));
        AccountEntity finalAccount = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("97.00", finalAccount.getAvailable());
        assertMoney("0.00", finalAccount.getFrozen());
        assertMoney("97.00", finalAccount.getTotal());
        assertMoney("2.00", positions.findByUserIdAndSymbol(fixture.userId(), "AAPL").orElseThrow().getQuantity());
    }

    private Fixture createFixture(BigDecimal available, Enums.UserStatus status, boolean tradePermission) {
        UUID userId = UUID.randomUUID();
        UUID accountId = UUID.randomUUID();
        users.save(new AppUserEntity(userId, "order-" + userId + "@example.test", status, tradePermission, "VIP_0"));
        accounts.save(new AccountEntity(accountId, userId, Enums.Currency.USD, available));
        return new Fixture(userId, accountId);
    }

    private static OrderService.CreateOrder request(Fixture fixture, Enums.Side side, BigDecimal quantity,
                                                     BigDecimal price, String idempotencyKey, UUID operatorId) {
        return new OrderService.CreateOrder(fixture.userId(), fixture.accountId(), "AAPL", side,
                Enums.OrderType.LIMIT, quantity, price, idempotencyKey, operatorId);
    }

    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }

    private record Fixture(UUID userId, UUID accountId) { }
}
