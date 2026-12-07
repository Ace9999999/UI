package com.ace999.trading.service;

import com.ace999.trading.api.BusinessException;
import org.springframework.stereotype.Component;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.Map;

@Component
public class DemoMarketDataProvider implements MarketDataProvider {
    private static final String DEMO = "DEMO";
    private static final Map<String, StockDefinition> STOCKS = Map.of(
            "AAPL", new StockDefinition("AAPL", "Apple Inc.", "US", "USD",
                    "233.40", "232.90", "236.80", "232.10", 43_210_000L),
            "AMXL.MX", new StockDefinition("AMXL.MX", "América Móvil, S.A.B. de C.V.", "MX", "MXN",
                    "17.38", "17.40", "17.60", "17.31", 5_314_000L));

    private final PriceProvider prices;

    public DemoMarketDataProvider(PriceProvider prices) {
        this.prices = prices;
    }

    @Override
    public List<MarketView> markets() {
        return List.of(
                new MarketView("MX", "墨西哥市场", "MXN", "America/Mexico_City", DEMO),
                new MarketView("US", "美国市场", "USD", "America/New_York", DEMO));
    }

    @Override
    public List<CategoryView> categories() {
        return List.of(
                new CategoryView("MX_EQUITIES", "墨西哥股票", "MX", DEMO),
                new CategoryView("US_EQUITIES", "美国股票", "US", DEMO));
    }

    @Override
    public List<StockView> stocks(String market, String query) {
        String marketFilter = normalizeOptional(market);
        String textFilter = query == null || query.isBlank()
                ? null : query.trim().toLowerCase(Locale.ROOT);
        if (marketFilter != null && !marketFilter.equals("MX") && !marketFilter.equals("US")) {
            throw BusinessException.invalid("market 仅支持 MX 或 US");
        }
        return STOCKS.values().stream()
                .filter(stock -> marketFilter == null || stock.market().equals(marketFilter))
                .filter(stock -> textFilter == null
                        || stock.symbol().toLowerCase(Locale.ROOT).contains(textFilter)
                        || stock.name().toLowerCase(Locale.ROOT).contains(textFilter))
                .sorted(Comparator.comparing(StockDefinition::symbol))
                .map(this::view)
                .toList();
    }

    @Override
    public StockView stock(String symbol) {
        String key = symbol == null ? "" : symbol.trim().toUpperCase(Locale.ROOT);
        StockDefinition definition = STOCKS.get(key);
        if (definition == null) throw BusinessException.notFound("证券不存在");
        return view(definition);
    }

    @Override
    public List<HistoryBar> history(String symbol, int limit) {
        StockView current = stock(symbol);
        BigDecimal base = new BigDecimal(current.currentPrice());
        List<HistoryBar> result = new ArrayList<>(limit);
        LocalDate date = LocalDate.now(ZoneOffset.UTC);
        int dayIndex = 0;
        while (result.size() < limit) {
            if (date.getDayOfWeek().getValue() <= 5) {
                int offset = Math.floorMod(dayIndex * 7 + 3, 13) - 6;
                BigDecimal close = base.multiply(BigDecimal.valueOf(100L + offset))
                        .divide(BigDecimal.valueOf(100), 8, RoundingMode.HALF_UP);
                int openOffset = Math.floorMod(dayIndex * 3 + 1, 5) - 2;
                BigDecimal open = close.multiply(BigDecimal.valueOf(100L + openOffset))
                        .divide(BigDecimal.valueOf(100), 8, RoundingMode.HALF_UP);
                BigDecimal high = open.max(close).multiply(new BigDecimal("1.01"))
                        .setScale(8, RoundingMode.HALF_UP);
                BigDecimal low = open.min(close).multiply(new BigDecimal("0.99"))
                        .setScale(8, RoundingMode.HALF_UP);
                long volume = Math.max(1, dayIndex % 2 == 0 ? 1_000_000L + dayIndex * 1000L : 750_000L + dayIndex * 1500L);
                result.add(new HistoryBar(date.toString(), text(open), text(close), text(high), text(low), volume, DEMO));
                dayIndex++;
            }
            date = date.minus(1, ChronoUnit.DAYS);
        }
        java.util.Collections.reverse(result);
        return List.copyOf(result);
    }

    @Override
    public List<IndexView> indices(String market) {
        String filter = normalizeOptional(market);
        if (filter != null && !filter.equals("MX") && !filter.equals("US")) {
            throw BusinessException.invalid("market 仅支持 MX 或 US");
        }
        Instant now = Instant.now();
        List<IndexView> all = List.of(
                new IndexView("IPC", "S&P/BMV IPC", "MX", "MXN", "57890.25", "315.40", "0.5480", now, DEMO),
                new IndexView("SPX", "S&P 500", "US", "USD", "6088.15", "21.36", "0.3523", now, DEMO));
        return all.stream().filter(index -> filter == null || index.market().equals(filter)).toList();
    }

    private StockView view(StockDefinition definition) {
        PriceProvider.Quote quote = prices.quote(definition.symbol());
        BigDecimal last = quote.lastPrice();
        BigDecimal close = new BigDecimal(definition.previousClose());
        BigDecimal change = last.subtract(close);
        BigDecimal changeRate = change.multiply(BigDecimal.valueOf(100))
                .divide(close, 4, RoundingMode.HALF_UP);
        return new StockView(definition.symbol(), definition.name(), quote.market(), quote.currency().name(),
                text(new BigDecimal(definition.open())), text(close), text(last),
                text(new BigDecimal(definition.high())), text(new BigDecimal(definition.low())),
                text(change), text(changeRate), definition.volume(), Instant.now(), DEMO);
    }

    private static String normalizeOptional(String value) {
        if (value == null || value.isBlank()) return null;
        return value.trim().toUpperCase(Locale.ROOT);
    }

    private static String text(BigDecimal value) {
        return value.stripTrailingZeros().toPlainString();
    }

    private record StockDefinition(String symbol, String name, String market, String currency,
                                   String open, String previousClose, String high, String low, long volume) {}
}
