package com.ace999.trading.service;

import com.ace999.trading.api.BusinessException;
import com.ace999.trading.domain.*;
import com.ace999.trading.repository.*;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.UUID;

@Service
public class OrderService {
    private static final BigDecimal RATE = new BigDecimal("0.0015");
    private static final BigDecimal MIN_FEE = BigDecimal.ONE;
    private static final BigDecimal MARKET_BUFFER = new BigDecimal("0.05");
    private final UserRepository users;
    private final AccountRepository accounts;
    private final PositionRepository positions;
    private final OrderRepository orders;
    private final OrderAmendmentRepository amendments;
    private final TradeExecutionRepository executions;
    private final LedgerService ledger;
    private final PriceProvider prices;

    public OrderService(UserRepository users, AccountRepository accounts, PositionRepository positions,
                        OrderRepository orders, OrderAmendmentRepository amendments, TradeExecutionRepository executions,
                        LedgerService ledger, PriceProvider prices) {
        this.users = users; this.accounts = accounts; this.positions = positions; this.orders = orders;
        this.amendments = amendments;
        this.executions = executions; this.ledger = ledger; this.prices = prices;
    }
    public record CreateOrder(UUID userId, UUID accountId, String symbol, Enums.Side side, Enums.OrderType type,
                              BigDecimal quantity, BigDecimal limitPrice, String idempotencyKey, UUID operatorId) {}
    public record FillOrder(BigDecimal quantity, BigDecimal price, UUID executionId, UUID operatorId) {}
    public record PreflightRequest(UUID accountId, String symbol, Enums.Side side, Enums.OrderType type,
                                   BigDecimal quantity, BigDecimal limitPrice) {}
    public record PreflightResult(boolean canSubmit, List<String> reasons, String market,
                                  Enums.Currency currency, BigDecimal estimatedPrice,
                                  BigDecimal estimatedNotional, BigDecimal estimatedFee,
                                  BigDecimal requiredReserve, BigDecimal availableBalance,
                                  BigDecimal availableQuantity) {}

    @Transactional(readOnly = true)
    public Page<TradeOrderEntity> myOrders(UUID userId, Collection<Enums.OrderStatus> statuses, Pageable pageable) {
        if (statuses == null || statuses.isEmpty()) return orders.findByUserIdOrderByCreatedAtDescIdDesc(userId, pageable);
        if (statuses.size() == 1) return orders.findByUserIdAndStatusOrderByCreatedAtDescIdDesc(
                userId, statuses.iterator().next(), pageable);
        return orders.findByUserIdAndStatusInOrderByCreatedAtDescIdDesc(userId, statuses, pageable);
    }

    @Transactional(readOnly = true)
    public TradeOrderEntity myOrder(UUID userId, UUID orderId) {
        return orders.findByIdAndUserId(orderId, userId)
                .orElseThrow(() -> BusinessException.notFound("订单不存在"));
    }

