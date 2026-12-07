package com.ace999.trading.api;

import com.ace999.trading.domain.LedgerEntryEntity;
import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.repository.LedgerRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1")
public class LedgerController {
    private final LedgerRepository repo;

    public LedgerController(LedgerRepository repo) {
        this.repo = repo;
    }

    /** Backward-compatible route; new clients should use /users/me/ledger. */
    @GetMapping("/users/{userId}/ledger")
    public ApiResponse<List<LedgerEntryEntity>> list(@PathVariable UUID userId, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.LEDGER_READ.name());
        if (!userId.equals(principal.userId())) {
            throw BusinessException.notFound("流水记录不存在");
        }
        return ApiResponse.success(repo.findByUserIdOrderByCreatedAtDesc(principal.userId()));
    }

    @GetMapping("/users/me/ledger")
    public ApiResponse<PageResult<LedgerView>> myLedger(
            @RequestParam(name = "page", defaultValue = "0") String pageValue,
            @RequestParam(name = "size", defaultValue = "20") String sizeValue,
            HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.LEDGER_READ.name());
        int page = parseInteger(pageValue, "page");
        int size = parseInteger(sizeValue, "size");
        if (page < 0 || size < 1 || size > 100) {
            throw BusinessException.invalid("page 必须不小于 0，size 必须介于 1 到 100");
        }
        Page<LedgerEntryEntity> result = repo.findByUserIdOrderByCreatedAtDescIdDesc(
                principal.userId(), PageRequest.of(page, size));
        List<LedgerView> items = result.getContent().stream().map(LedgerView::from).toList();
        return ApiResponse.success(PageResult.of(items, result.getNumber(), result.getSize(),
                result.getTotalElements(), result.getTotalPages()));
    }

    private static int parseInteger(String value, String name) {
        try {
            return Integer.parseInt(value);
        } catch (NumberFormatException ex) {
            throw BusinessException.invalid(name + " 必须是有效整数");
        }
    }
}
