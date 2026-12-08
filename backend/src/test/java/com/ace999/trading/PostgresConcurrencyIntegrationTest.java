package com.ace999.trading;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AccountKind;
import com.ace999.trading.domain.AccountTransferEntity;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.LedgerEntryEntity;
import com.ace999.trading.domain.PaymentDepositEntity;
import com.ace999.trading.domain.TradeOrderEntity;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.AccountTransferRepository;
import com.ace999.trading.repository.LedgerRepository;
import com.ace999.trading.repository.OrderAmendmentRepository;
import com.ace999.trading.repository.OrderRepository;
import com.ace999.trading.repository.PaymentCallbackEventRepository;
import com.ace999.trading.repository.PaymentDepositRepository;
import com.ace999.trading.repository.UserRepository;
import com.ace999.trading.service.AccountTransferService;
import com.ace999.trading.service.OrderService;
import com.ace999.trading.service.PaymentService;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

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
    @Autowired OrderAmendmentRepository amendments;
    @Autowired LedgerRepository ledger;
    @Autowired OrderService orderService;
    @Autowired PaymentService paymentService;
    @Autowired PaymentDepositRepository deposits;
    @Autowired PaymentCallbackEventRepository callbackEvents;
    @Autowired AccountTransferService transferService;
    @Autowired AccountTransferRepository transfers;

    @DynamicPropertySource
    static void postgresDataSource(DynamicPropertyRegistry registry) {
        if (!Boolean.getBoolean("app.postgres.it")) return;
        registry.add("spring.datasource.url", () -> System.getenv().getOrDefault(
                "DB_URL", "jdbc:postgresql://localhost:5432/trading"));
        registry.add("spring.datasource.username", () -> System.getenv().getOrDefault("DB_USER", "trading"));
        registry.add("spring.datasource.password", () -> System.getenv().getOrDefault("DB_PASSWORD", "trading"));
        registry.add("spring.datasource.driver-class-name", () -> "org.postgresql.Driver");
    }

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
            assertMoney("0", entry.getBefore().subtract(entry.getAfter()));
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

    @Test
    void concurrentReplayOfOneLimitAmendmentAdjustsReserveAndLedgerExactlyOnce() throws Exception {
        Fixture fixture = createFixture(new BigDecimal("1000.00"));
        TradeOrderEntity order = orderService.create(request(fixture, "pg-amend-order-" + fixture.userId()));
        String amendmentKey = "pg-amend-key-" + fixture.userId();
        CountDownLatch ready = new CountDownLatch(WORKERS);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(WORKERS);
        List<Future<String>> results = new ArrayList<>();
        try {
            for (int i = 0; i < WORKERS; i++) results.add(pool.submit(() -> {
                ready.countDown();
                if (!start.await(20, TimeUnit.SECONDS)) throw new IllegalStateException("改单并发起跑闸门超时");
                return orderService.modifyLimit(fixture.userId(), order.getId(), new BigDecimal("200"),
                        UUID.randomUUID(), amendmentKey).getLimitPrice().stripTrailingZeros().toPlainString();
            }));
            assertTrue(ready.await(20, TimeUnit.SECONDS), "改单工作线程未全部就绪");
            start.countDown();
            for (Future<String> result : results) assertEquals("200", result.get(60, TimeUnit.SECONDS));
        } finally {
            start.countDown(); pool.shutdownNow();
            assertTrue(pool.awaitTermination(20, TimeUnit.SECONDS), "改单并发线程未按时结束");
        }
        AccountEntity account = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("799.00", account.getAvailable());
        assertMoney("201.00", account.getFrozen());
        assertEquals(2, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
        assertTrue(amendments.findByUserIdAndIdempotencyKey(fixture.userId(), amendmentKey).isPresent());
    }

    @Test
    void concurrentReplayOfOnePaymentEventCreditsPostgresAccountExactlyOnce() throws Exception {
        FundingFixture fixture = createFundingFixture(new BigDecimal("5.00"), BigDecimal.ZERO);
        PaymentDepositEntity deposit = paymentService.createDeposit(new PaymentService.CreateDeposit(fixture.userId(),
                fixture.mainAccountId(), new BigDecimal("75.00"), "pg-deposit-" + fixture.userId(), null));
        PaymentService.PaymentCallback callback = new PaymentService.PaymentCallback("pg-event-" + deposit.getId(),
                deposit.getId(), new BigDecimal("75.00"), Enums.Currency.USD, true, "pg-provider-ref");
        CountDownLatch ready = new CountDownLatch(WORKERS);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(WORKERS);
        List<Future<UUID>> results = new ArrayList<>();
        try {
            for (int i = 0; i < WORKERS; i++) results.add(pool.submit(() -> {
                ready.countDown();
                if (!start.await(20, TimeUnit.SECONDS)) throw new IllegalStateException("支付并发起跑闸门超时");
                return paymentService.handleCallback(callback).getId();
            }));
            assertTrue(ready.await(20, TimeUnit.SECONDS), "支付工作线程未全部就绪");
            start.countDown();
            for (Future<UUID> result : results) assertEquals(deposit.getId(), result.get(60, TimeUnit.SECONDS));
        } finally {
            start.countDown(); pool.shutdownNow();
            assertTrue(pool.awaitTermination(20, TimeUnit.SECONDS), "支付并发线程未按时结束");
        }
        assertMoney("80.00", accounts.findById(fixture.mainAccountId()).orElseThrow().getTotal());
        assertEquals(1, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
        assertEquals(1, callbackEvents.countByDepositId(deposit.getId()));
    }

    @Test
    void simultaneousOppositeDirectionTransfersUseDeterministicPostgresLockOrder() throws Exception {
        FundingFixture fixture = createFundingFixture(new BigDecimal("1000.00"), new BigDecimal("1000.00"));
        CountDownLatch ready = new CountDownLatch(WORKERS);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(WORKERS);
        List<Future<AccountTransferEntity>> results = new ArrayList<>();
        try {
            for (int i = 0; i < WORKERS; i++) {
                final boolean mainToTrading = i % 2 == 0;
                final int sequence = i;
                results.add(pool.submit(() -> {
                    ready.countDown();
                    if (!start.await(20, TimeUnit.SECONDS)) throw new IllegalStateException("划转并发起跑闸门超时");
                    UUID source = mainToTrading ? fixture.mainAccountId() : fixture.tradingAccountId();
                    UUID target = mainToTrading ? fixture.tradingAccountId() : fixture.mainAccountId();
                    return transferService.transfer(new AccountTransferService.Transfer(fixture.userId(), source, target,
                            new BigDecimal("10.00"), "pg-transfer-" + sequence, null));
                }));
            }
            assertTrue(ready.await(20, TimeUnit.SECONDS), "划转工作线程未全部就绪");
            start.countDown();
            for (Future<AccountTransferEntity> result : results) assertEquals("COMPLETED", result.get(60, TimeUnit.SECONDS).getStatus());
        } finally {
            start.countDown(); pool.shutdownNow();
            assertTrue(pool.awaitTermination(20, TimeUnit.SECONDS), "划转并发线程未按时结束");
        }
        assertMoney("1000.00", accounts.findById(fixture.mainAccountId()).orElseThrow().getAvailable());
        assertMoney("1000.00", accounts.findById(fixture.tradingAccountId()).orElseThrow().getAvailable());
        assertEquals(WORKERS, transfers.countByUserId(fixture.userId()));
        assertEquals(WORKERS * 3, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
    }

    @Test
    void concurrentReplayOfOneTransferIdempotencyKeyCreatesOneTransferAndTwoSidedLedger() throws Exception {
        FundingFixture fixture = createFundingFixture(new BigDecimal("1000.00"), BigDecimal.ZERO);
        AccountTransferService.Transfer request = new AccountTransferService.Transfer(fixture.userId(),
                fixture.mainAccountId(), fixture.tradingAccountId(), new BigDecimal("100.00"),
                "pg-transfer-replay-" + fixture.userId(), null);
        CountDownLatch ready = new CountDownLatch(WORKERS);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(WORKERS);
        List<Future<UUID>> results = new ArrayList<>();
        try {
            for (int i = 0; i < WORKERS; i++) results.add(pool.submit(() -> {
                ready.countDown();
                if (!start.await(20, TimeUnit.SECONDS)) throw new IllegalStateException("划转幂等起跑闸门超时");
                return transferService.transfer(request).getId();
            }));
            assertTrue(ready.await(20, TimeUnit.SECONDS), "划转幂等线程未全部就绪");
            start.countDown();
            UUID id = results.get(0).get(60, TimeUnit.SECONDS);
            for (Future<UUID> result : results) assertEquals(id, result.get(60, TimeUnit.SECONDS));
        } finally {
            start.countDown(); pool.shutdownNow();
            assertTrue(pool.awaitTermination(20, TimeUnit.SECONDS), "划转幂等线程未按时结束");
        }
        assertMoney("900.00", accounts.findById(fixture.mainAccountId()).orElseThrow().getAvailable());
        assertMoney("100.00", accounts.findById(fixture.tradingAccountId()).orElseThrow().getAvailable());
        assertEquals(1, transfers.countByUserId(fixture.userId()));
        assertEquals(3, ledger.findByUserIdOrderByCreatedAtDesc(fixture.userId()).size());
    }

    private Fixture createFixture(BigDecimal openingBalance) {
        UUID userId = UUID.randomUUID();
        UUID accountId = UUID.randomUUID();
        users.save(new AppUserEntity(userId, "pg-" + userId + "@example.test", Enums.UserStatus.ACTIVE,
                true, "VIP_0"));
        accounts.save(new AccountEntity(accountId, userId, Enums.Currency.USD, openingBalance));
        return new Fixture(userId, accountId);
    }

    private FundingFixture createFundingFixture(BigDecimal mainBalance, BigDecimal tradingBalance) {
        UUID userId = UUID.randomUUID();
        UUID mainId = UUID.randomUUID();
        UUID tradingId = UUID.randomUUID();
        users.save(new AppUserEntity(userId, "pg-funding-" + userId + "@example.test", Enums.UserStatus.ACTIVE, true, "VIP_0"));
        accounts.save(new AccountEntity(mainId, userId, Enums.Currency.USD, AccountKind.MAIN, mainBalance));
        accounts.save(new AccountEntity(tradingId, userId, Enums.Currency.USD, AccountKind.TRADING, tradingBalance));
        return new FundingFixture(userId, mainId, tradingId);
    }

    private static OrderService.CreateOrder request(Fixture fixture, String idempotencyKey) {
        return new OrderService.CreateOrder(fixture.userId(), fixture.accountId(), "AAPL", Enums.Side.BUY,
                Enums.OrderType.LIMIT, BigDecimal.ONE, new BigDecimal("235.20"), idempotencyKey, UUID.randomUUID());
    }

    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }

    private record Fixture(UUID userId, UUID accountId) { }
    private record FundingFixture(UUID userId, UUID mainAccountId, UUID tradingAccountId) { }
}
