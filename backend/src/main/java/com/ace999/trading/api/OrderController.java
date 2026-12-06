package com.ace999.trading.api;

import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.TradeOrderEntity;
import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.repository.OrderRepository;
import com.ace999.trading.service.OrderService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.math.BigDecimal;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/orders")
public class OrderController {
    private final OrderService service;
    private final OrderRepository orders;

    public OrderController(OrderService service, OrderRepository orders) {
        this.service = service;
        this.orders = orders;
    }

    // userId/operatorId remain optional for wire compatibility; identity is always taken from Bearer auth.
    public record CreateOrderRequest(UUID userId, @NotNull UUID accountId, @NotBlank String symbol,
                                     @NotNull Enums.Side side, @NotNull Enums.OrderType type,
                                     @NotNull @DecimalMin("0.00000001") BigDecimal quantity,
                                     BigDecimal limitPrice, UUID operatorId) {}

    public record FillRequest(@NotNull @DecimalMin("0.00000001") BigDecimal quantity,
                              @DecimalMin("0.00000001") BigDecimal price,
                              @NotNull UUID executionId, UUID operatorId) {}

    @PostMapping
    public ApiResponse<TradeOrderEntity> create(@RequestHeader("Idempotency-Key") String key,
                                                  @Valid @RequestBody CreateOrderRequest r,
                                                  HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_CREATE.name());
        return ApiResponse.success(service.create(new OrderService.CreateOrder(
                principal.userId(), r.accountId(), r.symbol(), r.side(), r.type(),
                r.quantity(), r.limitPrice(), key, principal.userId())));
    }

    @PostMapping("/{id}/cancel")
    public ApiResponse<TradeOrderEntity> cancel(@PathVariable UUID id, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_CANCEL.name());
        TradeOrderEntity order = orders.findById(id)
                .orElseThrow(() -> BusinessException.notFound("订单不存在"));
        if (!order.getUserId().equals(principal.userId())) {
            throw BusinessException.notFound("订单不存在");
        }
        return ApiResponse.success(service.cancel(id, principal.userId()));
    }

    @PostMapping("/{id}/fills")
    public ApiResponse<TradeOrderEntity> fill(@PathVariable UUID id, @Valid @RequestBody FillRequest r,
                                               HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_SETTLE_ADMIN.name());
        return ApiResponse.success(service.fill(id,
                new OrderService.FillOrder(r.quantity(), r.price(), r.executionId(), principal.userId())));
    }

    @PostMapping("/{id}/settle")
    public ApiResponse<TradeOrderEntity> settle(@PathVariable UUID id, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_SETTLE_ADMIN.name());
        return ApiResponse.success(service.settle(id, principal.userId()));
    }
}
