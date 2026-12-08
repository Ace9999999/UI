package com.ace999.trading;

import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AccountKind;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.identity.entity.UserPermission;
import com.ace999.trading.identity.repository.UserPermissionRepository;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.UserRepository;
import com.ace999.trading.service.LedgerService;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(properties = {
        "app.withdrawal.enabled=true",
        "app.withdrawal.fee-rate=0.01",
        "app.withdrawal.fixed-fee=1",
        "app.withdrawal.min-amount=1",
        "app.withdrawal.max-amount=500",
        "app.withdrawal.daily-limit=1000"
})
@AutoConfigureMockMvc
class WithdrawalLifecycleIntegrationTest {
    @Autowired MockMvc mockMvc;
    @Autowired ObjectMapper mapper;
    @Autowired UserRepository users;
    @Autowired AccountRepository accounts;
    @Autowired UserPermissionRepository permissions;
    @Autowired LedgerService ledger;
    @Autowired JdbcTemplate jdbc;

    @Test
    void createIsOwnerScopedIdempotentAndCancelReleasesFrozenFunds() throws Exception {
        Fixture user = createUser(true, true);
        String body = withdrawalBody(user, "40", "withdraw-cancel-" + user.userId());

        JsonNode first = postCreate(user, body).path("data");
        JsonNode replay = postCreate(user, body).path("data");
        UUID withdrawalId = UUID.fromString(first.path("id").asText());
        assertEquals("PENDING_REVIEW", first.path("status").asText());
        assertEquals(withdrawalId, UUID.fromString(replay.path("id").asText()));
        assertMoney("58.60", account(user).getAvailable());
        assertMoney("41.40", account(user).getFrozen());
        assertEquals(1, ledgerCount(user.userId(), "HOLD"));

        mockMvc.perform(post("/api/v1/withdrawals/{id}/cancel", withdrawalId)
                        .header("Authorization", bearer(user.accessToken())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.status").value("CANCELLED"));
        mockMvc.perform(post("/api/v1/withdrawals/{id}/cancel", withdrawalId)
                        .header("Authorization", bearer(user.accessToken())))
                .andExpect(status().isOk());
        assertMoney("100.00", account(user).getAvailable());
        assertMoney("0.00", account(user).getFrozen());
        assertEquals(1, ledgerCount(user.userId(), "RELEASE"));

        Fixture other = createUser(false, false);
        mockMvc.perform(get("/api/v1/withdrawals/{id}", withdrawalId)
                        .header("Authorization", bearer(other.accessToken())))
                .andExpect(status().isNotFound());
    }

    @Test
    void manuallyApprovedAndCompletedWithdrawalDebitsFrozenAmountAndAuditsOperator() throws Exception {
        Fixture user = createUser(true, true);
        Fixture operator = createOperator();
        JsonNode created = postCreate(user, withdrawalBody(user, "20", "withdraw-complete-" + user.userId())).path("data");
        UUID id = UUID.fromString(created.path("id").asText());

        admin(post("/api/v1/admin/funding/withdrawals/{id}/approve", id), operator, "批准出款");
        admin(post("/api/v1/admin/funding/withdrawals/{id}/process", id), operator, "人工转账处理中");
        mockMvc.perform(post("/api/v1/admin/funding/withdrawals/{id}/complete", id)
                        .header("Authorization", bearer(operator.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"manual-out-123\",\"reason\":\"线下转账已核实\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.status").value("COMPLETED"))
                .andExpect(jsonPath("$.data.fee").value(1.2))
                .andExpect(jsonPath("$.data.manualReference").value("manual-out-123"));
        mockMvc.perform(post("/api/v1/admin/funding/withdrawals/{id}/complete", id)
                        .header("Authorization", bearer(operator.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"manual-out-123\",\"reason\":\"重放\"}"))
                .andExpect(status().isOk());

        assertMoney("78.80", account(user).getAvailable());
        assertMoney("0.00", account(user).getFrozen());
        assertEquals(1, ledgerCount(user.userId(), "OUT"));
        assertEquals(3, jdbc.queryForObject("select count(*) from admin_audit where target_type='payout_withdrawal' and target_id=?", Integer.class, id.toString()));
        assertEquals(0, jdbc.queryForObject("select count(*) from admin_audit where target_id=? and operator_id=?", Integer.class, id.toString(), user.userId().toString()));
    }

    @Test
    void rejectAndFailedManualPayoutReleaseFundsWithoutDebiting() throws Exception {
        Fixture user = createUser(true, true);
        Fixture operator = createOperator();
        UUID rejectedId = UUID.fromString(postCreate(user,
                withdrawalBody(user, "10", "withdraw-reject-" + user.userId())).path("data").path("id").asText());
        admin(post("/api/v1/admin/funding/withdrawals/{id}/reject", rejectedId), operator, "资料不匹配");
        assertMoney("100.00", account(user).getAvailable());
        assertMoney("0.00", account(user).getFrozen());

        UUID failedId = UUID.fromString(postCreate(user,
                withdrawalBody(user, "15", "withdraw-fail-" + user.userId())).path("data").path("id").asText());
        admin(post("/api/v1/admin/funding/withdrawals/{id}/approve", failedId), operator, "审核通过");
        admin(post("/api/v1/admin/funding/withdrawals/{id}/process", failedId), operator, "开始人工出款");
        mockMvc.perform(post("/api/v1/admin/funding/withdrawals/{id}/fail", failedId)
                        .header("Authorization", bearer(operator.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"manual-fail-456\",\"reason\":\"银行拒绝\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.status").value("FAILED"));
        assertMoney("100.00", account(user).getAvailable());
        assertMoney("0.00", account(user).getFrozen());
        assertEquals(2, ledgerCount(user.userId(), "RELEASE"));
        assertEquals(0, ledgerCount(user.userId(), "OUT"));
    }

    @Test
    void manualDepositReceiveApproveAndRejectAreLedgerBackedAndReplaySafe() throws Exception {
        Fixture customer = createUser(false, false);
        Fixture operator = createOperator();
        String depositKey = "manual-deposit-" + customer.userId();
        MvcResult created = mockMvc.perform(post("/api/v1/payments/deposits")
                        .header("Authorization", bearer(customer.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(Map.of("accountId", customer.accountId(),
                                "amount", "25", "idempotencyKey", depositKey))))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.status").value("WAITING_PAYMENT"))
                .andReturn();
        UUID depositId = UUID.fromString(mapper.readTree(created.getResponse().getContentAsString()).path("data").path("id").asText());
        mockMvc.perform(post("/api/v1/admin/funding/deposits/{id}/receive", depositId)
                        .header("Authorization", bearer(operator.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"wire-in-25\",\"reason\":\"线下到账已核实\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.status").value("PENDING_REVIEW"));
        mockMvc.perform(post("/api/v1/admin/funding/deposits/{id}/approve", depositId)
                        .header("Authorization", bearer(operator.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"wire-in-25\",\"reason\":\"复核通过\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.status").value("COMPLETED"));
        mockMvc.perform(post("/api/v1/admin/funding/deposits/{id}/approve", depositId)
                        .header("Authorization", bearer(operator.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"wire-in-25\",\"reason\":\"幂等重放\"}"))
                .andExpect(status().isOk());
        assertMoney("25.00", account(customer).getAvailable());
        assertEquals(1, ledgerCount(customer.userId(), "IN"));
        assertEquals(2, jdbc.queryForObject("select count(*) from admin_audit where target_type='payment_deposit' and target_id=?", Integer.class, depositId.toString()));

        MvcResult duplicate = mockMvc.perform(post("/api/v1/payments/deposits")
                        .header("Authorization", bearer(customer.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(Map.of("accountId", customer.accountId(), "amount", "25",
                                "idempotencyKey", "manual-deposit-duplicate-ref-" + customer.userId()))))
                .andExpect(status().isOk()).andReturn();
        UUID duplicateId = UUID.fromString(mapper.readTree(duplicate.getResponse().getContentAsString()).path("data").path("id").asText());
        mockMvc.perform(post("/api/v1/admin/funding/deposits/{id}/receive", duplicateId)
                        .header("Authorization", bearer(operator.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"wire-in-25\",\"reason\":\"重复参考号测试\"}"))
                .andExpect(status().isConflict());
        assertMoney("25.00", account(customer).getAvailable());
        assertEquals(1, ledgerCount(customer.userId(), "IN"));

        String rejectedKey = "manual-deposit-reject-" + customer.userId();
        MvcResult rejected = mockMvc.perform(post("/api/v1/payments/deposits")
                        .header("Authorization", bearer(customer.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(Map.of("accountId", customer.accountId(),
                                "amount", "10", "idempotencyKey", rejectedKey))))
                .andExpect(status().isOk()).andReturn();
        UUID rejectedId = UUID.fromString(mapper.readTree(rejected.getResponse().getContentAsString()).path("data").path("id").asText());
        mockMvc.perform(post("/api/v1/admin/funding/deposits/{id}/receive", rejectedId)
                        .header("Authorization", bearer(operator.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"wire-in-reject\",\"reason\":\"收到凭证\"}"))
                .andExpect(status().isOk());
        mockMvc.perform(post("/api/v1/admin/funding/deposits/{id}/reject", rejectedId)
                        .header("Authorization", bearer(operator.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"manualReference\":\"wire-in-reject\",\"reason\":\"金额不匹配\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.status").value("REJECTED"));

        MvcResult unpaid = mockMvc.perform(post("/api/v1/payments/deposits")
                        .header("Authorization", bearer(customer.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(Map.of("accountId", customer.accountId(), "amount", "5",
                                "idempotencyKey", "manual-deposit-unpaid-reject-" + customer.userId()))))
                .andExpect(status().isOk()).andReturn();
        UUID unpaidId = UUID.fromString(mapper.readTree(unpaid.getResponse().getContentAsString()).path("data").path("id").asText());
        mockMvc.perform(post("/api/v1/admin/funding/deposits/{id}/reject", unpaidId)
                        .header("Authorization", bearer(operator.accessToken())).contentType(MediaType.APPLICATION_JSON)
                        .content("{\"reason\":\"未收到线下付款，拒绝申请\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.status").value("REJECTED"));
        assertMoney("25.00", account(customer).getAvailable());
        assertEquals(1, ledgerCount(customer.userId(), "IN"));
    }

    @Test
    void requiresActiveUserAndVerifiedOwnedMatchingCurrencyDestination() throws Exception {
        Fixture inactive = createUser(false, true);
        mockMvc.perform(post("/api/v1/withdrawals")
                        .header("Authorization", bearer(inactive.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(withdrawalBody(inactive, "10", "withdraw-inactive-" + inactive.userId())))
                .andExpect(status().isBadRequest());

        Fixture user = createUser(true, true);
        UUID otherDestination = addDestination(inactive.userId(), "USD");
        String invalidDestination = mapper.writeValueAsString(Map.of("accountId", user.accountId(),
                "destinationId", otherDestination, "amount", "10", "idempotencyKey", "withdraw-wrong-dest-" + user.userId()));
        mockMvc.perform(post("/api/v1/withdrawals")
                        .header("Authorization", bearer(user.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON).content(invalidDestination))
                .andExpect(status().isBadRequest());
        UUID wrongCurrency = addDestination(user.userId(), "MXN");
        String mismatch = mapper.writeValueAsString(Map.of("accountId", user.accountId(),
                "destinationId", wrongCurrency, "amount", "10", "idempotencyKey", "withdraw-wrong-currency-" + user.userId()));
        mockMvc.perform(post("/api/v1/withdrawals")
                        .header("Authorization", bearer(user.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON).content(mismatch))
                .andExpect(status().isBadRequest());
        assertMoney("100.00", account(user).getAvailable());
        assertMoney("0.00", account(user).getFrozen());
    }

    @Test
    void regularUserCannotReadOrExecuteAdminQueue() throws Exception {
        Fixture user = createUser(true, true);
        mockMvc.perform(get("/api/v1/admin/funding/withdrawals")
                        .header("Authorization", bearer(user.accessToken())))
                .andExpect(status().isForbidden());
    }

    private void admin(org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder request,
                       Fixture operator, String reason) throws Exception {
        mockMvc.perform(request.header("Authorization", bearer(operator.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(Map.of("reason", reason))))
                .andExpect(status().isOk());
    }

    private JsonNode postCreate(Fixture user, String body) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/withdrawals")
                        .header("Authorization", bearer(user.accessToken()))
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk()).andReturn();
        return mapper.readTree(result.getResponse().getContentAsString());
    }

    private Fixture createOperator() throws Exception {
        Fixture operator = createUser(false, false);
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), operator.userId(), "FUNDING_REVIEW", "TEST"));
        permissions.saveAndFlush(new UserPermission(UUID.randomUUID(), operator.userId(), "FUNDING_SETTLE", "TEST"));
        return operator;
    }

    private Fixture createUser(boolean active, boolean withFunds) throws Exception {
        String loginId = "withdraw-" + UUID.randomUUID() + "@example.test";
        MvcResult registration = mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(Map.of("loginId", loginId, "password", "Withdraw!Test2026"))))
                .andExpect(status().isOk()).andReturn();
        JsonNode data = mapper.readTree(registration.getResponse().getContentAsString()).path("data");
        UUID userId = UUID.fromString(data.path("user").path("id").asText());
        String token = data.path("accessToken").asText();
        AppUserEntity user = users.findById(userId).orElseThrow();
        if (active) {
            user.setStatus(Enums.UserStatus.ACTIVE);
            users.saveAndFlush(user);
        }
        AccountEntity account = accounts.findByUserId(userId).stream()
                .filter(item -> item.getCurrency() == Enums.Currency.USD && item.getAccountKind() == AccountKind.MAIN)
                .findFirst().orElseThrow();
        if (withFunds) {
            ledger.credit(account, new BigDecimal("100.00"), BigDecimal.ZERO, Enums.LedgerType.DEPOSIT,
                    UUID.randomUUID(), "TEST_SEED", null);
            accounts.saveAndFlush(account);
        }
        UUID destinationId = addDestination(userId, "USD");
        return new Fixture(userId, token, account.getId(), destinationId);
    }

    private UUID addDestination(UUID userId, String currency) {
        UUID id = UUID.randomUUID();
        Instant now = Instant.now();
        jdbc.update("insert into bank_card(id,user_id,holder_name,bank_code,card_token,last4,currency,ownership_verified,status,is_default,created_at,updated_at) "
                        + "values(?,?,?,?,?,?,?,?,?,?,?,?)",
                id, userId, "Test Holder", "MANUAL", "test-token", "4242", currency, true, "ACTIVE", false,
                Timestamp.from(now), Timestamp.from(now));
        return id;
    }

    private String withdrawalBody(Fixture fixture, String amount, String key) throws Exception {
        return mapper.writeValueAsString(Map.of("accountId", fixture.accountId(), "destinationId", fixture.destinationId(),
                "amount", amount, "idempotencyKey", key));
    }

    private AccountEntity account(Fixture fixture) {
        return accounts.findById(fixture.accountId()).orElseThrow();
    }

    private int ledgerCount(UUID userId, String direction) {
        return jdbc.queryForObject("select count(*) from fund_ledger where user_id=? and direction=?", Integer.class,
                userId, direction);
    }

    private static String bearer(String token) { return "Bearer " + token; }
    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }
    private record Fixture(UUID userId, String accessToken, UUID accountId, UUID destinationId) {}
}
