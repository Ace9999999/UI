package com.ace999.trading.domain;

import com.ace999.trading.api.BusinessException;
import org.junit.jupiter.api.Test;

import java.util.EnumMap;
import java.util.EnumSet;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertThrows;

class OrderStateMachineTest {
    private static final Map<Enums.OrderStatus, Set<Enums.OrderStatus>> ALLOWED = allowedTransitions();

    @Test
    void acceptsEveryDeclaredTransition() {
        ALLOWED.forEach((from, targets) -> targets.forEach(to ->
                assertDoesNotThrow(() -> OrderStateMachine.require(from, to), from + " -> " + to)));
    }

    @Test
    void rejectsEveryUndeclaredTransitionIncludingTerminalStateChanges() {
        for (Enums.OrderStatus from : Enums.OrderStatus.values()) {
            for (Enums.OrderStatus to : Enums.OrderStatus.values()) {
                if (!ALLOWED.getOrDefault(from, Set.of()).contains(to)) {
                    assertThrows(BusinessException.class, () -> OrderStateMachine.require(from, to),
                            from + " -> " + to);
                }
            }
        }
    }

    private static Map<Enums.OrderStatus, Set<Enums.OrderStatus>> allowedTransitions() {
        Map<Enums.OrderStatus, Set<Enums.OrderStatus>> transitions = new EnumMap<>(Enums.OrderStatus.class);
        transitions.put(Enums.OrderStatus.CREATED, EnumSet.of(Enums.OrderStatus.PENDING, Enums.OrderStatus.APPROVED,
                Enums.OrderStatus.REJECTED, Enums.OrderStatus.FAILED, Enums.OrderStatus.CANCELLED));
        transitions.put(Enums.OrderStatus.PENDING, EnumSet.of(Enums.OrderStatus.APPROVED, Enums.OrderStatus.REJECTED,
                Enums.OrderStatus.CANCEL_PENDING, Enums.OrderStatus.CANCELLED, Enums.OrderStatus.EXPIRED,
                Enums.OrderStatus.FAILED));
        transitions.put(Enums.OrderStatus.APPROVED, EnumSet.of(Enums.OrderStatus.PARTIAL_FILLED,
                Enums.OrderStatus.FILLED, Enums.OrderStatus.CANCEL_PENDING, Enums.OrderStatus.CANCELLED,
                Enums.OrderStatus.EXPIRED, Enums.OrderStatus.FAILED));
        transitions.put(Enums.OrderStatus.PARTIAL_FILLED, EnumSet.of(Enums.OrderStatus.PARTIAL_FILLED,
                Enums.OrderStatus.FILLED, Enums.OrderStatus.CANCEL_PENDING, Enums.OrderStatus.CANCELLED,
                Enums.OrderStatus.EXPIRED, Enums.OrderStatus.FAILED));
        transitions.put(Enums.OrderStatus.CANCEL_PENDING, EnumSet.of(Enums.OrderStatus.CANCELLED,
                Enums.OrderStatus.PARTIAL_FILLED, Enums.OrderStatus.FILLED, Enums.OrderStatus.FAILED));
        transitions.put(Enums.OrderStatus.FILLED, EnumSet.of(Enums.OrderStatus.SETTLED));
        for (Enums.OrderStatus terminal : Set.of(Enums.OrderStatus.REJECTED, Enums.OrderStatus.CANCELLED,
                Enums.OrderStatus.EXPIRED, Enums.OrderStatus.FAILED, Enums.OrderStatus.SETTLED)) {
            transitions.put(terminal, EnumSet.noneOf(Enums.OrderStatus.class));
        }
        return transitions;
    }
}
