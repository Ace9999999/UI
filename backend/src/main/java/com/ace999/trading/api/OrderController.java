package com.ace999.trading.api;

import com.ace999.trading.domain.Enums;
import com.ace999.trading.domain.TradeOrderEntity;
import com.ace999.trading.identity.entity.PermissionCode;
import com.ace999.trading.identity.service.AuthContext;
import com.ace999.trading.identity.service.AuthPrincipal;
import com.ace999.trading.service.OrderService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.math.BigDecimal;
import java.util.Collection;
import java.util.List;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/orders")
public class OrderController {
    private final OrderService service;

    public OrderController(OrderService service) {
        this.service = service;
    }

    // userId/operatorId remain optional for wire compatibility; identity is always taken from Bearer auth.
    public record CreateOrderRequest(UUID userId, @NotNull UUID accountId, @NotBlank String symbol,
                                     @NotNull Enums.Side side, @NotNull Enums.OrderType type,
                                     @NotNull @DecimalMin("0.00000001") BigDecimal quantity,
                                     BigDecimal limitPrice, UUID operatorId) {}

    public record FillRequest(@NotNull @DecimalMin("0.00000001") BigDecimal quantity,
                              @DecimalMin("0.00000001") BigDecimal price,
                              @NotNull UUID executionId, UUID operatorId) {}

    public record PreflightRequest(UUID accountId, String symbol, Enums.Side side, Enums.OrderType type,
                                   BigDecimal quantity, BigDecimal limitPrice) {}

    public record ModifyLimitRequest(@NotNull @DecimalMin("0.00000001") BigDecimal limitPrice) {}

    @GetMapping
    public ApiResponse<PageResult<OrderView>> myOrders(
            @RequestParam(name = "page", defaultValue = "0") String pageValue,
            @RequestParam(name = "size", defaultValue = "20") String sizeValue,
            @RequestParam(name = "status", required = false) String statusValue,
            @RequestParam(name = "bucket", required = false) String bucketValue,
            HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_READ.name());
        int page = parseInteger(pageValue, "page");
        int size = parseInteger(sizeValue, "size");
        if (page < 0 || size < 1 || size > 100) {
            throw BusinessException.invalid("page 必须不小于 0，size 必须介于 1 到 100");
        }
        Collection<Enums.OrderStatus> statuses = parseStatuses(statusValue, bucketValue);
        Page<TradeOrderEntity> result = service.myOrders(principal.userId(), statuses, PageRequest.of(page, size));
        List<OrderView> items = result.getContent().stream().map(OrderView::from).toList();
        return ApiResponse.success(PageResult.of(items, result.getNumber(), result.getSize(),
                result.getTotalElements(), result.getTotalPages()));
    }

    @GetMapping("/{id}")
    public ApiResponse<OrderView> myOrder(@PathVariable UUID id, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_READ.name());
        return ApiResponse.success(OrderView.from(service.myOrder(principal.userId(), id)));
    }

    @PostMapping
    public ApiResponse<TradeOrderEntity> create(@RequestHeader("Idempotency-Key") String key,
                                                  @Valid @RequestBody CreateOrderRequest r,
                                                  HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_CREATE.name());
        return ApiResponse.success(service.create(new OrderService.CreateOrder(
                principal.userId(), r.accountId(), r.symbol(), r.side(), r.type(),
                r.quantity(), r.limitPrice(), key, principal.userId())));
    }

    @PostMapping("/preflight")
    public ApiResponse<OrderPreflightView> preflight(@RequestBody PreflightRequest r, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_CREATE.name());
        OrderService.PreflightResult result = service.preflight(principal.userId(),
                r == null ? null : new OrderService.PreflightRequest(
                        r.accountId(), r.symbol(), r.side(), r.type(), r.quantity(), r.limitPrice()));
        return ApiResponse.success(OrderPreflightView.from(result));
    }

    @PatchMapping("/{id}/limit")
    public ApiResponse<OrderView> modifyLimit(@PathVariable UUID id,
                                              @RequestHeader("Idempotency-Key") String idempotencyKey,
                                              @Valid @RequestBody ModifyLimitRequest r,
                                              HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_MODIFY.name());
        return ApiResponse.success(OrderView.from(
                service.modifyLimit(principal.userId(), id, r.limitPrice(), principal.userId(), idempotencyKey)));
    }

    @PostMapping("/{id}/cancel")
    public ApiResponse<TradeOrderEntity> cancel(@PathVariable UUID id, HttpServletRequest request) {
        AuthPrincipal principal = AuthContext.require(request, PermissionCode.ORDER_CANCEL.name());
        service.myOrder(principal.userId(), id);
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

    private static int parseInteger(String value, String name) {
        try {
            return Integer.parseInt(value);
        } catch (NumberFormatException ex) {
            throw BusinessException.invalid(name + " 必须是有效整数");
        }
    }

    private static Collection<Enums.OrderStatus> parseStatuses(String statusValue, String bucketValue) {
        boolean hasStatus = statusValue != null && !statusValue.isBlank();
        boolean hasBucket = bucketValue != null && !bucketValue.isBlank();
        if (hasStatus && hasBucket) throw BusinessException.invalid("status 与 bucket 不能同时指定");
        if (hasStatus) {
            try {
                return List.of(Enums.OrderStatus.valueOf(statusValue.trim().toUpperCase(java.util.Locale.ROOT)));
            } catch (IllegalArgumentException ex) {
                throw BusinessException.invalid("status 不是有效的订单状态");
            }
        }
        if (!hasBucket) return List.of();
        return switch (bucketValue.trim().toUpperCase(java.util.Locale.ROOT)) {
            case "CURRENT" -> List.of(Enums.OrderStatus.CREATED, Enums.OrderStatus.PENDING,
                    Enums.OrderStatus.APPROVED, Enums.OrderStatus.PARTIAL_FILLED, Enums.OrderStatus.CANCEL_PENDING);
            case "HISTORY" -> List.of(Enums.OrderStatus.REJECTED, Enums.OrderStatus.FILLED,
                    Enums.OrderStatus.CANCELLED, Enums.OrderStatus.EXPIRED, Enums.OrderStatus.FAILED,
                    Enums.OrderStatus.SETTLED);
            case "PENDING" -> List.of(Enums.OrderStatus.CREATED, Enums.OrderStatus.PENDING);
            default -> throw BusinessException.invalid("bucket 仅支持 CURRENT、HISTORY、PENDING");
        };
    }
}
