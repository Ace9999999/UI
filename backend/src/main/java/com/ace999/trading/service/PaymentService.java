package com.ace999.trading.service;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.*;
import com.ace999.trading.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.UUID;

@Service
public class PaymentService {
    private final PaymentDepositRepository deposits;
    private final PaymentCallbackEventRepository events;
    private final AccountRepository accounts;
    private final UserRepository users;
    private final LedgerService ledger;

    public PaymentService(PaymentDepositRepository deposits, PaymentCallbackEventRepository events,
                          AccountRepository accounts, UserRepository users, LedgerService ledger) {
        this.deposits = deposits; this.events = events; this.accounts = accounts; this.users = users; this.ledger = ledger;
    }

    public record CreateDeposit(UUID userId, UUID accountId, BigDecimal amount, String idempotencyKey, UUID operatorId) {}
    public record PaymentCallback(String providerEventId, UUID depositId, BigDecimal amount,
                                  Enums.Currency currency, boolean successful, String providerRef) {}

    @Transactional
    public PaymentDepositEntity createDeposit(CreateDeposit command) {
        requireKey(command.idempotencyKey());
        requirePositive(command.amount());
        var existing = deposits.findByIdempotencyKey(command.idempotencyKey());
        if (existing.isPresent()) {
            PaymentDepositEntity d = existing.get();
            if (!d.getUserId().equals(command.userId()) || !d.getAccountId().equals(command.accountId())
                    || d.getAmount().compareTo(command.amount()) != 0) throw BusinessException.conflict("相同幂等键对应不同充值请求");
            return d;
        }
        if (command.userId() == null) throw BusinessException.invalid("缺少用户编号");
        users.lockById(command.userId()).orElseThrow(() -> BusinessException.notFound("用户不存在"));
        existing = deposits.findByIdempotencyKey(command.idempotencyKey());
        if (existing.isPresent()) {
            PaymentDepositEntity d = existing.get();
            if (!d.getUserId().equals(command.userId()) || !d.getAccountId().equals(command.accountId())
                    || d.getAmount().compareTo(command.amount()) != 0) throw BusinessException.conflict("相同幂等键对应不同充值请求");
            return d;
        }
        AccountEntity account = accounts.lockById(command.accountId()).orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
        if (!account.getUserId().equals(command.userId())) throw BusinessException.invalid("账户归属错误");
        return deposits.save(new PaymentDepositEntity(UUID.randomUUID(), command.userId(), account.getId(),
                account.getCurrency(), command.amount(), command.idempotencyKey(), command.operatorId()));
    }

    @Transactional
    public PaymentDepositEntity handleCallback(PaymentCallback callback) {
        if (callback == null || callback.providerEventId() == null || callback.providerEventId().isBlank()
                || callback.providerEventId().length() > 128 || callback.depositId() == null
                || callback.currency() == null || callback.providerRef() == null || callback.providerRef().isBlank())
            throw BusinessException.invalid("支付回调字段不完整");
        requirePositive(callback.amount());
        String hash = hash(callback);
        var seen = events.findById(callback.providerEventId());
        if (seen.isPresent()) return replay(seen.get(), hash, callback.depositId());

        PaymentDepositEntity deposit = deposits.lockById(callback.depositId())
                .orElseThrow(() -> BusinessException.notFound("充值记录不存在"));
        // Recheck after acquiring the deposit lock so concurrent deliveries of the same event converge.
        seen = events.findById(callback.providerEventId());
        if (seen.isPresent()) return replay(seen.get(), hash, callback.depositId());
        if (deposit.getAmount().compareTo(callback.amount()) != 0 || deposit.getCurrency() != callback.currency())
            throw BusinessException.conflict("支付回调金额或币种与充值单不一致");

        if (deposit.getStatus() == Enums.DepositStatus.WAITING_PAYMENT
                || deposit.getStatus() == Enums.DepositStatus.PAYMENT_RECEIVED) {
            if (callback.successful()) {
                AccountEntity account = accounts.lockById(deposit.getAccountId())
                        .orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
                if (!account.getUserId().equals(deposit.getUserId()) || account.getCurrency() != deposit.getCurrency())
                    throw BusinessException.conflict("充值账户信息与充值记录不一致");
                deposit.complete(callback.providerRef());
                ledger.credit(account, deposit.getAmount(), BigDecimal.ZERO, Enums.LedgerType.DEPOSIT,
                        deposit.getId(), "DEPOSIT", null);
            } else {
                deposit.reject(callback.providerRef());
            }
        } else if (deposit.getStatus() == Enums.DepositStatus.COMPLETED && callback.successful()) {
            // A distinct provider event for an already-paid deposit is recorded but never credited again.
        } else if (deposit.getStatus() != Enums.DepositStatus.REJECTED || callback.successful()) {
            throw BusinessException.conflict("充值记录状态不允许处理该支付回调");
        }
        events.save(new PaymentCallbackEventEntity(callback.providerEventId(), deposit.getId(), hash));
        return deposit;
    }

    private PaymentDepositEntity replay(PaymentCallbackEventEntity event, String hash, UUID depositId) {
        if (!event.getDepositId().equals(depositId) || !MessageDigest.isEqual(
                event.getPayloadHash().getBytes(StandardCharsets.US_ASCII), hash.getBytes(StandardCharsets.US_ASCII)))
            throw BusinessException.conflict("支付事件编号已用于不同回调内容");
        return deposits.findById(event.getDepositId()).orElseThrow(() -> BusinessException.notFound("充值记录不存在"));
    }

    private static String hash(PaymentCallback c) {
        String canonical = c.depositId() + "|" + c.amount().stripTrailingZeros().toPlainString() + "|"
                + c.currency() + "|" + c.successful() + "|" + c.providerRef();
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(canonical.getBytes(StandardCharsets.UTF_8))); }
        catch (NoSuchAlgorithmException impossible) { throw new IllegalStateException(impossible); }
    }
    private static void requirePositive(BigDecimal amount) {
        if (amount == null || amount.signum() <= 0) throw BusinessException.invalid("金额必须大于零");
    }
    private static void requireKey(String key) {
        if (key == null || key.isBlank() || key.length() > 128) throw BusinessException.invalid("幂等键不能为空且长度不能超过 128");
    }
}
