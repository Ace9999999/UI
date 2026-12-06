package com.ace999.trading.domain;

import jakarta.persistence.*;
import java.time.Instant;
import java.util.UUID;

@Entity @Table(name="app_user")
public class AppUserEntity {
 @Id private UUID id; @Column(nullable=false,unique=true) private String email; @Enumerated(EnumType.STRING) @Column(nullable=false) private Enums.UserStatus status; @Column(nullable=false) private boolean tradePermission; @Column(nullable=false) private String vipLevel; @Column(nullable=false) private Instant createdAt;
 protected AppUserEntity() {}
 public AppUserEntity(UUID id,String email,Enums.UserStatus status,boolean tradePermission,String vipLevel){this.id=id;this.email=email;this.status=status;this.tradePermission=tradePermission;this.vipLevel=vipLevel;this.createdAt=Instant.now();}
 public UUID getId(){return id;} public Enums.UserStatus getStatus(){return status;} public boolean canTrade(){return tradePermission&&status==Enums.UserStatus.ACTIVE;} public String getVipLevel(){return vipLevel;}
}
