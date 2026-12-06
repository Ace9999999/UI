package com.ace999.trading.identity.repository;

import com.ace999.trading.identity.entity.AuthSession;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

public interface AuthSessionRepository extends JpaRepository<AuthSession, UUID> {
    @Query("select s from AuthSession s where s.accessTokenHash=:hash and s.revoked=false")
    Optional<AuthSession> findActiveByAccessHash(@Param("hash") String hash);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select s from AuthSession s where s.refreshTokenHash=:hash and s.revoked=false")
    Optional<AuthSession> findActiveByRefreshHashForUpdate(@Param("hash") String hash);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select s from AuthSession s where s.accessTokenHash=:hash and s.revoked=false")
    Optional<AuthSession> findActiveByAccessHashForUpdate(@Param("hash") String hash);

    List<AuthSession> findByUserIdAndRevokedFalse(UUID userId);
}
