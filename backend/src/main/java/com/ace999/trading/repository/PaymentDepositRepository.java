package com.ace999.trading.repository;

import com.ace999.trading.domain.PaymentDepositEntity;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import java.util.Optional;
import java.util.UUID;

public interface PaymentDepositRepository extends JpaRepository<PaymentDepositEntity, UUID> {
    Optional<PaymentDepositEntity> findByIdempotencyKey(String idempotencyKey);
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select d from PaymentDepositEntity d where d.id = :id")
    Optional<PaymentDepositEntity> lockById(@Param("id") UUID id);
}
