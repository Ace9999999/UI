package com.ace999.trading;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.AccountEntity;
import com.ace999.trading.domain.AppUserEntity;
import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.LedgerEntryEntity;
import com.ace999.trading.repository.AccountRepository;
import com.ace999.trading.repository.LedgerRepository;
import com.ace999.trading.repository.UserRepository;
import com.ace999.trading.service.LedgerService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.math.BigDecimal;
import java.util.UUID;
import java.util.function.Consumer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

@SpringBootTest
class AccountLedgerIntegrationTest {
    @Autowired UserRepository users;
    @Autowired AccountRepository accounts;
    @Autowired LedgerRepository ledger;
    @Autowired LedgerService ledgerService;
    @Autowired PlatformTransactionManager transactionManager;

    private TransactionTemplate transactions;

    @BeforeEach
    void setUpTransactionTemplate() {
        transactions = new TransactionTemplate(transactionManager);
    }

    @Test
    void freezeAndUnfreezeWriteLedgerEntriesAndRestoreAvailableBalance() {
        Wallet wallet = createWallet(new BigDecimal("1000.00"));
        UUID businessId = UUID.randomUUID();
        UUID operatorId = UUID.randomUUID();

        withAccount(wallet.accountId(), account -> ledgerService.freeze(account, new BigDecimal("100.00"),
                Enums.LedgerType.ORDER_FREEZE, businessId, "ORDER", operatorId));
        AccountEntity afterFreeze = account(wallet.accountId());
        assertMoney("900.00", afterFreeze.getAvailable());
        assertMoney("100.00", afterFreeze.getFrozen());

        withAccount(wallet.accountId(), account -> ledgerService.unfreeze(account, new BigDecimal("100.00"),
                Enums.LedgerType.ORDER_RELEASE, businessId, "ORDER", operatorId));
        AccountEntity afterRelease = account(wallet.accountId());
        assertMoney("1000.00", afterRelease.getAvailable());
        assertMoney("0.00", afterRelease.getFrozen());

        assertEquals(2, ledger.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
        LedgerEntryEntity hold = entry(wallet.userId(), businessId, Enums.LedgerType.ORDER_FREEZE);
        assertEquals(Enums.Direction.HOLD, hold.getDirection());
        assertMoney("1000.00", hold.getBefore());
        assertMoney("1000.00", hold.getAfter());
        LedgerEntryEntity release = entry(wallet.userId(), businessId, Enums.LedgerType.ORDER_RELEASE);
        assertEquals(Enums.Direction.RELEASE, release.getDirection());
        assertMoney("1000.00", release.getBefore());
        assertMoney("1000.00", release.getAfter());
    }

    @Test
    void insufficientFreezeDoesNotChangeAccountOrCreateLedger() {
        Wallet wallet = createWallet(new BigDecimal("1000.00"));

        assertThrows(BusinessException.class, () -> withAccount(wallet.accountId(), account ->
                ledgerService.freeze(account, new BigDecimal("1000.01"), Enums.LedgerType.ORDER_FREEZE,
                        UUID.randomUUID(), "ORDER", UUID.randomUUID())));

        AccountEntity unchanged = account(wallet.accountId());
        assertMoney("1000.00", unchanged.getAvailable());
        assertMoney("0.00", unchanged.getFrozen());
        assertEquals(0, ledger.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
    }

    @Test
    void duplicateBusinessLedgerRollsBackTheBalanceMutation() {
        Wallet wallet = createWallet(new BigDecimal("1000.00"));
        UUID businessId = UUID.randomUUID();
        UUID operatorId = UUID.randomUUID();
        withAccount(wallet.accountId(), account -> ledgerService.freeze(account, new BigDecimal("100.00"),
                Enums.LedgerType.ORDER_FREEZE, businessId, "ORDER", operatorId));

        assertThrows(BusinessException.class, () -> withAccount(wallet.accountId(), account ->
                ledgerService.freeze(account, new BigDecimal("50.00"), Enums.LedgerType.ORDER_FREEZE,
                        businessId, "ORDER", operatorId)));

        AccountEntity afterReplay = account(wallet.accountId());
        assertMoney("900.00", afterReplay.getAvailable());
        assertMoney("100.00", afterReplay.getFrozen());
        assertEquals(1, ledger.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
    }

    @Test
    void debitFrozenAndCreditRecordGrossFeesAndBalanceSnapshots() {
        Wallet wallet = createWallet(new BigDecimal("1000.00"));
        UUID holdId = UUID.randomUUID();
        UUID debitId = UUID.randomUUID();
        UUID creditId = UUID.randomUUID();
        UUID operatorId = UUID.randomUUID();

        withAccount(wallet.accountId(), account -> ledgerService.freeze(account, new BigDecimal("200.00"),
                Enums.LedgerType.ORDER_FREEZE, holdId, "ORDER", operatorId));
        withAccount(wallet.accountId(), account -> ledgerService.debitFrozen(account, new BigDecimal("100.00"),
                new BigDecimal("2.00"), Enums.LedgerType.BUY, debitId, "EXECUTION", operatorId));
        withAccount(wallet.accountId(), account -> ledgerService.credit(account, new BigDecimal("50.00"),
                new BigDecimal("2.00"), Enums.LedgerType.DEPOSIT, creditId, "DEPOSIT", operatorId));

        AccountEntity finalAccount = account(wallet.accountId());
        assertMoney("848.00", finalAccount.getAvailable());
        assertMoney("98.00", finalAccount.getFrozen());
        assertMoney("946.00", finalAccount.getTotal());

        LedgerEntryEntity debit = entry(wallet.userId(), debitId, Enums.LedgerType.BUY);
        assertEquals(Enums.Direction.OUT, debit.getDirection());
        assertMoney("100.00", debit.getAmount());
        assertMoney("2.00", debit.getFee());
        assertMoney("1000.00", debit.getBefore());
        assertMoney("898.00", debit.getAfter());

        LedgerEntryEntity credit = entry(wallet.userId(), creditId, Enums.LedgerType.DEPOSIT);
        assertEquals(Enums.Direction.IN, credit.getDirection());
        assertMoney("50.00", credit.getAmount());
        assertMoney("2.00", credit.getFee());
        assertMoney("898.00", credit.getBefore());
        assertMoney("946.00", credit.getAfter());
        assertEquals(3, ledger.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
    }

    private Wallet createWallet(BigDecimal available) {
        UUID userId = UUID.randomUUID();
        UUID accountId = UUID.randomUUID();
        transactions.executeWithoutResult(status -> {
            users.save(new AppUserEntity(userId, "ledger-" + userId + "@example.test",
                    Enums.UserStatus.ACTIVE, true, "VIP_0"));
            accounts.save(new AccountEntity(accountId, userId, Enums.Currency.USD, available));
        });
        return new Wallet(userId, accountId);
    }

    private void withAccount(UUID accountId, Consumer<AccountEntity> action) {
        transactions.executeWithoutResult(status -> action.accept(accounts.findById(accountId).orElseThrow()));
    }

    private AccountEntity account(UUID accountId) {
        return accounts.findById(accountId).orElseThrow();
    }

    private LedgerEntryEntity entry(UUID userId, UUID businessId, Enums.LedgerType type) {
        return ledger.findByUserIdOrderByCreatedAtDesc(userId).stream()
                .filter(item -> item.getBusinessId().equals(businessId) && item.getType() == type)
                .findFirst().orElseThrow();
    }

    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }

    private record Wallet(UUID userId, UUID accountId) { }
}
