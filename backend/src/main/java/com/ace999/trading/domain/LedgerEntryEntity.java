package com.ace999.trading.domain;

import jakarta.persistence.*;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity @Table(name="fund_ledger",uniqueConstraints=@UniqueConstraint(name="uq_ledger_business",columnNames={"business_id","type","direction"}))
public class LedgerEntryEntity {
 @Id private UUID id; @Column(name="user_id",nullable=false) private UUID userId; @Column(name="account_id",nullable=false) private UUID accountId; @Enumerated(EnumType.STRING) @Column(nullable=false,length=8) private Enums.Currency currency; @Enumerated(EnumType.STRING) @Column(nullable=false,length=32) private Enums.LedgerType type; @Enumerated(EnumType.STRING) @Column(nullable=false,length=12) private Enums.Direction direction; @Column(nullable=false,precision=24,scale=8) private BigDecimal amount; @Column(nullable=false,precision=24,scale=8) private BigDecimal fee; @Column(name="balance_before",nullable=false,precision=24,scale=8) private BigDecimal before; @Column(name="balance_after",nullable=false,precision=24,scale=8) private BigDecimal after; @Column(name="business_id",nullable=false) private UUID businessId; @Column(name="business_type",nullable=false,length=32) private String businessType; @Column(nullable=false,length=20) private String status; @Column(name="operator_id") private UUID operatorId; @Column(name="created_at",nullable=false) private Instant createdAt=Instant.now();
 protected LedgerEntryEntity() {}
 public LedgerEntryEntity(UUID id,UUID userId,UUID accountId,Enums.Currency currency,Enums.LedgerType type,Enums.Direction direction,BigDecimal amount,BigDecimal fee,BigDecimal before,BigDecimal after,UUID businessId,String businessType,String status,UUID operatorId){this.id=id;this.userId=userId;this.accountId=accountId;this.currency=currency;this.type=type;this.direction=direction;this.amount=amount;this.fee=fee;this.before=before;this.after=after;this.businessId=businessId;this.businessType=businessType;this.status=status;this.operatorId=operatorId;}
 public UUID getId(){return id;} public UUID getUserId(){return userId;} public UUID getAccountId(){return accountId;} public Enums.Currency getCurrency(){return currency;} public Enums.LedgerType getType(){return type;} public Enums.Direction getDirection(){return direction;} public BigDecimal getAmount(){return amount;} public BigDecimal getFee(){return fee;} public BigDecimal getBefore(){return before;} public BigDecimal getAfter(){return after;} public UUID getBusinessId(){return businessId;} public Instant getCreatedAt(){return createdAt;}
}
