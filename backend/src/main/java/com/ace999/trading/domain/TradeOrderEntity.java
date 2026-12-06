package com.ace999.trading.domain;

import jakarta.persistence.*;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity @Table(name="trade_order",uniqueConstraints={@UniqueConstraint(name="uq_order_idempotency",columnNames={"user_id","idempotency_key"})})
public class TradeOrderEntity {
 @Id private UUID id; @Column(name="user_id",nullable=false) private UUID userId; @Column(name="account_id",nullable=false) private UUID accountId; @Column(nullable=false) private String symbol; @Column(nullable=false,length=8) private String market; @Enumerated(EnumType.STRING) @Column(nullable=false,length=8) private Enums.Currency currency; @Enumerated(EnumType.STRING) @Column(nullable=false,length=8) private Enums.Side side; @Enumerated(EnumType.STRING) @Column(nullable=false,length=20) private Enums.OrderType type; @Enumerated(EnumType.STRING) @Column(nullable=false,length=24) private Enums.OrderStatus status; @Column(nullable=false,precision=24,scale=8) private BigDecimal quantity; @Column(name="filled_quantity",nullable=false,precision=24,scale=8) private BigDecimal filled=BigDecimal.ZERO; @Column(precision=24,scale=8) private BigDecimal limitPrice; @Column(name="reserved_amount",nullable=false,precision=24,scale=8) private BigDecimal reserved=BigDecimal.ZERO; @Column(name="idempotency_key",nullable=false,length=128) private String idempotencyKey; @Column(name="created_at",nullable=false) private Instant createdAt=Instant.now(); @Column(name="updated_at",nullable=false) private Instant updatedAt=Instant.now(); @Column(name="operator_id") private UUID operatorId; @Version private long version;
 protected TradeOrderEntity() {}
 public TradeOrderEntity(UUID id,UUID userId,UUID accountId,String symbol,String market,Enums.Currency currency,Enums.Side side,Enums.OrderType type,BigDecimal quantity,BigDecimal limitPrice,BigDecimal reserved,String key,UUID operatorId){this.id=id;this.userId=userId;this.accountId=accountId;this.symbol=symbol;this.market=market;this.currency=currency;this.side=side;this.type=type;this.quantity=quantity;this.limitPrice=limitPrice;this.reserved=reserved;this.idempotencyKey=key;this.status=Enums.OrderStatus.CREATED;this.operatorId=operatorId;}
 public UUID getId(){return id;} public UUID getUserId(){return userId;} public UUID getAccountId(){return accountId;} public String getSymbol(){return symbol;} public Enums.Currency getCurrency(){return currency;} public Enums.Side getSide(){return side;} public Enums.OrderType getType(){return type;} public Enums.OrderStatus getStatus(){return status;} public BigDecimal getQuantity(){return quantity;} public BigDecimal getFilled(){return filled;} public BigDecimal getLimitPrice(){return limitPrice;} public BigDecimal getReserved(){return reserved;} public String getIdempotencyKey(){return idempotencyKey;}
 public void transition(Enums.OrderStatus next){OrderStateMachine.require(status,next);status=next;updatedAt=Instant.now();}
 public void fill(BigDecimal n,BigDecimal reservedConsumed){if(n.signum()<=0||filled.add(n).compareTo(quantity)>0)throw new IllegalArgumentException("成交数量超出委托剩余数量");filled=filled.add(n);reserved=reserved.subtract(reservedConsumed).max(BigDecimal.ZERO);transition(filled.compareTo(quantity)==0?Enums.OrderStatus.FILLED:Enums.OrderStatus.PARTIAL_FILLED);}
 public BigDecimal remaining(){return quantity.subtract(filled);}
 public void clearReserved(){reserved=BigDecimal.ZERO;updatedAt=Instant.now();}
}
