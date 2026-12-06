package com.ace999.trading.repository;

import com.ace999.trading.domain.TradeExecutionEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import java.math.BigDecimal;
import java.util.UUID;

public interface TradeExecutionRepository extends JpaRepository<TradeExecutionEntity, UUID> {
    @Query("select coalesce(sum(e.gross), 0) from TradeExecutionEntity e where e.orderId = :orderId")
    BigDecimal sumGrossByOrderId(@Param("orderId") UUID orderId);
}
