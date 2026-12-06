package com.ace999.trading.repository;
import com.ace999.trading.domain.AppUserEntity;import org.springframework.data.jpa.repository.JpaRepository;import java.util.UUID;
public interface UserRepository extends JpaRepository<AppUserEntity,UUID> {}
