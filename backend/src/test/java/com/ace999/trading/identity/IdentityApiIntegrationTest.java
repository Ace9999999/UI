package com.ace999.trading.identity;

import com.ace999.trading.identity.entity.UserPermission;
import com.ace999.trading.identity.repository.AuthSessionRepository;
import com.ace999.trading.repository.UserRepository;
import com.ace999.trading.identity.repository.UserPermissionRepository;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import java.util.UUID;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import static org.junit.jupiter.api.Assertions.*;

@SpringBootTest
@AutoConfigureMockMvc
class IdentityApiIntegrationTest {
    @Autowired MockMvc mvc;
    @Autowired ObjectMapper mapper;
    @Autowired UserRepository users;
    @Autowired UserPermissionRepository permissions;
    @Autowired AuthSessionRepository sessions;
    @Autowired JdbcTemplate jdbc;

    @BeforeEach
    void clean() {
        sessions.deleteAll();
        permissions.deleteAll();
        jdbc.update("delete from admin_audit");
    }

    @Test
    void registrationLoginMeAndUnauthenticatedDemoHeaderAreSafe() throws Exception {
        JsonNode registered = register("client01", "CorrectHorse!Battery1");
        String access = registered.path("accessToken").asText();
        UUID userId = UUID.fromString(registered.path("user").path("id").asText());
        assertEquals("REGISTERED", registered.path("user").path("status").asText());
        assertFalse(users.findById(userId).orElseThrow().getPasswordHash().equals("CorrectHorse!Battery1"));

        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + access))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.id").value(userId.toString()));
        mvc.perform(get("/api/v1/accounts/by-user/{userId}", userId).header("X-Demo-User-Id", userId.toString()))
                .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/accounts/by-user/{userId}", userId).header("Authorization", "Bearer " + access))
                .andExpect(status().isOk());
        JsonNode other = register("client09", "CorrectHorse!Battery9");
        UUID otherId = UUID.fromString(other.path("user").path("id").asText());
        mvc.perform(get("/api/v1/accounts/by-user/{userId}", otherId).header("Authorization", "Bearer " + access))
                .andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/users/{userId}/ledger", otherId).header("Authorization", "Bearer " + access))
                .andExpect(status().isNotFound());
        mvc.perform(post("/api/v1/orders").header("Authorization", "Bearer " + access)
                        .header("Idempotency-Key", "not-allowed-order-1")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountId\":\"00000000-0000-0000-0000-000000000001\",\"symbol\":\"AAPL\",\"market\":\"US\",\"currency\":\"USD\",\"side\":\"BUY\",\"type\":\"LIMIT\",\"quantity\":\"1\",\"limitPrice\":\"10\"}"))
                .andExpect(status().isForbidden());
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"loginId\":\"CLIENT01\",\"password\":\"CorrectHorse!Battery1\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.accessToken").isNotEmpty());
        mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"loginId\":\" CLIENT01 \",\"password\":\"CorrectHorse!Battery9\"}"))
                .andExpect(status().isConflict());
    }

    @Test
    void refreshRotatesTokensAndLogoutRevokesCurrentSession() throws Exception {
        JsonNode registered = register("client02", "CorrectHorse!Battery2");
        String oldAccess = registered.path("accessToken").asText();
        String refresh = registered.path("refreshToken").asText();
        MvcResult refreshed = mvc.perform(post("/api/v1/auth/token/refresh").contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(java.util.Map.of("refreshToken", refresh))))
                .andExpect(status().isOk()).andReturn();
        JsonNode tokens = mapper.readTree(refreshed.getResponse().getContentAsString()).path("data");
        String newAccess = tokens.path("accessToken").asText();
        String newRefresh = tokens.path("refreshToken").asText();
        assertNotEquals(oldAccess, newAccess);
        assertNotEquals(refresh, newRefresh);
        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + oldAccess)).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + newAccess)).andExpect(status().isOk());
        mvc.perform(post("/api/v1/auth/logout").header("Authorization", "Bearer " + newAccess)).andExpect(status().isOk());
        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + newAccess)).andExpect(status().isUnauthorized());
        mvc.perform(post("/api/v1/auth/token/refresh").contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(java.util.Map.of("refreshToken", newRefresh))))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void permissionGrantIsAdminOnlyAuditedAndTakesEffectImmediately() throws Exception {
        JsonNode admin = register("admin01", "CorrectHorse!Battery3");
        JsonNode target = register("client03", "CorrectHorse!Battery4");
        UUID adminId = UUID.fromString(admin.path("user").path("id").asText());
        UUID targetId = UUID.fromString(target.path("user").path("id").asText());
        String adminToken = admin.path("accessToken").asText();
        String targetToken = target.path("accessToken").asText();
        permissions.save(new UserPermission(UUID.randomUUID(), adminId, "USER_PERMISSION_ADMIN", "TEST_BOOTSTRAP"));

        mvc.perform(put("/api/v1/admin/users/{id}/permissions", targetId)
                        .header("Authorization", "Bearer " + targetToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"grant\":[\"ORDER_CREATE\"],\"revoke\":[]}"))
                .andExpect(status().isForbidden());

        mvc.perform(put("/api/v1/admin/users/{id}/permissions", targetId)
                        .header("Authorization", "Bearer " + adminToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"grant\":[\"ORDER_CREATE\"],\"revoke\":[]}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.permissions[?(@ == 'ORDER_CREATE')]").exists());

        mvc.perform(get("/api/v1/users/me/permissions").header("Authorization", "Bearer " + targetToken))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data[?(@.code == 'ORDER_CREATE')]").exists());
        mvc.perform(put("/api/v1/admin/users/{id}/permissions", targetId)
                        .header("Authorization", "Bearer " + adminToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"grant\":[],\"revoke\":[\"ORDER_CREATE\"]}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/v1/users/me/permissions").header("Authorization", "Bearer " + targetToken))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data[?(@.code == 'ORDER_CREATE')]").doesNotExist());
        assertEquals(2, jdbc.queryForObject("select count(*) from admin_audit where action='USER_PERMISSIONS_UPDATED'", Integer.class));

        mvc.perform(put("/api/v1/admin/users/{id}/permissions", targetId)
                        .header("Authorization", "Bearer " + adminToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"grant\":[\"ROOT_ACCESS\"],\"revoke\":[]}"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void passwordChangeRevokesAllExistingTokens() throws Exception {
        JsonNode registered = register("client04", "CorrectHorse!Battery5");
        String access = registered.path("accessToken").asText();
        mvc.perform(post("/api/v1/auth/password").header("Authorization", "Bearer " + access)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"currentPassword\":\"CorrectHorse!Battery5\",\"newPassword\":\"CorrectHorse!Battery6\"}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + access)).andExpect(status().isUnauthorized());
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"loginId\":\"client04\",\"password\":\"CorrectHorse!Battery6\"}"))
                .andExpect(status().isOk());
    }

    @Test
    void statusAdminMustFollowLifecycleAndFreezingRevokesSessions() throws Exception {
        JsonNode admin = register("admin02", "CorrectHorse!Battery7");
        JsonNode target = register("client05", "CorrectHorse!Battery8");
        UUID adminId = UUID.fromString(admin.path("user").path("id").asText());
        UUID targetId = UUID.fromString(target.path("user").path("id").asText());
        String adminToken = admin.path("accessToken").asText();
        String targetToken = target.path("accessToken").asText();
        permissions.save(new UserPermission(UUID.randomUUID(), adminId, "USER_STATUS_ADMIN", "TEST_BOOTSTRAP"));

        mvc.perform(patch("/api/v1/admin/users/{id}/status", targetId).header("Authorization", "Bearer " + adminToken)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"ACTIVE\",\"tradeEnabled\":true}"))
                .andExpect(status().isConflict());
        mvc.perform(patch("/api/v1/admin/users/{id}/status", targetId).header("Authorization", "Bearer " + adminToken)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"KYC_PENDING\",\"tradeEnabled\":false}"))
                .andExpect(status().isOk());
        mvc.perform(patch("/api/v1/admin/users/{id}/status", targetId).header("Authorization", "Bearer " + adminToken)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"KYC_APPROVED\",\"tradeEnabled\":false}"))
                .andExpect(status().isOk());
        mvc.perform(patch("/api/v1/admin/users/{id}/status", targetId).header("Authorization", "Bearer " + adminToken)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"ACTIVE\",\"tradeEnabled\":true}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.tradeEnabled").value(true));
        mvc.perform(patch("/api/v1/admin/users/{id}/status", targetId).header("Authorization", "Bearer " + adminToken)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"FROZEN\",\"tradeEnabled\":false,\"reason\":\"security review\"}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + targetToken)).andExpect(status().isUnauthorized());
        assertEquals(4, jdbc.queryForObject("select count(*) from admin_audit where action='USER_STATUS_UPDATED'", Integer.class));
    }

    private JsonNode register(String loginId, String password) throws Exception {
        MvcResult result = mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(java.util.Map.of("loginId", loginId, "password", password))))
                .andExpect(status().isOk()).andReturn();
        return mapper.readTree(result.getResponse().getContentAsString()).path("data");
    }
}
