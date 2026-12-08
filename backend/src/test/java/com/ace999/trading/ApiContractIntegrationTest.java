package com.ace999.trading;

import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AccountKind;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.LedgerEntryEntity;
import com.ace999.trading.identity.entity.UserPermission;
import com.ace999.trading.identity.repository.UserPermissionRepository;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.LedgerRepository;
import com.ace999.trading.repository.UserRepository;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import java.math.BigDecimal;
import java.util.Map;
import java.util.UUID;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
class ApiContractIntegrationTest {
    @Autowired MockMvc mockMvc;
    @Autowired ObjectMapper mapper;
    @Autowired UserRepository users;
    @Autowired AccountRepository accounts;
    @Autowired LedgerRepository ledger;
    @Autowired UserPermissionRepository permissions;

    @Test
    void accountReadReturnsTheStandardSuccessEnvelope() throws Exception {
        Fixture fixture = createFixture(new BigDecimal("1000.00"));
        mockMvc.perform(get("/api/v1/accounts/{id}", fixture.accountId())
                        .header("Authorization", "Bearer " + fixture.accessToken()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(0))
                .andExpect(jsonPath("$.message").value("success"))
                .andExpect(jsonPath("$.data.id").value(fixture.accountId().toString()))
                .andExpect(jsonPath("$.data.currency").value("USD"))
                .andExpect(jsonPath("$.requestId").isNotEmpty());
    }

    @Test
    void selfAccountAndLedgerEndpointsReturnStablePrecisionSafeViews() throws Exception {
        Fixture fixture = createFixture(new BigDecimal("1000.00"));
        UUID businessId = UUID.randomUUID();
        ledger.saveAndFlush(new LedgerEntryEntity(UUID.randomUUID(), fixture.userId(), fixture.accountId(),
                Enums.Currency.USD, Enums.LedgerType.DEPOSIT, Enums.Direction.IN,
                new BigDecimal("12.34000000"), BigDecimal.ZERO, BigDecimal.ZERO,
                new BigDecimal("12.34000000"), businessId, "DEPOSIT", "COMPLETED", fixture.userId()));

        mockMvc.perform(get("/api/v1/accounts/me")
                        .header("Authorization", "Bearer " + fixture.accessToken()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data[0].accountId").value(fixture.accountId().toString()))
                .andExpect(jsonPath("$.data[0].accountKind").value("GENERAL"))
                .andExpect(jsonPath("$.data[0].availableBalance").value("1000"))
                .andExpect(jsonPath("$.data[0].totalBalance").value("1000"));

        mockMvc.perform(get("/api/v1/users/me/ledger?page=0&size=1")
                        .header("Authorization", "Bearer " + fixture.accessToken()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.page").value(0))
                .andExpect(jsonPath("$.data.size").value(1))
                .andExpect(jsonPath("$.data.totalElements").value(1))
                .andExpect(jsonPath("$.data.items[0].amount").value("12.34"))
                .andExpect(jsonPath("$.data.items[0].balanceBefore").value("0"))
                .andExpect(jsonPath("$.data.items[0].balanceAfter").value("12.34"));

        mockMvc.perform(get("/api/v1/users/me/ledger?page=-1&size=101")
                        .header("Authorization", "Bearer " + fixture.accessToken()))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));

        mockMvc.perform(get("/api/v1/users/me/ledger?page=not-a-number&size=20")
                        .header("Authorization", "Bearer " + fixture.accessToken()))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    void createOrderThroughHttpPersistsTheOrderFreezeAndLedger() throws Exception {
        Fixture fixture = createFixture(new BigDecimal("1000.00"));
        String payload = """
                {"accountId":"%s","symbol":"AAPL","side":"BUY","type":"LIMIT","quantity":1,"limitPrice":100}
                """.formatted(fixture.accountId());
        mockMvc.perform(post("/api/v1/orders")
                        .header("Authorization", "Bearer " + fixture.accessToken())
                        .header("Idempotency-Key", "api-order-" + fixture.userId())
                        .contentType(MediaType.APPLICATION_JSON).content(payload))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(0))
                .andExpect(jsonPath("$.message").value("success"))
                .andExpect(jsonPath("$.data.userId").value(fixture.userId().toString()))
                .andExpect(jsonPath("$.data.status").value("APPROVED"))
                .andExpect(jsonPath("$.data.reserved").value(101.0))
                .andExpect(jsonPath("$.requestId").isNotEmpty());
        assertMoney("899.00", accounts.findById(fixture.accountId()).orElseThrow().getAvailable());
        assertMoney("101.00", accounts.findById(fixture.accountId()).orElseThrow().getFrozen());
    }

    @Test
    void orderPreflightIsAdvisoryAndDoesNotReserveFundsOrCreateRecords() throws Exception {
        Fixture funded = createFixture(new BigDecimal("1000.00"));
        String payload = """
                {"accountId":"%s","symbol":"AAPL","side":"BUY","type":"LIMIT","quantity":2,"limitPrice":100}
                """.formatted(funded.accountId());
        mockMvc.perform(post("/api/v1/orders/preflight")
                        .header("Authorization", "Bearer " + funded.accessToken())
                        .contentType(MediaType.APPLICATION_JSON).content(payload))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.canSubmit").value(true))
                .andExpect(jsonPath("$.data.dataMode").value("DEMO"))
                .andExpect(jsonPath("$.data.estimatedNotional").value("200"))
                .andExpect(jsonPath("$.data.estimatedFee").value("1"))
                .andExpect(jsonPath("$.data.requiredReserve").value("201"))
                .andExpect(jsonPath("$.data.availableBalance").value("1000"));
        assertMoney("1000", accounts.findById(funded.accountId()).orElseThrow().getAvailable());
        assertMoney("0", accounts.findById(funded.accountId()).orElseThrow().getFrozen());
        assertEquals(0, ledger.findByUserIdOrderByCreatedAtDesc(funded.userId()).size());

        Fixture poor = createFixture(new BigDecimal("100.00"));
        String poorPayload = payload.replace(funded.accountId().toString(), poor.accountId().toString());
        mockMvc.perform(post("/api/v1/orders/preflight")
                        .header("Authorization", "Bearer " + poor.accessToken())
                        .contentType(MediaType.APPLICATION_JSON).content(poorPayload))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.canSubmit").value(false))
                .andExpect(jsonPath("$.data.reasons[0]").isNotEmpty());
        assertMoney("100", accounts.findById(poor.accountId()).orElseThrow().getAvailable());
        assertEquals(0, ledger.findByUserIdOrderByCreatedAtDesc(poor.userId()).size());
    }

    @Test
    void limitAmendmentRequiresPermissionOwnerAndAdjustsFreezeAtomically() throws Exception {
        Fixture owner = createFixture(new BigDecimal("1000.00"));
        Fixture other = createFixture(new BigDecimal("1000.00"));
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), owner.userId(), "ORDER_MODIFY", "TEST_BOOTSTRAP"));
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), other.userId(), "ORDER_MODIFY", "TEST_BOOTSTRAP"));
        String orderId = createHttpOrder(owner, "limit-amend-" + owner.userId());
        String increaseKey = "limit-up-" + owner.userId();

        mockMvc.perform(patch("/api/v1/orders/{id}/limit", orderId)
                        .header("Authorization", "Bearer " + owner.accessToken())
                        .header("Idempotency-Key", increaseKey)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"limitPrice\":200}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.limitPrice").value("200"))
                .andExpect(jsonPath("$.data.reservedAmount").value("201"));
        assertMoney("799", accounts.findById(owner.accountId()).orElseThrow().getAvailable());
        assertMoney("201", accounts.findById(owner.accountId()).orElseThrow().getFrozen());

        mockMvc.perform(patch("/api/v1/orders/{id}/limit", orderId)
                        .header("Authorization", "Bearer " + owner.accessToken())
                        .header("Idempotency-Key", increaseKey)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"limitPrice\":200}"))
                .andExpect(status().isOk());
        mockMvc.perform(patch("/api/v1/orders/{id}/limit", orderId)
                        .header("Authorization", "Bearer " + owner.accessToken())
                        .header("Idempotency-Key", increaseKey)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"limitPrice\":150}"))
                .andExpect(status().isConflict());

        mockMvc.perform(patch("/api/v1/orders/{id}/limit", orderId)
                        .header("Authorization", "Bearer " + other.accessToken())
                        .header("Idempotency-Key", "other-user-" + other.userId())
                        .contentType(MediaType.APPLICATION_JSON).content("{\"limitPrice\":150}"))
                .andExpect(status().isNotFound());

        mockMvc.perform(patch("/api/v1/orders/{id}/limit", orderId)
                        .header("Authorization", "Bearer " + owner.accessToken())
                        .header("Idempotency-Key", "limit-down-" + owner.userId())
                        .contentType(MediaType.APPLICATION_JSON).content("{\"limitPrice\":50}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.limitPrice").value("50"))
                .andExpect(jsonPath("$.data.reservedAmount").value("51"));
        assertMoney("949", accounts.findById(owner.accountId()).orElseThrow().getAvailable());
        assertMoney("51", accounts.findById(owner.accountId()).orElseThrow().getFrozen());

        mockMvc.perform(patch("/api/v1/orders/{id}/limit", orderId)
                        .header("Authorization", "Bearer " + owner.accessToken())
                        .header("Idempotency-Key", "limit-insufficient-" + owner.userId())
                        .contentType(MediaType.APPLICATION_JSON).content("{\"limitPrice\":1000}"))
                .andExpect(status().isBadRequest());
        mockMvc.perform(get("/api/v1/orders/{id}", orderId)
                        .header("Authorization", "Bearer " + owner.accessToken()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.limitPrice").value("50"))
                .andExpect(jsonPath("$.data.reservedAmount").value("51"));
        assertMoney("949", accounts.findById(owner.accountId()).orElseThrow().getAvailable());
        assertMoney("51", accounts.findById(owner.accountId()).orElseThrow().getFrozen());
        assertEquals(3, ledger.findByUserIdOrderByCreatedAtDesc(owner.userId()).size());
    }

    @Test
    void orderQueriesArePagedStatusFilteredAndRestrictedToAuthenticatedOwner() throws Exception {
        Fixture owner = createFixture(new BigDecimal("1000.00"));
        Fixture other = createFixture(new BigDecimal("1000.00"));
        String ownerOrderId = createHttpOrder(owner, "owner-query-" + owner.userId());
        String otherOrderId = createHttpOrder(other, "other-query-" + other.userId());

        mockMvc.perform(get("/api/v1/orders?page=0&size=10&status=APPROVED")
                        .header("Authorization", "Bearer " + owner.accessToken()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.page").value(0))
                .andExpect(jsonPath("$.data.size").value(10))
                .andExpect(jsonPath("$.data.totalElements").value(1))
                .andExpect(jsonPath("$.data.items[0].id").value(ownerOrderId))
                .andExpect(jsonPath("$.data.items[0].filledQuantity").value("0"))
                .andExpect(jsonPath("$.data.items[0].remainingQuantity").value("1"))
                .andExpect(jsonPath("$.data.items[0].limitPrice").value("100"))
                .andExpect(jsonPath("$.data.items[0].reservedAmount").value("101"))
                .andExpect(jsonPath("$.data.items[0].idempotencyKey").doesNotExist());

        mockMvc.perform(get("/api/v1/orders?page=0&size=10&bucket=CURRENT")
                        .header("Authorization", "Bearer " + owner.accessToken()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.totalElements").value(1));

        mockMvc.perform(get("/api/v1/orders/{id}", ownerOrderId)
                        .header("Authorization", "Bearer " + owner.accessToken()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.id").value(ownerOrderId))
                .andExpect(jsonPath("$.data.userId").value(owner.userId().toString()))
                .andExpect(jsonPath("$.data.market").value("US"))
                .andExpect(jsonPath("$.data.createdAt").isNotEmpty())
                .andExpect(jsonPath("$.data.updatedAt").isNotEmpty());

        mockMvc.perform(get("/api/v1/orders/{id}", otherOrderId)
                        .header("Authorization", "Bearer " + owner.accessToken()))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401));

        mockMvc.perform(get("/api/v1/orders?page=not-a-number&size=20")
                        .header("Authorization", "Bearer " + owner.accessToken()))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
        mockMvc.perform(get("/api/v1/orders?page=0&size=101")
                        .header("Authorization", "Bearer " + owner.accessToken()))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
        mockMvc.perform(get("/api/v1/orders?status=APPROVED&bucket=CURRENT")
                        .header("Authorization", "Bearer " + owner.accessToken()))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    void validationAndNotFoundErrorsReturnStandardErrorEnvelopes() throws Exception {
        Fixture fixture = createFixture(new BigDecimal("1000.00"));
        String invalidPayload = """
                {"accountId":"%s","symbol":"AAPL","side":"BUY","type":"LIMIT","quantity":0,"limitPrice":100}
                """.formatted(fixture.accountId());
        mockMvc.perform(post("/api/v1/orders")
                        .header("Authorization", "Bearer " + fixture.accessToken())
                        .header("Idempotency-Key", "invalid-" + UUID.randomUUID())
                        .contentType(MediaType.APPLICATION_JSON).content(invalidPayload))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40000))
                .andExpect(jsonPath("$.message").isNotEmpty())
                .andExpect(jsonPath("$.requestId").isNotEmpty());
        mockMvc.perform(get("/api/v1/accounts/{id}", UUID.randomUUID())
                        .header("Authorization", "Bearer " + fixture.accessToken()))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401))
                .andExpect(jsonPath("$.data").value(org.hamcrest.Matchers.nullValue()))
                .andExpect(jsonPath("$.requestId").isNotEmpty());
    }

    @Test
    void depositAndTransferHttpEndpointsReturnStandardEnvelopeAndPersistAtomicMovement() throws Exception {
        FundingFixture fixture = createFundingFixture(new BigDecimal("200.00"), BigDecimal.ZERO);
        mockMvc.perform(post("/api/v1/payments/deposits")
                        .header("Authorization", "Bearer " + fixture.accessToken())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"accountId":"%s","amount":25,"idempotencyKey":"deposit-api-%s"}
                                """.formatted(fixture.mainAccountId(), fixture.userId())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(0))
                .andExpect(jsonPath("$.data.status").value("WAITING_PAYMENT"))
                .andExpect(jsonPath("$.requestId").isNotEmpty());
        mockMvc.perform(post("/api/v1/accounts/transfers")
                        .header("Authorization", "Bearer " + fixture.accessToken())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"sourceAccountId":"%s","targetAccountId":"%s","amount":50,"idempotencyKey":"transfer-api-%s"}
                                """.formatted(fixture.mainAccountId(), fixture.tradingAccountId(), fixture.userId())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(0))
                .andExpect(jsonPath("$.data.status").value("COMPLETED"))
                .andExpect(jsonPath("$.data.amount").value(50.0))
                .andExpect(jsonPath("$.requestId").isNotEmpty());
        assertMoney("150.00", accounts.findById(fixture.mainAccountId()).orElseThrow().getAvailable());
        assertMoney("50.00", accounts.findById(fixture.tradingAccountId()).orElseThrow().getAvailable());
    }

    private Fixture createFixture(BigDecimal available) throws Exception {
        String loginId = "api-" + UUID.randomUUID() + "@example.test";
        MvcResult registered = mockMvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(Map.of("loginId", loginId, "password", "ApiContract!Password2026"))))
                .andExpect(status().isOk()).andReturn();
        JsonNode data = mapper.readTree(registered.getResponse().getContentAsString()).path("data");
        String accessToken = data.path("accessToken").asText();
        UUID userId = UUID.fromString(data.path("user").path("id").asText());
        AppUserEntity user = users.findById(userId).orElseThrow();
        user.setStatus(Enums.UserStatus.ACTIVE);
        user.setTradePermission(true);
        users.saveAndFlush(user);
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), userId, "ORDER_CREATE", "TEST_BOOTSTRAP"));
        UUID accountId = UUID.randomUUID();
        accounts.saveAndFlush(new AccountEntity(accountId, userId, Enums.Currency.USD, available));
        return new Fixture(userId, accountId, accessToken);
    }

    private String createHttpOrder(Fixture fixture, String idempotencyKey) throws Exception {
        String payload = """
                {"accountId":"%s","symbol":"AAPL","side":"BUY","type":"LIMIT","quantity":1,"limitPrice":100}
                """.formatted(fixture.accountId());
        MvcResult result = mockMvc.perform(post("/api/v1/orders")
                        .header("Authorization", "Bearer " + fixture.accessToken())
                        .header("Idempotency-Key", idempotencyKey)
                        .contentType(MediaType.APPLICATION_JSON).content(payload))
                .andExpect(status().isOk()).andReturn();
        return mapper.readTree(result.getResponse().getContentAsString()).path("data").path("id").asText();
    }

    private FundingFixture createFundingFixture(BigDecimal mainBalance, BigDecimal tradingBalance) throws Exception {
        Fixture registered = createFixture(BigDecimal.ZERO);
        if (!permissions.existsByUserIdAndPermissionCode(registered.userId(), "DEPOSIT_CREATE"))
            permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), registered.userId(), "DEPOSIT_CREATE", "TEST_BOOTSTRAP"));
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), registered.userId(), "ACCOUNT_TRANSFER", "TEST_BOOTSTRAP"));
        accounts.deleteAll(accounts.findByUserId(registered.userId()).stream()
                .filter(a -> a.getAccountKind() == AccountKind.MAIN || a.getAccountKind() == AccountKind.TRADING).toList());
        accounts.flush();
        UUID mainId = UUID.randomUUID();
        UUID tradingId = UUID.randomUUID();
        accounts.saveAndFlush(new AccountEntity(mainId, registered.userId(), Enums.Currency.USD, AccountKind.MAIN, mainBalance));
        accounts.saveAndFlush(new AccountEntity(tradingId, registered.userId(), Enums.Currency.USD, AccountKind.TRADING, tradingBalance));
        return new FundingFixture(registered.userId(), mainId, tradingId, registered.accessToken());
    }

    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }
    private record Fixture(UUID userId, UUID accountId, String accessToken) {}
    private record FundingFixture(UUID userId, UUID mainAccountId, UUID tradingAccountId, String accessToken) {}
}
