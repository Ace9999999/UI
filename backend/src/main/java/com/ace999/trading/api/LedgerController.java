package com.ace999.trading.api;

import com.ace999.trading.domain.LedgerEntryEntity;
import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.repository.LedgerRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/users/{userId}/ledger")
public class LedgerController {
    private final LedgerRepository repo;

    public LedgerController(LedgerRepository repo) {
        this.repo = repo;
    }

    @GetMapping
    public ApiResponse<List<LedgerEntryEntity>> list(@PathVariable UUID userId, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.LEDGER_READ.name());
        if (!userId.equals(principal.userId())) {
            throw BusinessException.notFound("流水记录不存在");
        }
        return ApiResponse.success(repo.findByUserIdOrderByCreatedAtDesc(principal.userId()));
    }
}
