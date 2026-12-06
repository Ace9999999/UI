package com.ace999.trading.domain;

import com.ace999.trading.api.BusinessException;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class FundingStateMachineTest {
    @Test void depositFollowsPaymentReviewAndCompletionSequence() {
        assertDoesNotThrow(() -> FundingStateMachine.require(Enums.DepositStatus.CREATED, Enums.DepositStatus.WAITING_PAYMENT));
        assertDoesNotThrow(() -> FundingStateMachine.require(Enums.DepositStatus.PENDING_REVIEW, Enums.DepositStatus.APPROVED));
        assertDoesNotThrow(() -> FundingStateMachine.require(Enums.DepositStatus.COMPLETED, Enums.DepositStatus.REFUNDED));
    }

    @Test void depositCannotSkipPaymentOrReturnFromRefund() {
        assertThrows(BusinessException.class, () -> FundingStateMachine.require(Enums.DepositStatus.CREATED, Enums.DepositStatus.COMPLETED));
        assertThrows(BusinessException.class, () -> FundingStateMachine.require(Enums.DepositStatus.REFUNDED, Enums.DepositStatus.COMPLETED));
    }

    @Test void withdrawalAllowsOnlyReviewProcessingAndTerminalCompletion() {
        assertDoesNotThrow(() -> FundingStateMachine.require(Enums.WithdrawalStatus.CREATED, Enums.WithdrawalStatus.PENDING_REVIEW));
        assertDoesNotThrow(() -> FundingStateMachine.require(Enums.WithdrawalStatus.APPROVED, Enums.WithdrawalStatus.PROCESSING));
        assertDoesNotThrow(() -> FundingStateMachine.require(Enums.WithdrawalStatus.PROCESSING, Enums.WithdrawalStatus.FAILED));
    }

    @Test void withdrawalCannotMoveOutOfTerminalState() {
        assertThrows(BusinessException.class, () -> FundingStateMachine.require(Enums.WithdrawalStatus.CANCELLED, Enums.WithdrawalStatus.APPROVED));
        assertThrows(BusinessException.class, () -> FundingStateMachine.require(Enums.WithdrawalStatus.COMPLETED, Enums.WithdrawalStatus.FAILED));
    }
}
