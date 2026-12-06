package com.ace999.trading;

import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AccountKind;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.identity.entity.UserPermission;
import com.ace999.trading.identity.repository.UserPermissionRepository;
import com.ace999.trading.repository.AccountRepository;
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
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), userId, "ACCOUNT_READ", "TEST_BOOTSTRAP"));
        UUID accountId = UUID.randomUUID();
        accounts.saveAndFlush(new AccountEntity(accountId, userId, Enums.Currency.USD, available));
        return new Fixture(userId, accountId, accessToken);
    }

    private FundingFixture createFundingFixture(BigDecimal mainBalance, BigDecimal tradingBalance) throws Exception {
        Fixture registered = createFixture(BigDecimal.ZERO);
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), registered.userId(), "DEPOSIT_CREATE", "TEST_BOOTSTRAP"));
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), registered.userId(), "ACCOUNT_TRANSFER", "TEST_BOOTSTRAP"));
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