    @Transactional(readOnly = true)
    public PreflightResult preflight(UUID userId, PreflightRequest request) {
        List<String> reasons = new ArrayList<>();
        if (request == null) {
            reasons.add("订单预检请求不能为空");
            return new PreflightResult(false, List.copyOf(reasons), null, null, null, null, null,
                    BigDecimal.ZERO, null, null);
        }
        AppUserEntity user = users.findById(userId).orElse(null);
        if (user == null) reasons.add("用户不存在");
        else if (!user.canTrade()) reasons.add("用户状态或交易权限不允许下单");

        PriceProvider.Quote quote = null;
        if (request.symbol() == null || request.symbol().isBlank()) {
            reasons.add("证券代码不能为空");
        } else {
            try {
                quote = prices.quote(request.symbol());
            } catch (BusinessException ex) {
                reasons.add(ex.getMessage());
            }
        }
        if (quote != null && !quote.tradable()) reasons.add("证券当前不可交易");
        if (quote != null && !quote.marketOpen()) reasons.add("当前非交易时段");
        if (request.type() != Enums.OrderType.MARKET && request.type() != Enums.OrderType.LIMIT)
            reasons.add("当前仅支持 MARKET 和 LIMIT 普通订单");
        if (request.side() == null) reasons.add("交易方向不能为空");
        if (request.quantity() == null || request.quantity().signum() <= 0
                || request.quantity().stripTrailingZeros().scale() > 0)
            reasons.add("数量必须是正整数");

        BigDecimal estimatedPrice = request.type() == Enums.OrderType.MARKET
                ? quote == null ? null : quote.lastPrice() : request.limitPrice();
        if (estimatedPrice == null || estimatedPrice.signum() <= 0) reasons.add("委托价格必须大于零");
        else if (estimatedPrice.stripTrailingZeros().scale() > 8) reasons.add("委托价格最多支持 8 位小数");

        AccountEntity account = request.accountId() == null ? null : accounts.findById(request.accountId()).orElse(null);
        if (account == null) reasons.add("资金账户不存在");
        else {
            if (!account.getUserId().equals(userId)) reasons.add("账户归属错误");
            if (quote != null && account.getCurrency() != quote.currency()) reasons.add("账户币种与证券币种不匹配");
        }

        BigDecimal notional = null;
        BigDecimal estimatedFee = null;
        BigDecimal requiredReserve = BigDecimal.ZERO;
        BigDecimal availableQuantity = null;
        if (request.quantity() != null && request.quantity().signum() > 0
                && estimatedPrice != null && estimatedPrice.signum() > 0) {
            notional = estimatedPrice.multiply(request.quantity());
            estimatedFee = fee(notional);
            if (request.side() == Enums.Side.BUY) {
                requiredReserve = notional.add(estimatedFee);
                if (request.type() == Enums.OrderType.MARKET)
                    requiredReserve = requiredReserve.add(notional.multiply(MARKET_BUFFER));
                if (account != null && account.getUserId().equals(userId)
                        && account.getAvailable().compareTo(requiredReserve) < 0)
                    reasons.add("可用余额不足，预计需要冻结 " + decimal(requiredReserve));
            } else if (request.side() == Enums.Side.SELL) {
                PositionEntity position = positions.findByUserIdAndSymbol(userId, request.symbol()).orElse(null);
                if (position == null) reasons.add("无可卖持仓");
                else {
                    availableQuantity = position.getAvailable();
                    if (account != null && !position.getAccountId().equals(account.getId()))
                        reasons.add("该持仓不属于指定交易账户");
                    if (availableQuantity.compareTo(request.quantity()) < 0) reasons.add("可卖数量不足");
                }
            }
        }
        return new PreflightResult(reasons.isEmpty(), List.copyOf(reasons), quote == null ? null : quote.market(),
                quote == null ? null : quote.currency(), estimatedPrice, notional, estimatedFee,
                requiredReserve, account == null ? null : account.getAvailable(), availableQuantity);
    }

