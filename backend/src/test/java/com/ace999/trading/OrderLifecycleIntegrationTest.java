package com.ace999.trading;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.*;
import com.ace999.trading.repository.*;
import com.ace999.trading.service.OrderService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import java.math.BigDecimal;
import java.util.UUID;
import static org.junit.jupiter.api.Assertions.*;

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
        UUID userId = UUID.randomUUID();
        UUID accountId = UUID.randomUUID();
        UUID operatorId = UUID.randomUUID();
        users.save(new AppUserEntity(userId, "order-" + userId + "@example.test", Enums.UserStatus.ACTIVE, true, "VIP_0"));
        accounts.save(new AccountEntity(accountId, userId, Enums.Currency.USD, new BigDecimal("1000.00")));

        OrderService.CreateOrder request = new OrderService.CreateOrder(userId, accountId, "AAPL", Enums.Side.BUY,
                Enums.OrderType.LIMIT, new BigDecimal("2"), new BigDecimal("235.20"), "order-test-" + userId, operatorId);
        TradeOrderEntity created = orderService.create(request);
        assertEquals(Enums.OrderStatus.APPROVED, created.getStatus());
        assertSameOrder(created.getId(), orderService.create(request).getId());
        assertEquals(1, orders.findByUserIdOrderByCreatedAtDesc(userId).size());

        OrderService.CreateOrder conflicting = new OrderService.CreateOrder(userId, accountId, "AAPL", Enums.Side.BUY,
                Enums.OrderType.LIMIT, new BigDecimal("3"), new BigDecimal("235.20"), request.idempotencyKey(), operatorId);
        assertThrows(BusinessException.class, () -> orderService.create(conflicting));

        orderService.fill(created.getId(), new OrderService.FillOrder(new BigDecimal("1"), new BigDecimal("235.20"), UUID.randomUUID(), operatorId));
        assertEquals(Enums.OrderStatus.PARTIAL_FILLED, orders.findById(created.getId()).orElseThrow().getStatus());
        orderService.cancel(created.getId(), operatorId);

        AccountEntity finalAccount = accounts.findById(accountId).orElseThrow();
        assertEquals(0, finalAccount.getFrozen().compareTo(BigDecimal.ZERO));
        assertEquals(0, finalAccount.getAvailable().compareTo(new BigDecimal("763.80")));
        PositionEntity position = positions.findByUserIdAndSymbol(userId, "AAPL").orElseThrow();
        assertEquals(0, position.getQuantity().compareTo(BigDecimal.ONE));
        assertEquals(0, position.getFrozen().compareTo(BigDecimal.ZERO));
        assertEquals(3, ledger.findByUserIdOrderByCreatedAtDesc(userId).size());
        assertEquals(Enums.OrderStatus.CANCELLED, orders.findById(created.getId()).orElseThrow().getStatus());
    }

    private static void assertSameOrder(UUID expected, UUID actual) { assertEquals(expected, actual); }
}
