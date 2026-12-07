package com.ace999.trading.repository;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.TradeOrderEntity;
import jakarta.persistence.LockModeType;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.*;
import org.springframework.data.repository.query.Param;
import java.util.*;

public interface OrderRepository extends JpaRepository<TradeOrderEntity, UUID> {
    Optional<TradeOrderEntity> findByUserIdAndIdempotencyKey(UUID userId, String key);

    Optional<TradeOrderEntity> findByIdAndUserId(UUID id, UUID userId);

    Page<TradeOrderEntity> findByUserIdOrderByCreatedAtDescIdDesc(UUID userId, Pageable pageable);

    Page<TradeOrderEntity> findByUserIdAndStatusOrderByCreatedAtDescIdDesc(
            UUID userId, Enums.OrderStatus status, Pageable pageable);

    Page<TradeOrderEntity> findByUserIdAndStatusInOrderByCreatedAtDescIdDesc(
            UUID userId, Collection<Enums.OrderStatus> statuses, Pageable pageable);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select o from TradeOrderEntity o where o.id=:id")
    Optional<TradeOrderEntity> lockById(@Param("id") UUID id);

    List<TradeOrderEntity> findByUserIdOrderByCreatedAtDesc(UUID userId);
}
