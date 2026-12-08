package com.ace999.trading.service;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.PaymentDepositEntity;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.PaymentDepositRepository;
import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Objects;
import java.util.UUID;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class ManualFundingService {
    private final PaymentDepositRepository deposits;
    private final AccountRepository accounts;
    private final LedgerService ledger;
    private final JdbcTemplate jdbc;

    public ManualFundingService(PaymentDepositRepository deposits, AccountRepository accounts,
                                LedgerService ledger, JdbcTemplate jdbc) {
        this.deposits = deposits;
        this.accounts = accounts;
        this.ledger = ledger;
        this.jdbc = jdbc;
    }

    @Transactional(readOnly = true)
    public List<PaymentDepositEntity> ownDeposits(UUID userId) {
        return deposits.findTop100ByUserIdOrderByCreatedAtDesc(userId);
    }

    @Transactional(readOnly = true)
    public PaymentDepositEntity ownDeposit(UUID userId, UUID id) {
        return deposits.findByIdAndUserId(id, userId)
                .orElseThrow(() -> BusinessException.notFound("充值记录不存在"));
    }

    @Transactional(readOnly = true)
    public List<PaymentDepositEntity> queue() {
        return deposits.findTop100ByStatusInOrderByCreatedAtAsc(List.of(
                Enums.DepositStatus.WAITING_PAYMENT, Enums.DepositStatus.PAYMENT_RECEIVED,
                Enums.DepositStatus.PENDING_REVIEW, Enums.DepositStatus.APPROVED));
    }

    @Transactional
    public PaymentDepositEntity receive(UUID id, UUID operator, String reference, String reason) {
        requireAdminInput(operator, reference, reason);
        requireManualReference(reference);
        PaymentDepositEntity deposit = locked(id);
        ensureReferenceAvailable(id, reference);
        if (deposit.getStatus() == Enums.DepositStatus.PENDING_REVIEW
                && Objects.equals(deposit.getManualReference(), reference)) return deposit;
        Enums.DepositStatus before = deposit.getStatus();
        deposit.receive(reference);
        audit(operator, id, "DEPOSIT_RECEIVE", before, deposit.getStatus(), reason, reference);
        return deposit;
    }

    @Transactional
    public PaymentDepositEntity approve(UUID id, UUID operator, String reference, String reason) {
        requireAdminInput(operator, reference, reason);
        requireManualReference(reference);
        PaymentDepositEntity deposit = locked(id);
        if (deposit.getStatus() == Enums.DepositStatus.COMPLETED) {
            if (!Objects.equals(deposit.getManualReference(), reference)) {
                throw BusinessException.conflict("重复入账请求的人工参考号与原记录不一致");
            }
            return deposit;
        }
        ensureReferenceAvailable(id, reference);
        if (!Objects.equals(deposit.getManualReference(), reference)) {
            throw BusinessException.conflict("审核参考号必须与已核实收款参考号一致");
        }
        Enums.DepositStatus before = deposit.getStatus();
        deposit.approve();
        deposit.settle();

        AccountEntity account = accounts.lockById(deposit.getAccountId())
                .orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
        if (!account.getUserId().equals(deposit.getUserId()) || account.getCurrency() != deposit.getCurrency()) {
            throw BusinessException.conflict("充值账户信息不匹配");
        }
        ledger.credit(account, deposit.getAmount(), BigDecimal.ZERO,
                Enums.LedgerType.DEPOSIT, deposit.getId(), "DEPOSIT", operator);
        audit(operator, id, "DEPOSIT_APPROVE", before, deposit.getStatus(), reason, reference);
        return deposit;
    }

    @Transactional
    public PaymentDepositEntity reject(UUID id, UUID operator, String reference, String reason) {
        requireAdminInput(operator, reference, reason);
        PaymentDepositEntity deposit = locked(id);
        if (deposit.getStatus() == Enums.DepositStatus.REJECTED) {
            if (!Objects.equals(deposit.getManualReference(), reference)) {
                throw BusinessException.conflict("重复拒绝请求的人工参考号与原记录不一致");
            }
            return deposit;
        }
        ensureReferenceAvailable(id, reference);
        if (deposit.getStatus() == Enums.DepositStatus.PENDING_REVIEW
                && !Objects.equals(deposit.getManualReference(), reference)) {
            throw BusinessException.conflict("拒绝参考号必须与已核实收款参考号一致");
        }
        Enums.DepositStatus before = deposit.getStatus();
        deposit.rejectManual(reference);
        audit(operator, id, "DEPOSIT_REJECT", before, deposit.getStatus(), reason, reference);
        return deposit;
    }

    private void requireAdminInput(UUID operator, String reference, String reason) {
        if (operator == null) throw BusinessException.invalid("缺少当前管理员身份");
        if (reason == null || reason.isBlank() || reason.length() > 500) {
            throw BusinessException.invalid("人工操作原因必填且不能超过 500 个字符");
        }
        if (reference != null && reference.length() > 128) {
            throw BusinessException.invalid("人工核验参考号不能超过 128 个字符");
        }
    }

    private void requireManualReference(String reference) {
        if (reference == null || reference.isBlank()) {
            throw BusinessException.invalid("人工核验参考号必填");
        }
    }

    private void ensureReferenceAvailable(UUID depositId, String reference) {
        if (reference == null || reference.isBlank()) return;
        Integer duplicates = jdbc.queryForObject(
                "select count(*) from payment_deposit where manual_reference=? and id<>?",
                Integer.class, reference, depositId);
        if (duplicates != null && duplicates > 0) {
            throw BusinessException.conflict("该人工收款参考号已关联其他充值记录，不能重复入账");
        }
    }

    private PaymentDepositEntity locked(UUID id) {
        return deposits.lockById(id).orElseThrow(() -> BusinessException.notFound("充值记录不存在"));
    }

    private void audit(UUID operator, UUID id, String action, Enums.DepositStatus before,
                       Enums.DepositStatus after, String reason, String reference) {
        String auditReason = reference == null ? reason : reason + " | 人工核验参考号: " + reference;
        if (auditReason.length() > 500) auditReason = auditReason.substring(0, 500);
        jdbc.update("insert into admin_audit(id,operator_id,action,target_type,target_id,before_json,after_json,reason,created_at) "
                        + "values(?,?,?,?,?,?,?,?,?)",
                UUID.randomUUID(), operator.toString(), action, "payment_deposit", id.toString(),
                "{\"status\":\"" + before.name() + "\"}", "{\"status\":\"" + after.name() + "\"}",
                auditReason, Timestamp.from(Instant.now()));
    }
}
