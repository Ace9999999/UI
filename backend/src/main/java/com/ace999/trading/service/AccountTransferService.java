package com.ace999.trading.service;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.*;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.AccountTransferRepository;
import com.ace999.trading.repository.UserRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import java.math.BigDecimal;
import java.util.UUID;

@Service
public class AccountTransferService {
    private final AccountRepository accounts;
    private final AccountTransferRepository transfers;
    private final UserRepository users;
    private final LedgerService ledger;
    public AccountTransferService(AccountRepository accounts, AccountTransferRepository transfers,
                                  UserRepository users, LedgerService ledger) {
        this.accounts = accounts; this.transfers = transfers; this.users = users; this.ledger = ledger;
    }
    public record Transfer(UUID userId, UUID sourceAccountId, UUID targetAccountId,
                           BigDecimal amount, String idempotencyKey, UUID operatorId) {}

    @Transactional
    public AccountTransferEntity transfer(Transfer command) {
        if (command == null || command.userId() == null || command.sourceAccountId() == null || command.targetAccountId() == null)
            throw BusinessException.invalid("划转账户信息不完整");
        if (command.sourceAccountId().equals(command.targetAccountId())) throw BusinessException.invalid("源账户和目标账户不能相同");
        if (command.amount() == null || command.amount().signum() <= 0) throw BusinessException.invalid("划转金额必须大于零");
        if (command.idempotencyKey() == null || command.idempotencyKey().isBlank() || command.idempotencyKey().length() > 128)
            throw BusinessException.invalid("幂等键不能为空且长度不能超过 128");
        var previous = transfers.findByUserIdAndIdempotencyKey(command.userId(), command.idempotencyKey());
        if (previous.isPresent()) return replay(previous.get(), command);
        users.lockById(command.userId()).orElseThrow(() -> BusinessException.notFound("用户不存在"));
        previous = transfers.findByUserIdAndIdempotencyKey(command.userId(), command.idempotencyKey());
        if (previous.isPresent()) return replay(previous.get(), command);

        // Lock both rows in a deterministic order to avoid opposite-direction transfer deadlocks.
        UUID firstId = command.sourceAccountId().compareTo(command.targetAccountId()) < 0
                ? command.sourceAccountId() : command.targetAccountId();
        UUID secondId = firstId.equals(command.sourceAccountId()) ? command.targetAccountId() : command.sourceAccountId();
        AccountEntity first = accounts.lockById(firstId).orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
        AccountEntity second = accounts.lockById(secondId).orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
        previous = transfers.findByUserIdAndIdempotencyKey(command.userId(), command.idempotencyKey());
        if (previous.isPresent()) return replay(previous.get(), command);
        AccountEntity source = first.getId().equals(command.sourceAccountId()) ? first : second;
        AccountEntity target = first.getId().equals(command.targetAccountId()) ? first : second;
        if (!source.getUserId().equals(command.userId()) || !target.getUserId().equals(command.userId()))
            throw BusinessException.invalid("只能在本人账户之间划转");
        if (source.getCurrency() != target.getCurrency()) throw BusinessException.invalid("跨币种划转需接入受信汇率服务，当前接口仅支持同币种");
        if (!isAccountPair(source.getAccountKind(), target.getAccountKind()))
            throw BusinessException.invalid("仅支持主账户与交易账户之间划转");
        if (source.getAvailable().compareTo(command.amount()) < 0) throw BusinessException.conflict("源账户可用余额不足");

        UUID transferId = UUID.randomUUID();
        AccountTransferEntity transfer = transfers.save(new AccountTransferEntity(transferId, command.userId(),
                source.getId(), target.getId(), source.getCurrency(), command.amount(), command.idempotencyKey(), command.operatorId()));
        ledger.freeze(source, command.amount(), Enums.LedgerType.TRANSFER, transferId, "TRANSFER", command.operatorId());
        ledger.debitFrozen(source, command.amount(), BigDecimal.ZERO, Enums.LedgerType.TRANSFER,
                transferId, "TRANSFER", command.operatorId());
        ledger.credit(target, command.amount(), BigDecimal.ZERO, Enums.LedgerType.TRANSFER,
                transferId, "TRANSFER", command.operatorId());
        return transfer;
    }

    private static AccountTransferEntity replay(AccountTransferEntity existing, Transfer request) {
        if (!existing.getSourceAccountId().equals(request.sourceAccountId())
                || !existing.getTargetAccountId().equals(request.targetAccountId())
                || existing.getAmount().compareTo(request.amount()) != 0)
            throw BusinessException.conflict("相同幂等键对应不同划转请求");
        return existing;
    }
    private static boolean isAccountPair(AccountKind source, AccountKind target) {
        return (source == AccountKind.MAIN && target == AccountKind.TRADING)
                || (source == AccountKind.TRADING && target == AccountKind.MAIN);
    }
}
