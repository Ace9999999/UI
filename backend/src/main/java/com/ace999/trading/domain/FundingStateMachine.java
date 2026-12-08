package com.ace999.trading.domain;

import com.ace999.trading.api.BusinessException;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.Map;
import java.util.Set;

public final class FundingStateMachine {
    private static final Map<Enums.DepositStatus, Set<Enums.DepositStatus>> DEPOSIT = new EnumMap<>(Enums.DepositStatus.class);
    private static final Map<Enums.WithdrawalStatus, Set<Enums.WithdrawalStatus>> WITHDRAWAL = new EnumMap<>(Enums.WithdrawalStatus.class);

    static {
        DEPOSIT.put(Enums.DepositStatus.CREATED, EnumSet.of(Enums.DepositStatus.WAITING_PAYMENT));
        DEPOSIT.put(Enums.DepositStatus.WAITING_PAYMENT, EnumSet.of(Enums.DepositStatus.PAYMENT_RECEIVED,
                Enums.DepositStatus.REJECTED));
        DEPOSIT.put(Enums.DepositStatus.PAYMENT_RECEIVED, EnumSet.of(Enums.DepositStatus.PENDING_REVIEW, Enums.DepositStatus.APPROVED));
        DEPOSIT.put(Enums.DepositStatus.PENDING_REVIEW, EnumSet.of(Enums.DepositStatus.APPROVED, Enums.DepositStatus.REJECTED));
        DEPOSIT.put(Enums.DepositStatus.APPROVED, EnumSet.of(Enums.DepositStatus.COMPLETED, Enums.DepositStatus.REJECTED));
        DEPOSIT.put(Enums.DepositStatus.COMPLETED, EnumSet.of(Enums.DepositStatus.REFUNDED));
        DEPOSIT.put(Enums.DepositStatus.REJECTED, EnumSet.noneOf(Enums.DepositStatus.class));
        DEPOSIT.put(Enums.DepositStatus.REFUNDED, EnumSet.noneOf(Enums.DepositStatus.class));

        WITHDRAWAL.put(Enums.WithdrawalStatus.CREATED, EnumSet.of(Enums.WithdrawalStatus.PENDING_REVIEW, Enums.WithdrawalStatus.CANCELLED));
        WITHDRAWAL.put(Enums.WithdrawalStatus.PENDING_REVIEW, EnumSet.of(Enums.WithdrawalStatus.APPROVED, Enums.WithdrawalStatus.REJECTED, Enums.WithdrawalStatus.CANCELLED));
        WITHDRAWAL.put(Enums.WithdrawalStatus.APPROVED, EnumSet.of(Enums.WithdrawalStatus.PROCESSING, Enums.WithdrawalStatus.REJECTED, Enums.WithdrawalStatus.CANCELLED));
        WITHDRAWAL.put(Enums.WithdrawalStatus.PROCESSING, EnumSet.of(Enums.WithdrawalStatus.COMPLETED, Enums.WithdrawalStatus.FAILED));
        for (Enums.WithdrawalStatus terminal : Set.of(Enums.WithdrawalStatus.COMPLETED, Enums.WithdrawalStatus.REJECTED,
                Enums.WithdrawalStatus.CANCELLED, Enums.WithdrawalStatus.FAILED)) {
            WITHDRAWAL.put(terminal, EnumSet.noneOf(Enums.WithdrawalStatus.class));
        }
    }

    private FundingStateMachine() { }

    public static void require(Enums.DepositStatus from, Enums.DepositStatus to) {
        if (!DEPOSIT.getOrDefault(from, Set.of()).contains(to)) {
            throw BusinessException.conflict("非法充值状态转换: " + from + " -> " + to);
        }
    }

    public static void require(Enums.WithdrawalStatus from, Enums.WithdrawalStatus to) {
        if (!WITHDRAWAL.getOrDefault(from, Set.of()).contains(to)) {
            throw BusinessException.conflict("非法提现状态转换: " + from + " -> " + to);
        }
    }
}
