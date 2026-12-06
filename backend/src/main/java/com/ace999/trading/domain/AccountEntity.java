package com.ace999.trading.domain;

import jakarta.persistence.*;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

@Entity @Table(name="cash_account",uniqueConstraints=@UniqueConstraint(name="uq_account_user_currency_kind",columnNames={"user_id","currency","account_kind"}))
public class AccountEntity {
 @Id private UUID id; @Column(name="user_id",nullable=false) private UUID userId; @Enumerated(EnumType.STRING) @Column(nullable=false,length=8) private Enums.Currency currency; @Enumerated(EnumType.STRING) @Column(name="account_kind",nullable=false,length=16) private AccountKind accountKind=AccountKind.GENERAL; @Column(name="available_balance",precision=24,scale=8,nullable=false) private BigDecimal available=BigDecimal.ZERO; @Column(name="frozen_balance",precision=24,scale=8,nullable=false) private BigDecimal frozen=BigDecimal.ZERO; @Column(name="occupied_balance",precision=24,scale=8,nullable=false) private BigDecimal occupied=BigDecimal.ZERO; @Column(name="updated_at",nullable=false) private Instant updatedAt=Instant.now(); @Version private long version;
 protected AccountEntity() {}
 public AccountEntity(UUID id,UUID userId,Enums.Currency currency,BigDecimal available){this(id,userId,currency,AccountKind.GENERAL,available);}
 public AccountEntity(UUID id,UUID userId,Enums.Currency currency,AccountKind accountKind,BigDecimal available){this.id=id;this.userId=userId;this.currency=currency;this.accountKind=accountKind;this.available=available;this.updatedAt=Instant.now();}
 public UUID getId(){return id;} public UUID getUserId(){return userId;} public Enums.Currency getCurrency(){return currency;} public AccountKind getAccountKind(){return accountKind;} public BigDecimal getAvailable(){return available;} public BigDecimal getFrozen(){return frozen;} public BigDecimal getOccupied(){return occupied;} public BigDecimal getTotal(){return available.add(frozen).add(occupied);} public Instant getUpdatedAt(){return updatedAt;}
 public BigDecimal freeze(BigDecimal n){requirePositive(n);if(available.compareTo(n)<0)throw new IllegalStateException("可用余额不足");BigDecimal before=available;available=available.subtract(n);frozen=frozen.add(n);touch();return before;}
 public BigDecimal unfreeze(BigDecimal n){requirePositive(n);if(frozen.compareTo(n)<0)throw new IllegalStateException("冻结余额不足");BigDecimal before=available;frozen=frozen.subtract(n);available=available.add(n);touch();return before;}
 public BigDecimal debitFrozen(BigDecimal n){requirePositive(n);if(frozen.compareTo(n)<0)throw new IllegalStateException("冻结余额不足");BigDecimal before=getTotal();frozen=frozen.subtract(n);touch();return before;}
 public BigDecimal credit(BigDecimal n){requirePositive(n);BigDecimal before=available;available=available.add(n);touch();return before;}
 private void touch(){updatedAt=Instant.now();} private void requirePositive(BigDecimal n){if(n==null||n.signum()<=0)throw new IllegalArgumentException("金额必须大于 0");}
}
