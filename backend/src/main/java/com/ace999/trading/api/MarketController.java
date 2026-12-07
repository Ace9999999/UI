package com.ace999.trading.api;

import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.service.MarketDataProvider;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/v1")
public class MarketController {
    private final MarketDataProvider marketData;

    public MarketController(MarketDataProvider marketData) {
        this.marketData = marketData;
    }

    @GetMapping("/markets")
    public ApiResponse<List<MarketDataProvider.MarketView>> markets(HttpServletRequest request) {
        authorize(request);
        return ApiResponse.success(marketData.markets());
    }

    @GetMapping("/market-categories")
    public ApiResponse<List<MarketDataProvider.CategoryView>> categories(HttpServletRequest request) {
        authorize(request);
        return ApiResponse.success(marketData.categories());
    }

    @GetMapping("/markets/{market}/stocks")
    public ApiResponse<List<MarketDataProvider.StockView>> stocksInMarket(
            @PathVariable String market, HttpServletRequest request) {
        authorize(request);
        return ApiResponse.success(marketData.stocks(market, null));
    }

    @GetMapping("/stocks")
    public ApiResponse<List<MarketDataProvider.StockView>> stocks(
            @RequestParam(required = false) String market,
            @RequestParam(name = "query", required = false) String query,
            HttpServletRequest request) {
        authorize(request);
        return ApiResponse.success(marketData.stocks(market, query));
    }

    @GetMapping("/stocks/{symbol}")
    public ApiResponse<MarketDataProvider.StockView> stock(
            @PathVariable String symbol, HttpServletRequest request) {
        authorize(request);
        return ApiResponse.success(marketData.stock(symbol));
    }

    @GetMapping("/stocks/{symbol}/quote")
    public ApiResponse<MarketDataProvider.StockView> quote(
            @PathVariable String symbol, HttpServletRequest request) {
        authorize(request);
        return ApiResponse.success(marketData.stock(symbol));
    }

    @GetMapping("/stocks/{symbol}/history")
    public ApiResponse<List<MarketDataProvider.HistoryBar>> history(
            @PathVariable String symbol,
            @RequestParam(name = "limit", defaultValue = "30") String limitValue,
            HttpServletRequest request) {
        authorize(request);
        int limit;
        try {
            limit = Integer.parseInt(limitValue);
        } catch (NumberFormatException ex) {
            throw BusinessException.invalid("limit 必须是有效整数");
        }
        if (limit < 1 || limit > 100) {
            throw BusinessException.invalid("limit 必须介于 1 到 100");
        }
        return ApiResponse.success(marketData.history(symbol, limit));
    }

    @GetMapping("/indices")
    public ApiResponse<List<MarketDataProvider.IndexView>> indices(
            @RequestParam(required = false) String market,
            HttpServletRequest request) {
        authorize(request);
        return ApiResponse.success(marketData.indices(market));
    }

    private static void authorize(HttpServletRequest request) {
        AuthContext.require(request, PermissionCode.MARKET_READ.name());
    }
}
