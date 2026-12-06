package com.ace999.trading.domain;

import com.ace999.trading.api.BusinessException;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.Map;
import java.util.Set;
import static com.ace999.trading.domain.Enums.OrderStatus.*;

public final class OrderStateMachine {
 private static final Map<Enums.OrderStatus, Set<Enums.OrderStatus>> NEXT = new EnumMap<>(Enums.OrderStatus.class);
 static {
  NEXT.put(CREATED, EnumSet.of(PENDING, APPROVED, REJECTED, FAILED, CANCELLED));
  NEXT.put(PENDING, EnumSet.of(APPROVED, REJECTED, CANCEL_PENDING, CANCELLED, EXPIRED, FAILED));
  NEXT.put(APPROVED, EnumSet.of(PARTIAL_FILLED, FILLED, CANCEL_PENDING, CANCELLED, EXPIRED, FAILED));
  NEXT.put(PARTIAL_FILLED, EnumSet.of(PARTIAL_FILLED, FILLED, CANCEL_PENDING, CANCELLED, EXPIRED, FAILED));
  NEXT.put(CANCEL_PENDING, EnumSet.of(CANCELLED, PARTIAL_FILLED, FILLED, FAILED));
  NEXT.put(FILLED, EnumSet.of(SETTLED));
  NEXT.put(REJECTED, EnumSet.noneOf(Enums.OrderStatus.class)); NEXT.put(CANCELLED, EnumSet.noneOf(Enums.OrderStatus.class));
  NEXT.put(EXPIRED, EnumSet.noneOf(Enums.OrderStatus.class)); NEXT.put(FAILED, EnumSet.noneOf(Enums.OrderStatus.class)); NEXT.put(SETTLED, EnumSet.noneOf(Enums.OrderStatus.class));
 }
 private OrderStateMachine() {}
 public static void require(Enums.OrderStatus from, Enums.OrderStatus to) { if (!NEXT.getOrDefault(from, Set.of()).contains(to)) throw BusinessException.conflict("非法订单状态转换: "+from+" -> "+to); }
}