    @Transactional
    public TradeOrderEntity modifyLimit(UUID authenticatedUserId, UUID orderId,
                                        BigDecimal newLimitPrice, UUID operatorId, String idempotencyKey) {
        requireKey(idempotencyKey);
        if (newLimitPrice == null || newLimitPrice.signum() <= 0
                || newLimitPrice.stripTrailingZeros().scale() > 8)
            throw BusinessException.invalid("限价必须大于零且最多支持 8 位小数");
        TradeOrderEntity order = orders.lockById(orderId)
                .orElseThrow(() -> BusinessException.notFound("订单不存在"));
        if (!order.getUserId().equals(authenticatedUserId)) throw BusinessException.notFound("订单不存在");
        AppUserEntity user = users.lockById(order.getUserId())
                .orElseThrow(() -> BusinessException.notFound("用户不存在"));
        var previousAmendment = amendments.findByUserIdAndIdempotencyKey(authenticatedUserId, idempotencyKey);
        if (previousAmendment.isPresent()) {
            OrderAmendmentEntity previous = previousAmendment.get();
            if (!previous.getOrderId().equals(orderId)
                    || previous.getNewLimitPrice().compareTo(newLimitPrice) != 0)
                throw BusinessException.conflict("相同幂等键对应不同改单请求");
            return order;
        }
        if (!user.canTrade()) throw BusinessException.invalid("用户状态或交易权限不允许改单");
        if (order.getType() != Enums.OrderType.LIMIT) throw BusinessException.invalid("仅限价订单可以修改价格");
        if (order.getStatus() != Enums.OrderStatus.APPROVED
                && order.getStatus() != Enums.OrderStatus.PARTIAL_FILLED)
            throw BusinessException.conflict("当前订单状态不可改单");
        PriceProvider.Quote quote = prices.quote(order.getSymbol());
        if (!quote.tradable() || !quote.marketOpen()) throw BusinessException.invalid("证券不可交易或当前非交易时段");
        if (order.getCurrency() != quote.currency()) throw BusinessException.conflict("订单币种与当前证券币种不一致");
        UUID amendmentId = UUID.randomUUID();
        BigDecimal previousLimitPrice = order.getLimitPrice();
        BigDecimal reserveBefore = order.getReserved();
        if (previousLimitPrice.compareTo(newLimitPrice) == 0) {
            amendments.save(new OrderAmendmentEntity(amendmentId, authenticatedUserId, orderId,
                    idempotencyKey, previousLimitPrice, newLimitPrice, reserveBefore, reserveBefore));
            return order;
        }
        BigDecimal remaining = order.remaining();
        BigDecimal previousGross = executions.sumGrossByOrderId(order.getId());
        BigDecimal remainingGross = newLimitPrice.multiply(remaining);
        BigDecimal remainingFee = fee(previousGross.add(remainingGross)).subtract(fee(previousGross));
        BigDecimal targetReserve = order.getSide() == Enums.Side.BUY
                ? remainingGross.add(remainingFee) : BigDecimal.ZERO;

        if (order.getSide() == Enums.Side.BUY) {
            AccountEntity account = accounts.lockById(order.getAccountId())
                    .orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
            if (!account.getUserId().equals(order.getUserId()) || account.getCurrency() != order.getCurrency())
                throw BusinessException.conflict("订单资金账户归属或币种不一致");
            BigDecimal adjustment = targetReserve.subtract(order.getReserved());
            if (adjustment.signum() > 0) {
                ledger.freeze(account, adjustment, Enums.LedgerType.ORDER_FREEZE,
                        amendmentId, "ORDER_AMENDMENT", operatorId);
            } else if (adjustment.signum() < 0) {
                ledger.unfreeze(account, adjustment.abs(), Enums.LedgerType.ORDER_RELEASE,
                        amendmentId, "ORDER_AMENDMENT", operatorId);
            }
        }
        order.amendLimitPrice(newLimitPrice, targetReserve);
        amendments.save(new OrderAmendmentEntity(amendmentId, authenticatedUserId, orderId,
                idempotencyKey, previousLimitPrice, newLimitPrice, reserveBefore, targetReserve));
        return order;
    }

    @Transactional
    public TradeOrderEntity create(CreateOrder c) {
        requireKey(c.idempotencyKey());
        var previous = orders.findByUserIdAndIdempotencyKey(c.userId(), c.idempotencyKey());
        if (previous.isPresent()) return replay(previous.get(), c);
        AppUserEntity user = users.findById(c.userId()).orElseThrow(() -> BusinessException.notFound("用户不存在"));
        if (!user.canTrade()) throw BusinessException.invalid("用户状态或交易权限不允许下单");
        if (c.type() != Enums.OrderType.MARKET && c.type() != Enums.OrderType.LIMIT)
            throw BusinessException.invalid("当前仅支持 MARKET 和 LIMIT 普通订单");
        if (c.quantity() == null || c.quantity().signum() <= 0 || c.quantity().stripTrailingZeros().scale() > 0)
            throw BusinessException.invalid("数量必须是正整数");
        PriceProvider.Quote quote = prices.quote(c.symbol());
        if (!quote.tradable() || !quote.marketOpen()) throw BusinessException.invalid("证券不可交易或当前非交易时段");
        BigDecimal price = c.type() == Enums.OrderType.MARKET ? quote.lastPrice() : c.limitPrice();
        if (price == null || price.signum() <= 0) throw BusinessException.invalid("委托价格必须大于零");
        if (price.stripTrailingZeros().scale() > 8) throw BusinessException.invalid("委托价格最多支持 8 位小数");
        if (c.type() == Enums.OrderType.LIMIT && c.limitPrice() == null) throw BusinessException.invalid("限价单必须指定限价");
        BigDecimal gross = price.multiply(c.quantity());
        BigDecimal reserve = gross.add(fee(gross)).add(c.type() == Enums.OrderType.MARKET ? gross.multiply(MARKET_BUFFER) : BigDecimal.ZERO);
        AccountEntity account = accounts.lockById(c.accountId()).orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
        if (!account.getUserId().equals(c.userId())) throw BusinessException.invalid("账户归属错误");
        if (account.getCurrency() != quote.currency()) throw BusinessException.invalid("账户币种与证券币种不匹配");
        previous = orders.findByUserIdAndIdempotencyKey(c.userId(), c.idempotencyKey());
        if (previous.isPresent()) return replay(previous.get(), c);
        UUID id = UUID.randomUUID();
        BigDecimal reserved = BigDecimal.ZERO;
        if (c.side() == Enums.Side.BUY) {
            ledger.freeze(account, reserve, Enums.LedgerType.ORDER_FREEZE, id, "ORDER", c.operatorId());
            reserved = reserve;
        } else {
            PositionEntity position = positions.lockByUserAndSymbol(c.userId(), c.symbol())
                    .orElseThrow(() -> BusinessException.invalid("无可卖持仓"));
            if (!position.getAccountId().equals(account.getId())) throw BusinessException.invalid("该持仓不属于指定交易账户");
            if (position.getAvailable().compareTo(c.quantity()) < 0) throw BusinessException.invalid("可卖数量不足");
            position.freeze(c.quantity());
        }
        TradeOrderEntity order = new TradeOrderEntity(id, c.userId(), c.accountId(), c.symbol(), quote.market(),
                quote.currency(), c.side(), c.type(), c.quantity(), c.limitPrice(), reserved, c.idempotencyKey(), c.operatorId());
        order.transition(Enums.OrderStatus.PENDING);
        if (c.type() == Enums.OrderType.MARKET || c.type() == Enums.OrderType.LIMIT) order.transition(Enums.OrderStatus.APPROVED);
        return orders.save(order);
    }

