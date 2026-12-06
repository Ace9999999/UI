package com.ace999.trading;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.*;
import com.ace999.trading.repository.*;
import com.ace999.trading.service.AccountTransferService;
import com.ace999.trading.service.PaymentService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import java.math.BigDecimal;
import java.util.UUID;
import static org.junit.jupiter.api.Assertions.*;

@SpringBootTest
class FundingConsistencyIntegrationTest {
    @Autowired UserRepository users;
    @Autowired AccountRepository accounts;
    @Autowired LedgerRepository ledgers;
    @Autowired PaymentDepositRepository deposits;
    @Autowired PaymentCallbackEventRepository callbackEvents;
    @Autowired AccountTransferRepository transfers;
    @Autowired PaymentService payments;
    @Autowired AccountTransferService transferService;

    @Test
    void paymentCallbackReplayCreditsExactlyOnceAndConflictingReplayIsRejected() {
        Wallet wallet = createWallet(new BigDecimal("10.00"), BigDecimal.ZERO);
        PaymentDepositEntity deposit = payments.createDeposit(new PaymentService.CreateDeposit(wallet.userId(),
                wallet.mainAccountId(), new BigDecimal("50.00"), "deposit-" + wallet.userId(), null));
        PaymentService.PaymentCallback callback = new PaymentService.PaymentCallback("evt-" + deposit.getId(),
                deposit.getId(), new BigDecimal("50.00"), Enums.Currency.USD, true, "provider-ref-1");

        assertEquals(Enums.DepositStatus.COMPLETED, payments.handleCallback(callback).getStatus());
        assertEquals(deposit.getId(), payments.handleCallback(callback).getId());
        assertMoney("60.00", accounts.findById(wallet.mainAccountId()).orElseThrow().getTotal());
        assertEquals(1, ledgers.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
        assertEquals(1, callbackEvents.countByDepositId(deposit.getId()));

        PaymentService.PaymentCallback conflicting = new PaymentService.PaymentCallback(callback.providerEventId(),
                deposit.getId(), new BigDecimal("51.00"), Enums.Currency.USD, true, "provider-ref-1");
        assertThrows(BusinessException.class, () -> payments.handleCallback(conflicting));
        assertMoney("60.00", accounts.findById(wallet.mainAccountId()).orElseThrow().getTotal());
        assertEquals(1, ledgers.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
    }

    @Test
    void distinctSuccessfulCallbacksForOneDepositDoNotDoubleCredit() {
        Wallet wallet = createWallet(BigDecimal.ZERO, BigDecimal.ZERO);
        PaymentDepositEntity deposit = payments.createDeposit(new PaymentService.CreateDeposit(wallet.userId(),
                wallet.mainAccountId(), new BigDecimal("20.00"), "deposit-distinct-" + wallet.userId(), null));
        payments.handleCallback(new PaymentService.PaymentCallback("evt-first-" + deposit.getId(), deposit.getId(),
                new BigDecimal("20.00"), Enums.Currency.USD, true, "ref-1"));
        payments.handleCallback(new PaymentService.PaymentCallback("evt-second-" + deposit.getId(), deposit.getId(),
                new BigDecimal("20.00"), Enums.Currency.USD, true, "ref-2"));
        assertMoney("20.00", accounts.findById(wallet.mainAccountId()).orElseThrow().getTotal());
        assertEquals(1, ledgers.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
        assertEquals(2, callbackEvents.countByDepositId(deposit.getId()));
    }

    @Test
    void callbackAmountMismatchLeavesDepositAndLedgerUntouched() {
        Wallet wallet = createWallet(BigDecimal.ZERO, BigDecimal.ZERO);
        PaymentDepositEntity deposit = payments.createDeposit(new PaymentService.CreateDeposit(wallet.userId(),
                wallet.mainAccountId(), new BigDecimal("20.00"), "deposit-mismatch-" + wallet.userId(), null));
        assertThrows(BusinessException.class, () -> payments.handleCallback(new PaymentService.PaymentCallback(
                "evt-mismatch-" + deposit.getId(), deposit.getId(), new BigDecimal("21.00"),
                Enums.Currency.USD, true, "ref-mismatch")));
        assertEquals(Enums.DepositStatus.WAITING_PAYMENT, deposits.findById(deposit.getId()).orElseThrow().getStatus());
        assertMoney("0.00", accounts.findById(wallet.mainAccountId()).orElseThrow().getTotal());
        assertEquals(0, ledgers.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
        assertEquals(0, callbackEvents.countByDepositId(deposit.getId()));
    }

    @Test
    void transferMovesFundsWithThreeConsistentLedgerLegsAndIsIdempotent() {
        Wallet wallet = createWallet(new BigDecimal("500.00"), new BigDecimal("10.00"));
        String key = "transfer-" + wallet.userId();
        var request = new AccountTransferService.Transfer(wallet.userId(), wallet.mainAccountId(),
                wallet.tradingAccountId(), new BigDecimal("100.00"), key, null);
        AccountTransferEntity first = transferService.transfer(request);
        AccountTransferEntity replay = transferService.transfer(request);

        assertEquals(first.getId(), replay.getId());
        assertMoney("400.00", accounts.findById(wallet.mainAccountId()).orElseThrow().getAvailable());
        assertMoney("110.00", accounts.findById(wallet.tradingAccountId()).orElseThrow().getAvailable());
        assertEquals(3, ledgers.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
        assertEquals(1, transfers.countByUserId(wallet.userId()));
        assertThrows(BusinessException.class, () -> transferService.transfer(new AccountTransferService.Transfer(
                wallet.userId(), wallet.mainAccountId(), wallet.tradingAccountId(), new BigDecimal("99.00"), key, null)));
        assertMoney("400.00", accounts.findById(wallet.mainAccountId()).orElseThrow().getAvailable());
        assertMoney("110.00", accounts.findById(wallet.tradingAccountId()).orElseThrow().getAvailable());
    }

    @Test
    void transferRollbackRestoresSourceAndRemovesTransferAndLedgerWhenTargetCreditOverflows() {
        Wallet wallet = createWallet(new BigDecimal("5.00"), new BigDecimal("9999999999999999.00000000"));
        assertThrows(RuntimeException.class, () -> transferService.transfer(new AccountTransferService.Transfer(
                wallet.userId(), wallet.mainAccountId(), wallet.tradingAccountId(), BigDecimal.ONE,
                "overflow-" + wallet.userId(), null)));
        assertMoney("5.00", accounts.findById(wallet.mainAccountId()).orElseThrow().getAvailable());
        assertMoney("9999999999999999.00000000", accounts.findById(wallet.tradingAccountId()).orElseThrow().getAvailable());
        assertEquals(0, transfers.countByUserId(wallet.userId()));
        assertEquals(0, ledgers.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
    }

    @Test
    void insufficientFundsDoesNotCreateTransferOrLedger() {
        Wallet wallet = createWallet(new BigDecimal("5.00"), BigDecimal.ZERO);
        assertThrows(BusinessException.class, () -> transferService.transfer(new AccountTransferService.Transfer(
                wallet.userId(), wallet.mainAccountId(), wallet.tradingAccountId(), new BigDecimal("6.00"),
                "poor-transfer-" + wallet.userId(), null)));
        assertEquals(0, transfers.countByUserId(wallet.userId()));
        assertEquals(0, ledgers.findByUserIdOrderByCreatedAtDesc(wallet.userId()).size());
        assertMoney("5.00", accounts.findById(wallet.mainAccountId()).orElseThrow().getAvailable());
    }

    private Wallet createWallet(BigDecimal main, BigDecimal trading) {
        UUID userId = UUID.randomUUID();
        UUID mainId = UUID.randomUUID();
        UUID tradingId = UUID.randomUUID();
        users.save(new AppUserEntity(userId, "funding-" + userId + "@example.test", Enums.UserStatus.ACTIVE, true, "VIP_0"));
        accounts.save(new AccountEntity(mainId, userId, Enums.Currency.USD, AccountKind.MAIN, main));
        accounts.save(new AccountEntity(tradingId, userId, Enums.Currency.USD, AccountKind.TRADING, trading));
        return new Wallet(userId, mainId, tradingId);
    }
    private static void assertMoney(String expected, BigDecimal actual) {
        assertEquals(0, actual.compareTo(new BigDecimal(expected)));
    }
    private record Wallet(UUID userId, UUID mainAccountId, UUID tradingAccountId) {}
}
