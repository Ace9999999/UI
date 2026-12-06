import math
from datetime import datetime, timezone
from random import Random

MARKETS = {
    "RO": {"currency": "RON", "name": "罗马尼亚", "timezone": "Europe/Bucharest"},
    "US": {"currency": "USD", "name": "美国", "timezone": "America/New_York"},
    "MX": {"currency": "MXN", "name": "墨西哥", "timezone": "America/Mexico_City"},
}
MARKET_FOR = {meta["currency"]: market for market, meta in MARKETS.items()}

# Prices in cents. All prices, volumes and spreads are fictional.
LISTINGS = {
    "RO": [
        ("TLV", "Banca Transilvania", "BVB", 3622, 28, 3),
        ("SNP", "OMV Petrom", "BVB", 81, -1, 1),
        ("H2O", "Hidroelectrica", "BVB", 12840, 180, 10),
        ("SNG", "Romgaz", "BVB", 748, -9, 1),
        ("BRD", "BRD Groupe Société Générale", "BVB", 2190, 16, 2),
    ],
    "US": [
        ("AAPL", "Apple", "NASDAQ", 24178, 212, 4),
        ("MSFT", "Microsoft", "NASDAQ", 43168, 528, 5),
        ("NVDA", "NVIDIA", "NASDAQ", 17642, -255, 3),
        ("AMZN", "Amazon", "NASDAQ", 21988, 194, 4),
        ("JPM", "JPMorgan Chase", "NYSE", 28841, -87, 5),
    ],
    "MX": [
        ("AMXB", "América Móvil", "BMV", 1945, 19, 2),
        ("WALMEX", "Walmart de México", "BMV", 5572, -62, 4),
        ("CEMEXCPO", "Cemex", "BMV", 1631, 27, 2),
        ("GMEXICOB", "Grupo México", "BMV", 11760, -88, 8),
        ("FEMSAUBD", "FEMSA", "BMV", 18232, 153, 10),
    ],
}

INTERVALS = {"5M": 300, "15M": 900, "1H": 3600, "4H": 14400, "1D": 86400, "1W": 604800}


def listings(market):
    return [
        {
            "symbol": symbol,
            "name": name,
            "exchange": exchange,
            "price": price,
            "change": change,
            "bid": price - spread,
            "ask": price + spread,
        }
        for symbol, name, exchange, price, change, spread in LISTINGS[market]
    ]


def candles(market, asset, interval):
    step = INTERVALS[interval]
    count = 90
    end = int(datetime.now(timezone.utc).timestamp()) // step * step
    rng = Random(f"{market}:{asset['symbol']}:{interval}")
    price = asset["price"] / 100
    amplitude = {"5M": 0.010, "15M": 0.018, "1H": 0.036, "4H": 0.065, "1D": 0.11, "1W": 0.2}[interval]
    drift = 1 if asset["change"] >= 0 else -1
    prices = []
    for index in range(count):
        position = index / (count - 1)
        wave = math.sin(position * 11 + 0.4) * 0.18 + math.sin(position * 32) * 0.075
        factor = 1 - drift * amplitude * (1 - position) + amplitude * (wave + rng.uniform(-0.075, 0.075))
        prices.append(round(price * factor, 4))
    prices[-1] = price

    candles = []
    for index, close in enumerate(prices):
        opening = prices[index - 1] if index else round(close * (1 - amplitude * 0.055), 4)
        wick = price * amplitude * rng.uniform(0.016, 0.076)
        candles.append({
            "time": end - (count - 1 - index) * step,
            "open": opening,
            "high": round(max(opening, close) + wick, 4),
            "low": round(min(opening, close) - wick, 4),
            "close": close,
            "volume": int(rng.uniform(11000, 85000) * (1 + abs(close - opening) / price * 100)),
        })
    return candles