    @Transactional
    public TradeOrderEntity cancel(UUID orderId, UUID operator) {
        TradeOrderEntity order = orders.lockById(orderId).orElseThrow(() -> BusinessException.notFound("订单不存在"));
        if (!(order.getStatus() == Enums.OrderStatus.CREATED || order.getStatus() == Enums.OrderStatus.APPROVED
                || order.getStatus() == Enums.OrderStatus.PARTIAL_FILLED))
            throw BusinessException.conflict("当前订单状态不可撤销");
        users.lockById(order.getUserId()).orElseThrow(() -> BusinessException.notFound("用户不存在"));
        order.transition(Enums.OrderStatus.CANCEL_PENDING);
        if (order.getSide() == Enums.Side.SELL) {
            PositionEntity position = positions.lockByUserAndSymbol(order.getUserId(), order.getSymbol()).orElseThrow();
            if (!position.getAccountId().equals(order.getAccountId())) throw BusinessException.conflict("订单持仓账户不一致");
            position.unfreeze(order.remaining());
        } else if (order.getReserved().signum() > 0) {
            AccountEntity account = accounts.lockById(order.getAccountId()).orElseThrow();
            ledger.unfreeze(account, order.getReserved(), Enums.LedgerType.ORDER_RELEASE, order.getId(), "ORDER", operator);
            order.clearReserved();
        }
        order.transition(Enums.OrderStatus.CANCELLED);
        return order;
    }

