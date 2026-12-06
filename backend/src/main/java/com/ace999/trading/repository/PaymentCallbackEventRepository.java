package com.ace999.trading.repository;

import com.ace999.trading.domain.PaymentCallbackEventEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.UUID;

public interface PaymentCallbackEventRepository extends JpaRepository<PaymentCallbackEventEntity, String> {
    long countByDepositId(UUID depositId);
}
