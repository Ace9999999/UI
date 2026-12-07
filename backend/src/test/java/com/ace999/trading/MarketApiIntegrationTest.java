package com.ace999.trading;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import java.util.Map;
import java.util.UUID;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
class MarketApiIntegrationTest {
    @Autowired MockMvc mockMvc;
    @Autowired ObjectMapper mapper;

    @Test
    void catalogSearchQuoteAndMarketFiltersReturnDemoDataInStandardEnvelope() throws Exception {
        String token = registerAndGetToken();

        mockMvc.perform(get("/api/v1/markets").header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(0))
                .andExpect(jsonPath("$.requestId").isNotEmpty())
                .andExpect(jsonPath("$.data[0].code").value("MX"))
                .andExpect(jsonPath("$.data[0].dataMode").value("DEMO"))
                .andExpect(jsonPath("$.data.length()").value(2));

        mockMvc.perform(get("/api/v1/market-categories").header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data[0].code").value("MX_EQUITIES"));

        mockMvc.perform(get("/api/v1/markets/MX/stocks").header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(1))
                .andExpect(jsonPath("$.data[0].symbol").value("AMXL.MX"))
                .andExpect(jsonPath("$.data[0].currency").value("MXN"));

        mockMvc.perform(get("/api/v1/stocks").param("query", "apple")
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(1))
                .andExpect(jsonPath("$.data[0].symbol").value("AAPL"))
                .andExpect(jsonPath("$.data[0].currentPrice").value("235.2"))
                .andExpect(jsonPath("$.data[0].dataMode").value("DEMO"));

        mockMvc.perform(get("/api/v1/stocks/AAPL/quote").header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.openPrice").value("233.4"))
                .andExpect(jsonPath("$.data.closePrice").value("232.9"))
                .andExpect(jsonPath("$.data.currentPrice").value("235.2"))
                .andExpect(jsonPath("$.data.changeAmount").value("2.3"))
                .andExpect(jsonPath("$.data.changeRate").value("0.9875"))
                .andExpect(jsonPath("$.data.volume").isNumber())
                .andExpect(jsonPath("$.data.updateTime").isNotEmpty());

        mockMvc.perform(get("/api/v1/indices").param("market", "US")
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(1))
                .andExpect(jsonPath("$.data[0].symbol").value("SPX"))
                .andExpect(jsonPath("$.data[0].dataMode").value("DEMO"));
    }

    @Test
    void historyValidationAuthenticationAndUnknownSymbolsAreHandled() throws Exception {
        String token = registerAndGetToken();

        mockMvc.perform(get("/api/v1/stocks/AAPL/history").param("limit", "5")
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(5))
                .andExpect(jsonPath("$.data[0].date").isNotEmpty())
                .andExpect(jsonPath("$.data[0].dataMode").value("DEMO"));

        mockMvc.perform(get("/api/v1/stocks/AAPL/history").param("limit", "not-an-int")
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));

        mockMvc.perform(get("/api/v1/stocks/AAPL/history").param("limit", "101")
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));

        mockMvc.perform(get("/api/v1/stocks/UNKNOWN").header("Authorization", "Bearer " + token))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401));

        mockMvc.perform(get("/api/v1/stocks"))
                .andExpect(status().isUnauthorized());
    }

    private String registerAndGetToken() throws Exception {
        String loginId = "market-" + UUID.randomUUID() + "@example.test";
        MvcResult result = mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(mapper.writeValueAsString(Map.of(
                                "loginId", loginId,
                                "password", "MarketApi!Password2026"))))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode data = mapper.readTree(result.getResponse().getContentAsString()).path("data");
        return data.path("accessToken").asText();
    }
}
