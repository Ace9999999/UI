package com.ace999.trading.api;

import com.ace999.trading.domain.AccountTransferEntity;
import com.ace999.trading.domain.PaymentDepositEntity;
import com.ace999.trading.domain.PayoutWithdrawalEntity;
import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.service.AccountTransferService;
import com.ace999.trading.service.ManualFundingService;
import com.ace999.trading.service.PaymentService;
import com.ace999.trading.service.WithdrawalService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import java.math.BigDecimal;
import java.util.List;
import java.util.UUID;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1")
public class FundingController {
    private final PaymentService payments;
    private final AccountTransferService transfers;
    private final ManualFundingService manual;
    private final WithdrawalService withdrawals;

    public FundingController(PaymentService payments, AccountTransferService transfers,
                             ManualFundingService manual, WithdrawalService withdrawals) {
        this.payments = payments;
        this.transfers = transfers;
        this.manual = manual;
        this.withdrawals = withdrawals;
    }

    public record CreateDepositRequest(@NotNull UUID accountId, @NotNull @Positive BigDecimal amount,
                                       @NotBlank String idempotencyKey) {}
    public record TransferRequest(@NotNull UUID sourceAccountId, @NotNull UUID targetAccountId,
                                 @NotNull @Positive BigDecimal amount, @NotBlank String idempotencyKey) {}
    public record AdminAction(String manualReference, @NotBlank String reason) {}
    public record CreateWithdrawal(@NotNull UUID accountId, @NotNull UUID destinationId,
                                   @NotNull @Positive BigDecimal amount, @NotBlank String idempotencyKey) {}
    public record Reason(@NotBlank String reason) {}
    public record ManualReferenceAction(@NotBlank String manualReference, @NotBlank String reason) {}
    public record WithdrawalAvailability(boolean enabled) {}

