package com.ace999.trading.repository;
import com.ace999.trading.domain.LedgerEntryEntity;import org.springframework.data.jpa.repository.JpaRepository;import java.util.*;
public interface LedgerRepository extends JpaRepository<LedgerEntryEntity,UUID> { List<LedgerEntryEntity> findByUserIdOrderByCreatedAtDesc(UUID userId); boolean existsByBusinessIdAndTypeAndDirection(UUID businessId,com.ace999.trading.domain.Enums.LedgerType type,com.ace999.trading.domain.Enums.Direction direction); }
