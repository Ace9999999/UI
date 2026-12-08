package com.ace999.trading.domain;

import com.ace999.trading.api.BusinessException;
import org.junit.jupiter.api.Test;

import java.util.EnumMap;
import java.util.EnumSet;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertThrows;

class FundingStateMachineTest {
    private static final Map<Enums.DepositStatus, Set<Enums.DepositStatus>> DEPOSIT = depositTransitions();
    private static final Map<Enums.WithdrawalStatus, Set<Enums.WithdrawalStatus>> WITHDRAWAL = withdrawalTransitions();

    @Test
    void acceptsEveryDeclaredDepositAndWithdrawalTransition() {
        DEPOSIT.forEach((from, targets) -> targets.forEach(to ->
                assertDoesNotThrow(() -> FundingStateMachine.require(from, to), "deposit " + from + " -> " + to)));
        WITHDRAWAL.forEach((from, targets) -> targets.forEach(to ->
                assertDoesNotThrow(() -> FundingStateMachine.require(from, to), "withdrawal " + from + " -> " + to)));
    }

    @Test
    void rejectsEveryUndeclaredDepositAndWithdrawalTransition() {
        for (Enums.DepositStatus from : Enums.DepositStatus.values()) {
            for (Enums.DepositStatus to : Enums.DepositStatus.values()) {
                if (!DEPOSIT.getOrDefault(from, Set.of()).contains(to)) {
                    assertThrows(BusinessException.class, () -> FundingStateMachine.require(from, to),
                            "deposit " + from + " -> " + to);
                }
            }
        }
        for (Enums.WithdrawalStatus from : Enums.WithdrawalStatus.values()) {
            for (Enums.WithdrawalStatus to : Enums.WithdrawalStatus.values()) {
                if (!WITHDRAWAL.getOrDefault(from, Set.of()).contains(to)) {
                    assertThrows(BusinessException.class, () -> FundingStateMachine.require(from, to),
                            "withdrawal " + from + " -> " + to);
                }
            }
        }
    }

    private static Map<Enums.DepositStatus, Set<Enums.DepositStatus>> depositTransitions() {
        Map<Enums.DepositStatus, Set<Enums.DepositStatus>> transitions = new EnumMap<>(Enums.DepositStatus.class);
        transitions.put(Enums.DepositStatus.CREATED, EnumSet.of(Enums.DepositStatus.WAITING_PAYMENT));
        transitions.put(Enums.DepositStatus.WAITING_PAYMENT, EnumSet.of(Enums.DepositStatus.PAYMENT_RECEIVED,
                Enums.DepositStatus.REJECTED));
        transitions.put(Enums.DepositStatus.PAYMENT_RECEIVED,
                EnumSet.of(Enums.DepositStatus.PENDING_REVIEW, Enums.DepositStatus.APPROVED));
        transitions.put(Enums.DepositStatus.PENDING_REVIEW,
                EnumSet.of(Enums.DepositStatus.APPROVED, Enums.DepositStatus.REJECTED));
        transitions.put(Enums.DepositStatus.APPROVED,
                EnumSet.of(Enums.DepositStatus.COMPLETED, Enums.DepositStatus.REJECTED));
        transitions.put(Enums.DepositStatus.COMPLETED, EnumSet.of(Enums.DepositStatus.REFUNDED));
        transitions.put(Enums.DepositStatus.REJECTED, EnumSet.noneOf(Enums.DepositStatus.class));
        transitions.put(Enums.DepositStatus.REFUNDED, EnumSet.noneOf(Enums.DepositStatus.class));
        return transitions;
    }

    private static Map<Enums.WithdrawalStatus, Set<Enums.WithdrawalStatus>> withdrawalTransitions() {
        Map<Enums.WithdrawalStatus, Set<Enums.WithdrawalStatus>> transitions = new EnumMap<>(Enums.WithdrawalStatus.class);
        transitions.put(Enums.WithdrawalStatus.CREATED,
                EnumSet.of(Enums.WithdrawalStatus.PENDING_REVIEW, Enums.WithdrawalStatus.CANCELLED));
        transitions.put(Enums.WithdrawalStatus.PENDING_REVIEW,
                EnumSet.of(Enums.WithdrawalStatus.APPROVED, Enums.WithdrawalStatus.REJECTED,
                        Enums.WithdrawalStatus.CANCELLED));
        transitions.put(Enums.WithdrawalStatus.APPROVED,
                EnumSet.of(Enums.WithdrawalStatus.PROCESSING, Enums.WithdrawalStatus.REJECTED,
                        Enums.WithdrawalStatus.CANCELLED));
        transitions.put(Enums.WithdrawalStatus.PROCESSING,
                EnumSet.of(Enums.WithdrawalStatus.COMPLETED, Enums.WithdrawalStatus.FAILED));
        for (Enums.WithdrawalStatus terminal : Set.of(Enums.WithdrawalStatus.COMPLETED,
                Enums.WithdrawalStatus.REJECTED, Enums.WithdrawalStatus.CANCELLED, Enums.WithdrawalStatus.FAILED)) {
            transitions.put(terminal, EnumSet.noneOf(Enums.WithdrawalStatus.class));
        }
        return transitions;
    }
}
