package com.ace999.trading.repository;

import com.ace999.trading.domain.OrderAmendmentEntity;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;
import java.util.UUID;

public interface OrderAmendmentRepository extends JpaRepository<OrderAmendmentEntity, UUID> {
    Optional<OrderAmendmentEntity> findByUserIdAndIdempotencyKey(UUID userId, String idempotencyKey);
}
