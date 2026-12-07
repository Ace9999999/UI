package com.ace999.trading.repository;
import com.ace999.trading.domain.*;import jakarta.persistence.LockModeType;import org.springframework.data.jpa.repository.*;import org.springframework.data.repository.query.Param;import java.util.*;
public interface AccountRepository extends JpaRepository<AccountEntity,UUID> { @Lock(LockModeType.PESSIMISTIC_WRITE) @Query("select a from AccountEntity a where a.id=:id") Optional<AccountEntity> lockById(@Param("id") UUID id); List<AccountEntity> findByUserId(UUID userId); List<AccountEntity> findByUserIdOrderByAccountKindAscCurrencyAsc(UUID userId); }
