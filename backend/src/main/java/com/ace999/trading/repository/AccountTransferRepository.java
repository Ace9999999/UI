package com.ace999.trading.repository;

import com.ace999.trading.domain.AccountTransferEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.Optional;
import java.util.UUID;

public interface AccountTransferRepository extends JpaRepository<AccountTransferEntity, UUID> {
    Optional<AccountTransferEntity> findByUserIdAndIdempotencyKey(UUID userId, String idempotencyKey);
    long countByUserId(UUID userId);
}
