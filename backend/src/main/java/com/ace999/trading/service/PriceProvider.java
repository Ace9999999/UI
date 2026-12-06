package com.ace999.trading.service;
import java.math.BigDecimal;
public interface PriceProvider { Quote quote(String symbol); record Quote(String symbol,String market,com.ace999.trading.domain.Enums.Currency currency,BigDecimal lastPrice,boolean tradable,boolean marketOpen) {} }