    @Transactional
    public TradeOrderEntity fill(UUID orderId, FillOrder fill) {
        if (fill == null || fill.executionId() == null) throw BusinessException.invalid("成交必须提供唯一 executionId");
        if (fill.quantity() == null || fill.quantity().signum() <= 0) throw BusinessException.invalid("成交数量必须大于零");
        TradeOrderEntity order = orders.lockById(orderId).orElseThrow(() -> BusinessException.notFound("订单不存在"));
        var previousExecution = executions.findById(fill.executionId());
        if (previousExecution.isPresent()) return replayExecution(order, previousExecution.get(), fill);
        if (!(order.getStatus() == Enums.OrderStatus.APPROVED || order.getStatus() == Enums.OrderStatus.PARTIAL_FILLED))
            throw BusinessException.conflict("订单当前状态不可成交");
        if (fill.quantity() == null || fill.quantity().signum() <= 0
                || order.getFilled().add(fill.quantity()).compareTo(order.getQuantity()) > 0)
            throw BusinessException.invalid("成交数量不合法");
        BigDecimal price = fill.price() == null ? prices.quote(order.getSymbol()).lastPrice() : fill.price();
        if (price == null || price.signum() <= 0) throw BusinessException.invalid("成交价必须大于零");

        // Stable user-level lock prevents two first fills from racing to create the same absent position.
        users.lockById(order.getUserId()).orElseThrow(() -> BusinessException.notFound("用户不存在"));
        PositionEntity position = positions.lockByUserAndSymbol(order.getUserId(), order.getSymbol()).orElse(null);
        if (position != null && !position.getAccountId().equals(order.getAccountId()))
            throw BusinessException.conflict("证券持仓已归属其他账户，不能跨账户合并成交");
        AccountEntity account = accounts.lockById(order.getAccountId()).orElseThrow(() -> BusinessException.notFound("资金账户不存在"));
        BigDecimal gross = price.multiply(fill.quantity());
        BigDecimal previousGross = executions.sumGrossByOrderId(order.getId());
        BigDecimal feeDelta = fee(previousGross.add(gross)).subtract(fee(previousGross));
        if (feeDelta.signum() < 0) throw BusinessException.conflict("累计手续费计算异常");

        if (order.getSide() == Enums.Side.BUY) {
            BigDecimal cost = gross.add(feeDelta);
            if (cost.compareTo(order.getReserved()) > 0) throw BusinessException.conflict("成交价超出冻结额度；订单未变更");
            ledger.debitFrozen(account, gross, feeDelta, Enums.LedgerType.BUY, fill.executionId(), "EXECUTION", fill.operatorId());
            if (position == null) {
                position = positions.save(new PositionEntity(UUID.randomUUID(), order.getUserId(), order.getAccountId(),
                        order.getSymbol(), prices.quote(order.getSymbol()).market(), order.getCurrency()));
            }
            position.buy(fill.quantity(), price, feeDelta);
            order.fill(fill.quantity(), cost);
        } else {
            if (position == null) throw BusinessException.conflict("成交持仓不存在");
            position.sellFrozen(fill.quantity(), price, feeDelta);
            ledger.credit(account, gross, feeDelta, Enums.LedgerType.SELL, fill.executionId(), "EXECUTION", fill.operatorId());
            order.fill(fill.quantity(), BigDecimal.ZERO);
        }
        executions.save(new TradeExecutionEntity(fill.executionId(), order.getId(), order.getUserId(),
                fill.quantity(), price, gross, feeDelta));
        if (order.getStatus() == Enums.OrderStatus.FILLED && order.getSide() == Enums.Side.BUY && order.getReserved().signum() > 0) {
            ledger.unfreeze(account, order.getReserved(), Enums.LedgerType.ORDER_RELEASE, order.getId(), "ORDER", fill.operatorId());
            order.clearReserved();
        }
        return order;
    }

    @Transactional
    public TradeOrderEntity settle(UUID id, UUID operator) {
        TradeOrderEntity order = orders.lockById(id).orElseThrow(() -> BusinessException.notFound("订单不存在"));
        order.transition(Enums.OrderStatus.SETTLED);
        return order;
    }

    private BigDecimal fee(BigDecimal gross) {
        if (gross.signum() <= 0) return BigDecimal.ZERO.setScale(8, RoundingMode.HALF_UP);
        return gross.multiply(RATE).max(MIN_FEE).setScale(8, RoundingMode.HALF_UP);
    }
    private static String decimal(BigDecimal value) {
        return value == null ? "0" : value.stripTrailingZeros().toPlainString();
    }
    private static TradeOrderEntity replay(TradeOrderEntity old, CreateOrder c) {
        boolean samePrice = old.getLimitPrice() == null ? c.limitPrice() == null
                : c.limitPrice() != null && old.getLimitPrice().compareTo(c.limitPrice()) == 0;
        if (!old.getSymbol().equals(c.symbol()) || old.getSide() != c.side() || old.getType() != c.type()
                || !old.getAccountId().equals(c.accountId()) || old.getQuantity().compareTo(c.quantity()) != 0 || !samePrice)
            throw BusinessException.conflict("相同幂等键对应不同请求");
        return old;
    }
    private static TradeOrderEntity replayExecution(TradeOrderEntity order, TradeExecutionEntity prior, FillOrder fill) {
        if (!prior.getOrderId().equals(order.getId()) || prior.getQuantity().compareTo(fill.quantity()) != 0
                || (fill.price() != null && prior.getPrice().compareTo(fill.price()) != 0))
            throw BusinessException.conflict("executionId 已用于不同成交请求");
        return order;
    }
    private static void requireKey(String key) {
        if (key == null || key.isBlank() || key.length() > 128) throw BusinessException.invalid("缺少或无效的 Idempotency-Key");
    }
}
