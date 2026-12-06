package com.ace999.trading.api;

import com.ace999.trading.domain.AccountTransferEntity;
import com.ace999.trading.domain.PaymentDepositEntity;
import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.service.AccountTransferService;
import com.ace999.trading.service.PaymentService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import java.math.BigDecimal;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1")
public class FundingController {
    private final PaymentService payments;
    private final AccountTransferService transfers;

    public FundingController(PaymentService payments, AccountTransferService transfers) {
        this.payments = payments;
        this.transfers = transfers;
    }

    public record CreateDepositRequest(@NotNull UUID accountId, @NotNull @Positive BigDecimal amount,
                                       @NotBlank String idempotencyKey) {}
    public record TransferRequest(@NotNull UUID sourceAccountId, @NotNull UUID targetAccountId,
                                  @NotNull @Positive BigDecimal amount, @NotBlank String idempotencyKey) {}

    @PostMapping("/payments/deposits")
    public ApiResponse<PaymentDepositEntity> createDeposit(@Valid @RequestBody CreateDepositRequest request,
                                                            HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.DEPOSIT_CREATE.name());
        return ApiResponse.success(payments.createDeposit(new PaymentService.CreateDeposit(principal.userId(),
                request.accountId(), request.amount(), request.idempotencyKey(), principal.userId())));
    }

    @PostMapping("/accounts/transfers")
    public ApiResponse<AccountTransferEntity> transfer(@Valid @RequestBody TransferRequest request,
                                                        HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.ACCOUNT_TRANSFER.name());
        return ApiResponse.success(transfers.transfer(new AccountTransferService.Transfer(principal.userId(),
                request.sourceAccountId(), request.targetAccountId(), request.amount(), request.idempotencyKey(),
                principal.userId())));
    }
}
