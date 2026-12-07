package com.ace999.trading.api;

import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.repository.AccountRepository;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/accounts")
public class AccountController {
    private final AccountRepository repo;

    public AccountController(AccountRepository repo) {
        this.repo = repo;
    }

    @GetMapping("/me")
    public ApiResponse<List<AccountView>> myAccounts(HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ACCOUNT_READ.name());
        List<AccountView> result = repo.findByUserIdOrderByAccountKindAscCurrencyAsc(principal.userId())
                .stream().map(AccountView::from).toList();
        return ApiResponse.success(result);
    }

    @GetMapping("/{id}")
    public ApiResponse<AccountEntity> get(@PathVariable UUID id, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ACCOUNT_READ.name());
        AccountEntity account = repo.findById(id)
                .orElseThrow(() -> BusinessException.notFound("账户不存在"));
        if (!account.getUserId().equals(principal.userId())) {
            throw BusinessException.notFound("账户不存在");
        }
        return ApiResponse.success(account);
    }

    @GetMapping("/by-user/{userId}")
    public ApiResponse<List<AccountEntity>> list(@PathVariable UUID userId, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ACCOUNT_READ.name());
        if (!userId.equals(principal.userId())) {
            throw BusinessException.notFound("用户或账户不存在");
        }
        return ApiResponse.success(repo.findByUserId(principal.userId()));
    }
}
