package com.ace999.trading.identity.repository;

import com.ace999.trading.identity.entity.UserPermission;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

public interface UserPermissionRepository extends JpaRepository<UserPermission, UUID> {
    List<UserPermission> findByUserIdOrderByPermissionCodeAsc(UUID userId);
    Optional<UserPermission> findByUserIdAndPermissionCode(UUID userId, String permissionCode);
    boolean existsByUserIdAndPermissionCode(UUID userId, String permissionCode);
    void deleteByUserIdAndPermissionCode(UUID userId, String permissionCode);
}
