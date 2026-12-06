package com.ace999.trading.api;

import com.ace999.trading.domain.TradeOrderEntity;import com.ace999.trading.service.OrderService;import jakarta.validation.Valid;import jakarta.validation.constraints.*;import org.springframework.web.bind.annotation.*;import java.math.BigDecimal;import java.util.UUID;

@RestController @RequestMapping("/api/v1/orders") public class OrderController { private final OrderService service;public OrderController(OrderService service){this.service=service;}
 public record CreateOrderRequest(@NotNull UUID userId,@NotNull UUID accountId,@NotBlank String symbol,@NotNull com.ace999.trading.domain.Enums.Side side,@NotNull com.ace999.trading.domain.Enums.OrderType type,@NotNull @DecimalMin("0.00000001") BigDecimal quantity,BigDecimal limitPrice,UUID operatorId){}
 public record FillRequest(@NotNull @DecimalMin("0.00000001") BigDecimal quantity,@DecimalMin("0.00000001") BigDecimal price,@NotNull UUID executionId,UUID operatorId){}
 @PostMapping public ApiResponse<TradeOrderEntity> create(@RequestHeader("Idempotency-Key") String key,@Valid @RequestBody CreateOrderRequest r){return ApiResponse.success(service.create(new OrderService.CreateOrder(r.userId(),r.accountId(),r.symbol(),r.side(),r.type(),r.quantity(),r.limitPrice(),key,r.operatorId())));}
 @PostMapping("/{id}/cancel") public ApiResponse<TradeOrderEntity> cancel(@PathVariable UUID id,@RequestHeader(value="X-Operator-Id",required=false) UUID operator){return ApiResponse.success(service.cancel(id,operator));}
 @PostMapping("/{id}/fills") public ApiResponse<TradeOrderEntity> fill(@PathVariable UUID id,@Valid @RequestBody FillRequest r){return ApiResponse.success(service.fill(id,new OrderService.FillOrder(r.quantity(),r.price(),r.executionId(),r.operatorId())));}
 @PostMapping("/{id}/settle") public ApiResponse<TradeOrderEntity> settle(@PathVariable UUID id,@RequestHeader(value="X-Operator-Id",required=false) UUID operator){return ApiResponse.success(service.settle(id,operator));}
}
