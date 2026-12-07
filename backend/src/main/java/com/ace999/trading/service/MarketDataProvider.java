package com.ace999.trading.service;

import java.time.Instant;
import java.util.List;

public interface MarketDataProvider {
    List<MarketView> markets();
    List<CategoryView> categories();
    List<StockView> stocks(String market, String query);
    StockView stock(String symbol);
    List<HistoryBar> history(String symbol, int limit);
    List<IndexView> indices(String market);

    record MarketView(String code, String name, String currency, String timezone, String dataMode) {}
    record CategoryView(String code, String name, String market, String dataMode) {}
    record StockView(String symbol, String stockName, String market, String currency,
                     String openPrice, String closePrice, String currentPrice,
                     String highPrice, String lowPrice, String changeAmount,
                     String changeRate, long volume, Instant updateTime, String dataMode) {}
    record HistoryBar(String date, String openPrice, String closePrice, String highPrice,
                      String lowPrice, long volume, String dataMode) {}
    record IndexView(String symbol, String indexName, String market, String currency,
                     String currentValue, String changeAmount, String changeRate,
                     Instant updateTime, String dataMode) {}
}
