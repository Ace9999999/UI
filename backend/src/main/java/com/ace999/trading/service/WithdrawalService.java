package com.ace999.trading.service;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AccountKind;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.FundingStateMachine;
import com.ace999.trading.domain.PayoutWithdrawalEntity;
import com.ace999.trading.identity.entity.UserStatus;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.PayoutWithdrawalRepository;
import com.ace999.trading.repository.UserRepository;
import jakarta.annotation.PostConstruct;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class WithdrawalService {
    private final PayoutWithdrawalRepository withdrawals;
    private final AccountRepository accounts;
    private final UserRepository users;
    private final LedgerService ledger;
    private final JdbcTemplate jdbc;
    private final boolean enabled;
    private final BigDecimal feeRate;
    private final BigDecimal fixedFee;
    private final String feeRateConfig;
    private final String fixedFeeConfig;
    private final BigDecimal minAmount;
    private final BigDecimal maxAmount;
    private final BigDecimal dailyLimit;

    public WithdrawalService(PayoutWithdrawalRepository withdrawals, AccountRepository accounts,
                             UserRepository users, LedgerService ledger, JdbcTemplate jdbc,
                             @Value("${app.withdrawal.enabled:false}") boolean enabled,
                             @Value("${app.withdrawal.fee-rate:}") String feeRateConfig,
                             @Value("${app.withdrawal.fixed-fee:}") String fixedFeeConfig,
                             @Value("${app.withdrawal.min-amount:0.01}") BigDecimal minAmount,
                             @Value("${app.withdrawal.max-amount:0}") BigDecimal maxAmount,
                             @Value("${app.withdrawal.daily-limit:0}") BigDecimal dailyLimit) {
        this.withdrawals = withdrawals;
        this.accounts = accounts;
        this.users = users;
        this.ledger = ledger;
        this.jdbc = jdbc;
        this.enabled = enabled;
        this.feeRateConfig = feeRateConfig;
        this.fixedFeeConfig = fixedFeeConfig;
        this.feeRate = parseFee(feeRateConfig);
        this.fixedFee = parseFee(fixedFeeConfig);
        this.minAmount = minAmount;
        this.maxAmount = maxAmount;
        this.dailyLimit = dailyLimit;
    }

    @PostConstruct
    void validateConfiguration() {
        if (enabled && (feeRateConfig.isBlank() || fixedFeeConfig.isBlank())) {
            throw new IllegalStateException("启用提现前必须显式配置费率和固定手续费（可显式配置为 0）");
        }
        if (feeRate.signum() < 0 || feeRate.compareTo(BigDecimal.ONE) > 0 || fixedFee.signum() < 0
                || minAmount.signum() <= 0) {
            throw new IllegalStateException("提现费率、固定手续费或最小金额配置不合法");
        }
        if (enabled && (maxAmount.signum() <= 0 || dailyLimit.signum() <= 0
                || maxAmount.compareTo(minAmount) < 0)) {
            throw new IllegalStateException("启用提现前必须配置有效的单笔上限和每日限额");
        }
    }

    private static BigDecimal parseFee(String raw) {
        if (raw == null || raw.isBlank()) return BigDecimal.ZERO;
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw new IllegalStateException("提现费用配置必须为有效十进制数", ex);
        }
    }

    public boolean isEnabled() { return enabled; }

    public record Destination(UUID id, String type, String currency, String label) {}

    @Transactional(readOnly = true)
    public List<Destination> destinations(UUID userId) {
        List<Destination> result = new ArrayList<>();
        result.addAll(jdbc.query(
                "select id, currency, last4 from bank_card where user_id=? and ownership_verified=true and status='ACTIVE'",
                (rs, row) -> new Destination((UUID) rs.getObject("id"), "bank_card", rs.getString("currency"),
                        "银行卡 ·•••• " + rs.getString("last4")), userId));
        result.addAll(jdbc.query(
                "select id, currency, network from wallet_address where user_id=? and status in ('ACTIVE','VERIFIED')",
                (rs, row) -> new Destination((UUID) rs.getObject("id"), "wallet_address", rs.getString("currency"),
                        "钱包 · " + rs.getString("network")), userId));
        return List.copyOf(result);
    }

    @Transactional
    public PayoutWithdrawalEntity create(UUID userId, UUID accountId, UUID destinationId,
                                         BigDecimal amount, String idempotencyKey) {
        if (!enabled) throw BusinessException.conflict("提现功能当前关闭");
        validateRequest(amount, idempotencyKey);

        AppUserEntity user = users.lockById(userId).orElseThrow(() -> BusinessException.notFound("用户不存在"));
        PayoutWithdrawalEntity existing = withdrawals.findByIdempotencyKey(idempotencyKey).orElse(null);
        if (existing != null) {
            checkReplay(existing, userId, accountId, destinationId, amount);
            return existing;
        }
        if (UserStatus.valueOf(user.getStatus().name()) != UserStatus.ACTIVE) {
            throw BusinessException.invalid("账户状态未满足提现条件，需完成实名认证并处于正常状态");
        }

        AccountEntity account = accounts.lockById(accountId)
                .orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
        if (!account.getUserId().equals(userId)) throw BusinessException.notFound("资金账户不存在");
        if (account.getAccountKind() == AccountKind.TRADING) {
            throw BusinessException.invalid("提现仅支持主账户或普通资金账户");
        }
        int scale = account.getCurrency() == Enums.Currency.USDT ? 8 : 2;
        if (amount.stripTrailingZeros().scale() > scale) {
            throw BusinessException.invalid("提现金额精度不符合币种最小单位");
        }
        if (amount.compareTo(minAmount) < 0 || amount.compareTo(maxAmount) > 0) {
            throw BusinessException.invalid("提现金额超出服务端配置的单笔范围");
        }

        Destination destination = destinations(userId).stream()
                .filter(item -> item.id().equals(destinationId))
                .findFirst().orElseThrow(() -> BusinessException.invalid("没有本人已验证且有效的提现目的地"));
        if (!account.getCurrency().name().equals(destination.currency())) {
            throw BusinessException.invalid("提现账户与提现目的地币种不一致");
        }

        Instant since = Instant.now().minusSeconds(24 * 60 * 60);
        BigDecimal usedInLast24Hours = jdbc.queryForObject(
                "select coalesce(sum(amount + fee), 0) from payout_withdrawal "
                        + "where user_id=? and currency=? and created_at>=? and status not in ('REJECTED','CANCELLED','FAILED')",
                BigDecimal.class, userId, account.getCurrency().name(), Timestamp.from(since));
        if (usedInLast24Hours == null) usedInLast24Hours = BigDecimal.ZERO;

        BigDecimal fee = amount.multiply(feeRate).add(fixedFee).setScale(scale, RoundingMode.HALF_UP);
        if (usedInLast24Hours.add(amount).add(fee).compareTo(dailyLimit) > 0) {
            throw BusinessException.invalid("超过服务端配置的滚动 24 小时提现限额");
        }

        PayoutWithdrawalEntity withdrawal = new PayoutWithdrawalEntity(UUID.randomUUID(), userId, accountId,
                account.getCurrency(), amount, fee, destinationId, idempotencyKey);
        withdrawal = withdrawals.saveAndFlush(withdrawal);
        ledger.freeze(account, amount.add(fee), Enums.LedgerType.WITHDRAWAL,
                withdrawal.getId(), "WITHDRAWAL", userId);
        withdrawal.transition(Enums.WithdrawalStatus.PENDING_REVIEW, userId, null);
        return withdrawal;
    }

    private void validateRequest(BigDecimal amount, String key) {
        if (amount == null || amount.signum() <= 0 || amount.stripTrailingZeros().scale() > 8) {
            throw BusinessException.invalid("提现金额必须大于 0 且最多支持 8 位小数");
        }
        if (key == null || key.isBlank() || key.length() > 128) {
            throw BusinessException.invalid("提现幂等键无效");
        }
    }

    private void checkReplay(PayoutWithdrawalEntity existing, UUID userId, UUID accountId,
                             UUID destinationId, BigDecimal amount) {
        if (!existing.getUserId().equals(userId) || !existing.getAccountId().equals(accountId)
                || !existing.getDestinationId().equals(destinationId)
                || existing.getAmount().compareTo(amount) != 0) {
            throw BusinessException.conflict("相同幂等键对应不同提现请求");
        }
    }

    @Transactional(readOnly = true)
    public List<PayoutWithdrawalEntity> own(UUID userId) {
        return withdrawals.findTop100ByUserIdOrderByCreatedAtDesc(userId);
    }

    @Transactional(readOnly = true)
    public PayoutWithdrawalEntity ownOne(UUID userId, UUID id) {
        return withdrawals.findByIdAndUserId(id, userId)
                .orElseThrow(() -> BusinessException.notFound("提现记录不存在"));
    }

    @Transactional(readOnly = true)
    public List<PayoutWithdrawalEntity> queue() {
        return withdrawals.findTop100ByStatusInOrderByCreatedAtAsc(List.of(
                Enums.WithdrawalStatus.PENDING_REVIEW, Enums.WithdrawalStatus.APPROVED,
                Enums.WithdrawalStatus.PROCESSING));
    }

    @Transactional
    public PayoutWithdrawalEntity userCancel(UUID userId, UUID id) {
        PayoutWithdrawalEntity withdrawal = lock(id);
        if (!withdrawal.getUserId().equals(userId)) throw BusinessException.notFound("提现记录不存在");
        if (withdrawal.getStatus() == Enums.WithdrawalStatus.CANCELLED) return withdrawal;
        change(withdrawal, Enums.WithdrawalStatus.CANCELLED, userId, "用户取消提现", null, false);
        return withdrawal;
    }

    @Transactional
    public PayoutWithdrawalEntity action(UUID id, UUID operator, String action, String reason, String reference) {
        if (reason == null || reason.isBlank() || reason.length() > 500) {
            throw BusinessException.invalid("人工操作原因必填，且不能超过 500 个字符");
        }
        if (("complete".equals(action) || "fail".equals(action))
                && (reference == null || reference.isBlank() || reference.length() > 128)) {
            throw BusinessException.invalid("出款参考号必填，且不能超过 128 个字符");
        }
        Enums.WithdrawalStatus target = switch (action) {
            case "approve" -> Enums.WithdrawalStatus.APPROVED;
            case "reject" -> Enums.WithdrawalStatus.REJECTED;
            case "process" -> Enums.WithdrawalStatus.PROCESSING;
            case "complete" -> Enums.WithdrawalStatus.COMPLETED;
            case "fail" -> Enums.WithdrawalStatus.FAILED;
            default -> throw BusinessException.invalid("未知的提现审核动作");
        };
        PayoutWithdrawalEntity withdrawal = lock(id);
        if (withdrawal.getStatus() == target) {
            if ((target == Enums.WithdrawalStatus.COMPLETED || target == Enums.WithdrawalStatus.FAILED)
                    && !Objects.equals(withdrawal.getManualReference(), reference)) {
                throw BusinessException.conflict("重复结算请求的人工参考号与原记录不一致");
            }
            return withdrawal;
        }
        boolean release = target == Enums.WithdrawalStatus.REJECTED || target == Enums.WithdrawalStatus.FAILED;
        change(withdrawal, target, operator, reason, reference, "WITHDRAWAL_" + action.toUpperCase(), true, release);
        return withdrawal;
    }

    private void change(PayoutWithdrawalEntity withdrawal, Enums.WithdrawalStatus target, UUID operator,
                        String reason, String reference, boolean adminAction) {
        change(withdrawal, target, operator, reason, reference, "WITHDRAWAL_" + target.name(), adminAction,
                target == Enums.WithdrawalStatus.CANCELLED || target == Enums.WithdrawalStatus.REJECTED
                        || target == Enums.WithdrawalStatus.FAILED);
    }

    private void change(PayoutWithdrawalEntity withdrawal, Enums.WithdrawalStatus target, UUID operator,
                        String reason, String reference, String action, boolean adminAction, boolean release) {
        Enums.WithdrawalStatus before = withdrawal.getStatus();
        FundingStateMachine.require(before, target);
        if (release || target == Enums.WithdrawalStatus.COMPLETED) {
            AccountEntity account = accounts.lockById(withdrawal.getAccountId())
                    .orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
            if (release) {
                ledger.unfreeze(account, withdrawal.getAmount().add(withdrawal.getFee()),
                        Enums.LedgerType.WITHDRAWAL, withdrawal.getId(), "WITHDRAWAL", operator);
            } else {
                ledger.debitFrozen(account, withdrawal.getAmount(), withdrawal.getFee(),
                        Enums.LedgerType.WITHDRAWAL, withdrawal.getId(), "WITHDRAWAL", operator);
            }
        }
        withdrawal.transition(target, operator, reference);
        if (adminAction) audit(operator, withdrawal, action, before, target, reason, reference);
    }

    private void audit(UUID operator, PayoutWithdrawalEntity withdrawal, String action,
                       Enums.WithdrawalStatus before, Enums.WithdrawalStatus after,
                       String reason, String reference) {
        String auditReason = reference == null ? reason : reason + " | 人工出款参考号：" + reference;
        if (auditReason.length() > 500) auditReason = auditReason.substring(0, 500);
        jdbc.update("insert into admin_audit(id,operator_id,action,target_type,target_id,before_json,after_json,reason,created_at) "
                        + "values(?,?,?,?,?,?,?,?,?)",
                UUID.randomUUID(), operator.toString(), action, "payout_withdrawal", withdrawal.getId().toString(),
                "{\"status\":\"" + before.name() + "\"}", "{\"status\":\"" + after.name() + "\"}",
                auditReason, Timestamp.from(Instant.now()));
    }

    private PayoutWithdrawalEntity lock(UUID id) {
        return withdrawals.lockById(id).orElseThrow(() -> BusinessException.notFound("提现记录不存在"));
    }
}
