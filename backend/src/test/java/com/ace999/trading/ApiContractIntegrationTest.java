package com.ace999.trading;

import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.UserRepository;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import java.math.BigDecimal;
import java.util.UUID;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
class ApiContractIntegrationTest {
    @Autowired MockMvc mockMvc;
    @Autowired UserRepository users;
    @Autowired AccountRepository accounts;

    @Test
    void accountReadReturnsTheStandardSuccessEnvelope() throws Exception {
        Fixture fixture = createFixture(new BigDecimal("1000.00"));

        mockMvc.perform(get("/api/v1/accounts/{id}", fixture.accountId()))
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
                {
                  "userId": "%s",
                  "accountId": "%s",
                  "symbol": "AAPL",
                  "side": "BUY",
                  "type": "LIMIT",
                  "quantity": 1,
                  "limitPrice": 100,
                  "operatorId": "%s"
                }
                """.formatted(fixture.userId(), fixture.accountId(), UUID.randomUUID());

        mockMvc.perform(post("/api/v1/orders")
                        .header("Idempotency-Key", "api-order-" + fixture.userId())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(payload))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(0))
                .andExpect(jsonPath("$.message").value("success"))
                .andExpect(jsonPath("$.data.status").value("APPROVED"))
                .andExpect(jsonPath("$.data.reserved").value(101.0))
                .andExpect(jsonPath("$.requestId").isNotEmpty());

        AccountEntity stored = accounts.findById(fixture.accountId()).orElseThrow();
        assertMoney("899.00", stored.getAvailable());
        assertMoney("101.00", stored.getFrozen());
    }

    @Test
    void validationAndNotFoundErrorsReturnStandardErrorEnvelopes() throws Exception {
        String invalidPayload = """
                {
                  "userId": "%s",
                  "accountId": "%s",
                  "symbol": "AAPL",
                  "side": "BUY",
                  "type": "LIMIT",
                  "quantity": 0,
                  "limitPrice": 100
                }
                """.formatted(UUID.randomUUID(), UUID.randomUUID());

        mockMvc.perform(post("/api/v1/orders")
                        .header("Idempotency-Key", "invalid-" + UUID.randomUUID())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(invalidPayload))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40000))
                .andExpect(jsonPath("$.message").isNotEmpty())
                .andExpect(jsonPath("$.requestId").isNotEmpty());

        mockMvc.perform(get("/api/v1/accounts/{id}", UUID.randomUUID()))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401))
                .andExpect(jsonPath("$.data").value(org.hamcrest.Matchers.nullValue()))
                .andExpect(jsonPath("$.requestId").isNotEmpty());
    }

    private Fixture createFixture(BigDecimal available) {
        UUID userId = UUID.randomUUID();
        UUID accountId = UUID.randomUUID();
        users.save(new AppUserEntity(userId, "api-" + userId + "@example.test", Enums.UserStatus.ACTIVE,
                true, "VIP_0"));
        accounts.save(new AccountEntity(accountId, userId, Enums.Currency.USD, available));
        return new Fixture(userId, accountId);
    }

    private static void assertMoney(String expected, BigDecimal actual) {
        org.junit.jupiter.api.Assertions.assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }

    private record Fixture(UUID userId, UUID accountId) { }
}
