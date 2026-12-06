package com.ace999.trading;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.LedgerEntryEntity;
import com.ace999.trading.domain.TradeOrderEntity;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.LedgerRepository;
import com.ace999.trading.repository.OrderRepository;
import com.ace999.trading.repository.UserRepository;
import com.ace999.trading.service.OrderService;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

@SpringBootTest
@EnabledIfSystemProperty(named = "app.postgres.it", matches = "true")
class PostgresConcurrencyIntegrationTest {
    private static final BigDecimal ORDER_RESERVE = new BigDecimal("236.20");
    private static final int WORKERS = 24;

    @Autowired UserRepository users;
    @Autowired AccountRepository accounts;
    @Autowired OrderRepository orders;
    @Autowired LedgerRepository ledger;
    @Autowired OrderService orderService;

    @Test
    void concurrentOrdersCannotOverReserveTheSamePostgresAccount() throws Exception {
        int attempts = 48;
        int affordableOrders = 12;
        BigDecimal openingBalance = ORDER_RESERVE.multiply(BigDecimal.valueOf(affordableOrders));
        Fixture fixture = createFixture(openingBalance);
        CountDownLatch ready = new CountDownLatch(WORKERS);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(WORKERS);
        List<Future<Boolean>> results = new ArrayList<>();

        try {
            for (int i = 0; i < attempts; i++) {
                int sequence = i;
                results.add(pool.submit(() -> {
                    ready.countDown();
                    if (!start.await(20, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("并发起跑闸门超时");
                    }
                    try {
                        orderService.create(request(fixture, "pg-load-" + sequence));
                        return true;
                    } catch (BusinessException ex) {
                        if (ex.getCode() == 40001) return false;
                        throw ex;
                    }
                }));
            }

            assertTrue(ready.await(20, TimeUnit.SECONDS), "工作线程未全部就绪");
            start.countDown();
            int created = 0;
            for (Future<Boolean> result : results) {
                if (result.get(60, TimeUnit.SECONDS)) created++;
            }
            assertEquals(affordableOrders, created, "只允许足额可负担的订单成功冻结资金");
        } finally {
            start.countDown();
            pool.shutdownNow();
            assertTrue(pool.awaitTermination(20, TimeUnit.SECONDS), "并发线程未按时结束");
        }

        AccountEntity account = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("0", account.getAvailable());
        assertMoney(openingBalance.toPlainString(), account.getFrozen());
        assertMoney(openingBalance.toPlainString(), account.getTotal());

        List<TradeOrderEntity> createdOrders = orders.findByUserIdOrderByCreatedAtDesc(fixture.userId());
        List<LedgerEntryEntity> entries = ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId());
        assertEquals(affordableOrders, createdOrders.size());
        assertEquals(affordableOrders, entries.size());
        BigDecimal ledgerTotal = entries.stream().map(LedgerEntryEntity::getAmount)
                .reduce(BigDecimal.ZERO, BigDecimal::add);
        assertMoney(openingBalance.toPlainString(), ledgerTotal);
        for (LedgerEntryEntity entry : entries) {
            assertEquals(Enums.LedgerType.ORDER_FREEZE, entry.getType());
            assertEquals(Enums.Direction.HOLD, entry.getDirection());
            assertMoney("236.20", entry.getAmount());
            assertMoney("236.20", entry.getBefore().subtract(entry.getAfter()));
        }
        assertTrue(createdOrders.stream().allMatch(order -> order.getStatus() == Enums.OrderStatus.APPROVED));
    }

    @Test
    void concurrentReplayOfOneIdempotencyKeyConvergesToOneOrderAndOneFreeze() throws Exception {
        Fixture fixture = createFixture(new BigDecimal("1000.00"));
        String key = "pg-idempotency-" + fixture.userId();
        OrderService.CreateOrder request = request(fixture, key);
        CountDownLatch ready = new CountDownLatch(WORKERS);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(WORKERS);
        List<Future<UUID>> results = new ArrayList<>();

        try {
            for (int i = 0; i < WORKERS; i++) {
                results.add(pool.submit(() -> {
                    ready.countDown();
                    if (!start.await(20, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("并发起跑闸门超时");
                    }
                    return orderService.create(request).getId();
                }));
            }

            assertTrue(ready.await(20, TimeUnit.SECONDS), "工作线程未全部就绪");
            start.countDown();
            UUID first = results.get(0).get(60, TimeUnit.SECONDS);
            for (Future<UUID> result : results) {
                assertEquals(first, result.get(60, TimeUnit.SECONDS), "相同幂等键必须返回同一订单");
            }
        } finally {
            start.countDown();
            pool.shutdownNow();
            assertTrue(pool.awaitTermination(20, TimeUnit.SECONDS), "并发线程未按时结束");
        }

        AccountEntity account = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("763.80", account.getAvailable());
        assertMoney("236.20", account.getFrozen());
        assertEquals(1, orders.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
        assertEquals(1, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
    }

    private Fixture createFixture(BigDecimal openingBalance) {
        UUID userId = UUID.randomUUID();
        UUID accountId = UUID.randomUUID();
        users.save(new AppUserEntity(userId, "pg-" + userId + "@example.test", Enums.UserStatus.ACTIVE,
                true, "VIP_0"));
        accounts.save(new AccountEntity(accountId, userId, Enums.Currency.USD, openingBalance));
        return new Fixture(userId, accountId);
    }

    private static OrderService.CreateOrder request(Fixture fixture, String idempotencyKey) {
        return new OrderService.CreateOrder(fixture.userId(), fixture.accountId(), "AAPL", Enums.Side.BUY,
                Enums.OrderType.LIMIT, BigDecimal.ONE, new BigDecimal("235.20"), idempotencyKey, UUID.randomUUID());
    }

    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }

    private record Fixture(UUID userId, UUID accountId) { }
}