    @PostMapping("/payments/deposits")
    public ApiResponse<PaymentDepositEntity> createDeposit(@Valid @RequestBody CreateDepositRequest request,
                                                             HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.DEPOSIT_CREATE.name());
        return ApiResponse.success(payments.createDeposit(new PaymentService.CreateDeposit(
                principal.userId(), request.accountId(), request.amount(), request.idempotencyKey(), principal.userId())));
    }

    @GetMapping("/payments/deposits")
    public ApiResponse<List<PaymentDepositEntity>> deposits(HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.DEPOSIT_READ.name());
        return ApiResponse.success(manual.ownDeposits(principal.userId()));
    }

    @GetMapping("/payments/deposits/{id}")
    public ApiResponse<PaymentDepositEntity> deposit(@PathVariable UUID id, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.DEPOSIT_READ.name());
        return ApiResponse.success(manual.ownDeposit(principal.userId(), id));
    }

    @GetMapping("/funding/payout-destinations")
    public ApiResponse<List<WithdrawalService.Destination>> payoutDestinations(HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.principal(request);
        return ApiResponse.success(withdrawals.destinations(principal.userId()));
    }

    @GetMapping("/funding/withdrawal-status")
    public ApiResponse<WithdrawalAvailability> withdrawalStatus(HttpServletRequest request) {
        AuthContext.principal(request);
        return ApiResponse.success(new WithdrawalAvailability(withdrawals.isEnabled()));
    }

    @PostMapping("/withdrawals")
    public ApiResponse<PayoutWithdrawalEntity> createWithdrawal(@Valid @RequestBody CreateWithdrawal request,
                                                                 HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.WITHDRAWAL_CREATE.name());
        return ApiResponse.success(withdrawals.create(principal.userId(), request.accountId(), request.destinationId(),
                request.amount(), request.idempotencyKey()));
    }

    @GetMapping("/withdrawals")
    public ApiResponse<List<PayoutWithdrawalEntity>> withdrawals(HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.WITHDRAWAL_READ.name());
        return ApiResponse.success(withdrawals.own(principal.userId()));
    }

    @GetMapping("/withdrawals/{id}")
    public ApiResponse<PayoutWithdrawalEntity> withdrawal(@PathVariable UUID id, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.WITHDRAWAL_READ.name());
        return ApiResponse.success(withdrawals.ownOne(principal.userId(), id));
    }

    @PostMapping("/withdrawals/{id}/cancel")
    public ApiResponse<PayoutWithdrawalEntity> cancelWithdrawal(@PathVariable UUID id, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.WITHDRAWAL_CANCEL.name());
        return ApiResponse.success(withdrawals.userCancel(principal.userId(), id));
    }

    @GetMapping("/admin/funding/withdrawals")
    public ApiResponse<List<PayoutWithdrawalEntity>> withdrawalQueue(HttpServletRequest request) {
        requireFundingAdmin(request);
        return ApiResponse.success(withdrawals.queue());
    }

    @PostMapping("/admin/funding/withdrawals/{id}/approve")
    public ApiResponse<PayoutWithdrawalEntity> withdrawalApprove(@PathVariable UUID id,
            @Valid @RequestBody Reason request, HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.FUNDING_SETTLE.name());
        return ApiResponse.success(withdrawals.action(id, principal.userId(), "approve", request.reason(), null));
    }

    @PostMapping("/admin/funding/withdrawals/{id}/reject")
    public ApiResponse<PayoutWithdrawalEntity> withdrawalReject(@PathVariable UUID id,
            @Valid @RequestBody Reason request, HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.FUNDING_REVIEW.name());
        return ApiResponse.success(withdrawals.action(id, principal.userId(), "reject", request.reason(), null));
    }

    @PostMapping("/admin/funding/withdrawals/{id}/process")
    public ApiResponse<PayoutWithdrawalEntity> withdrawalProcess(@PathVariable UUID id,
            @Valid @RequestBody Reason request, HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.FUNDING_SETTLE.name());
        return ApiResponse.success(withdrawals.action(id, principal.userId(), "process", request.reason(), null));
    }

    @PostMapping("/admin/funding/withdrawals/{id}/complete")
    public ApiResponse<PayoutWithdrawalEntity> withdrawalComplete(@PathVariable UUID id,
            @Valid @RequestBody ManualReferenceAction request, HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.FUNDING_SETTLE.name());
        return ApiResponse.success(withdrawals.action(id, principal.userId(), "complete", request.reason(), request.manualReference()));
    }

    @PostMapping("/admin/funding/withdrawals/{id}/fail")
    public ApiResponse<PayoutWithdrawalEntity> withdrawalFail(@PathVariable UUID id,
            @Valid @RequestBody ManualReferenceAction request, HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.FUNDING_SETTLE.name());
        return ApiResponse.success(withdrawals.action(id, principal.userId(), "fail", request.reason(), request.manualReference()));
    }

    @GetMapping("/admin/funding/deposits")
    public ApiResponse<List<PaymentDepositEntity>> depositQueue(HttpServletRequest request) {
        requireFundingAdmin(request);
        return ApiResponse.success(manual.queue());
    }

    @PostMapping("/admin/funding/deposits/{id}/receive")
    public ApiResponse<PaymentDepositEntity> receive(@PathVariable UUID id, @Valid @RequestBody AdminAction request,
                                                       HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.FUNDING_REVIEW.name());
        return ApiResponse.success(manual.receive(id, principal.userId(), request.manualReference(), request.reason()));
    }

    @PostMapping("/admin/funding/deposits/{id}/approve")
    public ApiResponse<PaymentDepositEntity> approve(@PathVariable UUID id, @Valid @RequestBody AdminAction request,
                                                       HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.FUNDING_SETTLE.name());
        return ApiResponse.success(manual.approve(id, principal.userId(), request.manualReference(), request.reason()));
    }

    @PostMapping("/admin/funding/deposits/{id}/reject")
    public ApiResponse<PaymentDepositEntity> reject(@PathVariable UUID id, @Valid @RequestBody AdminAction request,
                                                      HttpServletRequest servletRequest) {
        AuthPrincipal principal = AuthContext.require(servletRequest, PermissionCode.FUNDING_REVIEW.name());
        return ApiResponse.success(manual.reject(id, principal.userId(), request.manualReference(), request.reason()));
    }

    private void requireFundingAdmin(HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.principal(request);
        if (!principal.has(PermissionCode.FUNDING_REVIEW.name())) {
            AuthContext.require(request, PermissionCode.FUNDING_SETTLE.name());
        }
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
