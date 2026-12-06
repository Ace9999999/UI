package com.ace999.trading.domain;

import jakarta.persistence.*;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity @Table(name="position",uniqueConstraints=@UniqueConstraint(name="uq_position_user_symbol",columnNames={"user_id","symbol"}))
public class PositionEntity {
 @Id private UUID id; @Column(name="user_id",nullable=false) private UUID userId; @Column(name="account_id",nullable=false) private UUID accountId; @Column(nullable=false) private String symbol; @Column(nullable=false,length=8) private String market; @Column(nullable=false,precision=24,scale=8) private BigDecimal quantity=BigDecimal.ZERO; @Column(name="available_quantity",nullable=false,precision=24,scale=8) private BigDecimal available=BigDecimal.ZERO; @Column(name="frozen_quantity",nullable=false,precision=24,scale=8) private BigDecimal frozen=BigDecimal.ZERO; @Column(name="average_price",nullable=false,precision=24,scale=8) private BigDecimal averagePrice=BigDecimal.ZERO; @Column(name="current_price",nullable=false,precision=24,scale=8) private BigDecimal currentPrice=BigDecimal.ZERO; @Column(name="market_value",nullable=false,precision=24,scale=8) private BigDecimal marketValue=BigDecimal.ZERO; @Column(name="unrealized_profit",nullable=false,precision=24,scale=8) private BigDecimal unrealized=BigDecimal.ZERO; @Column(name="realized_profit",nullable=false,precision=24,scale=8) private BigDecimal realized=BigDecimal.ZERO; @Enumerated(EnumType.STRING) @Column(nullable=false,length=8) private Enums.Currency currency; @Column(name="updated_at",nullable=false) private Instant updatedAt=Instant.now(); @Version private long version;
 protected PositionEntity() {}
 public PositionEntity(UUID id,UUID userId,UUID accountId,String symbol,String market,Enums.Currency currency){this.id=id;this.userId=userId;this.accountId=accountId;this.symbol=symbol;this.market=market;this.currency=currency;}
 public UUID getId(){return id;} public UUID getUserId(){return userId;} public UUID getAccountId(){return accountId;} public String getSymbol(){return symbol;} public BigDecimal getQuantity(){return quantity;} public BigDecimal getAvailable(){return available;} public BigDecimal getFrozen(){return frozen;} public BigDecimal getAveragePrice(){return averagePrice;} public BigDecimal getCurrentPrice(){return currentPrice;} public BigDecimal getMarketValue(){return marketValue;} public BigDecimal getUnrealized(){return unrealized;} public BigDecimal getRealized(){return realized;} public Enums.Currency getCurrency(){return currency;}
 public void freeze(BigDecimal n){if(n.signum()<=0||available.compareTo(n)<0)throw new IllegalStateException("可卖持仓不足");available=available.subtract(n);frozen=frozen.add(n);touch();}
 public void unfreeze(BigDecimal n){if(n.signum()<=0||frozen.compareTo(n)<0)throw new IllegalStateException("冻结持仓不足");frozen=frozen.subtract(n);available=available.add(n);touch();}
 public void buy(BigDecimal n,BigDecimal px,BigDecimal fee){if(n.signum()<=0||px.signum()<=0)throw new IllegalArgumentException("数量和价格必须为正数");BigDecimal oldCost=averagePrice.multiply(quantity);quantity=quantity.add(n);available=available.add(n);averagePrice=oldCost.add(px.multiply(n)).add(fee).divide(quantity,8,java.math.RoundingMode.HALF_UP);mark(px);}
 public void sellFrozen(BigDecimal n,BigDecimal px,BigDecimal fee){if(n.signum()<=0||frozen.compareTo(n)<0)throw new IllegalStateException("冻结持仓不足");quantity=quantity.subtract(n);frozen=frozen.subtract(n);realized=realized.add(px.subtract(averagePrice).multiply(n)).subtract(fee);mark(px);}
 public void updateMarketPrice(BigDecimal px){mark(px);}
 private void touch(){updatedAt=Instant.now();}
 private void mark(BigDecimal px){currentPrice=px;marketValue=quantity.multiply(px);unrealized=marketValue.subtract(quantity.multiply(averagePrice));touch();}
}
