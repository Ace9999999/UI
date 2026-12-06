# 后端 API 草案 / 核心可运行垂直切片

本目录是与根目录静态 HTML 原型分离的 Spring Boot 3 / Java 21 服务骨架。默认数据库为 PostgreSQL；使用 Flyway 管理 schema；核心实现覆盖账户账本、订单状态机、资金冻结/解冻、买卖成交和撤单。其他产品域表与 API 合约已列入本设计，但其业务服务和 Controller 尚需按各自外部系统（支付、交易所、链节点、授信风控）接入后逐步实现。本原型不是生产金融系统。

## 1. 模块目录结构

```text
backend/
  ARCHITECTURE.md
  pom.xml
  src/main/java/com/ace999/trading/
    TradingApiApplication.java
    api/             ApiResponse、错误处理、REST Controllers、DTO 校验
    domain/          Entity、枚举、订单状态机
    repository/      Spring Data JPA、锁定查询
    service/         OrderService、LedgerService、PriceProvider
    modules/         user, asset, position, deposit, withdrawal, bank, wallet, transfer,
                     credit, vip, ipo, blocktrade, ai, notification (后续域服务包)
  src/main/resources/db/migration/V1__initial_schema.sql
  src/test/java/    状态机单元测试、Spring/H2 集成测试
```

## 2. 数据库表结构

Flyway `V1__initial_schema.sql` 建表；金额与数量用 `NUMERIC(24,8)`，不使用浮点数。核心表：`app_user`、`cash_account`、`position`、`trade_order`、`fund_ledger`、`idempotency_request`。业务扩展表：`payment_deposit`、`payout_withdrawal`、`credit_account`、`ipo_project`、`ipo_subscription`、`block_trade_product`、`block_trade_order`、`vip_order`、`ai_strategy`、`notification`、`bank_card`、`wallet_address`。字段、约束、唯一键、索引均见迁移 SQL。账户/持仓/订单带乐观锁版本；涉及资金和持仓的核心查询使用 `PESSIMISTIC_WRITE`。`fund_ledger` 的余额前后值按操作账户余额快照保存，流水不可更新或删除；生产环境应再用 DB 权限/触发器强化不可变性。

## 3. 核心实体类

已经实现的核心实体：`AppUserEntity`、`AccountEntity`、`PositionEntity`、`TradeOrderEntity`、`LedgerEntryEntity`。资金实体只暴露查询 getter，余额变更由 `LedgerService` 事务方法调用实体内部状态操作并同时写流水。持仓含 `userId/accountId/symbol/market/quantity/availableQuantity/frozenQuantity/averagePrice/currentPrice/marketValue/unrealizedProfit/realizedProfit/currency/updatedAt`。信用、充值/提现、IPO、大宗、VIP、AI、通知、银行卡和钱包目前只有迁移表与枚举/接口草案，**尚无对应的完整 Entity/Repository/Controller/Service/DTO/VO 实现**；后续 DTO/VO 不应直接暴露持卡人/钱包明文密钥等敏感数据。

## 4. 订单状态机

```text
CREATED -> PENDING | APPROVED | REJECTED | FAILED | CANCELLED
PENDING -> APPROVED | REJECTED | CANCEL_PENDING | CANCELLED | EXPIRED | FAILED
APPROVED -> PARTIAL_FILLED | FILLED | CANCEL_PENDING | CANCELLED | EXPIRED | FAILED
PARTIAL_FILLED -> PARTIAL_FILLED | FILLED | CANCEL_PENDING | CANCELLED | EXPIRED | FAILED
CANCEL_PENDING -> CANCELLED | PARTIAL_FILLED | FILLED | FAILED
FILLED -> SETTLED
终态：REJECTED / CANCELLED / EXPIRED / FAILED / SETTLED
```

代码在 `OrderStateMachine.require` 强制转换。扩展订单（IPO、BLOCK、CREDIT）可继承基础订单或建立专有状态机，不应绕开 domain transition。

## 5. 资金状态机

充值：`CREATED -> WAITING_PAYMENT -> PAYMENT_RECEIVED -> PENDING_REVIEW -> APPROVED -> COMPLETED`；审核可 `REJECTED`，已入账的业务只通过补偿流水进入 `REFUNDED`，支付通知使用支付方事件 ID 幂等。
提现：`CREATED -> PENDING_REVIEW -> APPROVED -> PROCESSING -> COMPLETED`；审核拒绝为 `REJECTED`，用户撤回为 `CANCELLED`，通道失败为 `FAILED`；创建时冻结本金与手续费，成功扣除冻结余额，失败/取消统一解冻。
状态转换校验在 `FundingStateMachine` 中实现并有单元测试。账本不是业务状态机：冻结 `available -> frozen`、解冻 `frozen -> available`、入账/支出各生成不可变流水；同一业务事件唯一约束阻止重复记账。充值/提现目前尚无持久化状态实体或 Controller/Service，只有可复用状态机。

## 6. API 接口列表（统一 `/api/v1`，统一 `ApiResponse<T>`）

| 域 | 核心端点（草案） | 状态 |
|---|---|---|
| 用户/认证/KYC/VIP | `POST /users`、`POST /auth/login|refresh|logout`、`PATCH /users/{id}/status`、`POST /users/{id}/kyc/review`、`GET /users/{id}`、`PATCH /users/{id}/vip` | UI 演示已有；后端合约待实现 |
| 资产/账本 | `GET /accounts/{id}`、`GET /users/{id}/accounts`、`GET /users/{id}/ledger`、`POST /accounts/{id}/freeze|unfreeze`、`POST /transfers` | 查询 Controller + 核心 LedgerService 已实现；其他端点待接 |
| 持仓 | `GET /users/{id}/positions?state=open|closed`、`POST /positions/adjust`、`POST /positions/{id}/freeze|unfreeze` | 表结构已规划，需补 Controller/服务 |
| 行情/订单/成交 | `GET /markets`、`GET /instruments`、`GET /instruments/{symbol}`、`POST /orders`、`GET /orders/{id}`、`POST /orders/{id}/cancel`、`POST /orders/{id}/fills`、`POST /orders/{id}/settle` | 创建/撤单/成交/结算及账本服务实现；行情为 Demo Provider |
| 充值/提现 | `POST/GET /deposits`、`POST /deposits/{id}/payment-events`、`POST /deposits/{id}/review`、`POST /deposits/{id}/refund`；`POST/GET /withdrawals`、`POST /withdrawals/{id}/review|execute|fail|cancel` | schema/状态草案，支付通道/完整服务待接入 |
| 银行卡/钱包 | `/bank-cards` CRUD/default/verify；`/wallet-addresses` CRUD/default/validate；`/wallet-transactions` | schema/合约规划，真实 PSP/链校验待接 |
| 信用交易 | `GET /credit/limits`、`POST /credit/applications`、`POST /credit/applications/{id}/review`、`GET /credit/margin`、`POST /credit/liquidations`、`POST /credit/settlements` | 核心计算设计，信贷引擎待接 |
| VIP 产品/订单 | `GET /vip/tiers|benefits|fees|limits|products`、`POST /vip/orders`、`POST /vip/orders/{id}/review|settle` | schema/合约规划，定价与权益核算待接 |
| IPO | `GET /ipo/projects`、`GET /ipo/projects/{id}`、`POST /ipo/subscriptions`、`POST /ipo/subscriptions/{id}/allocation`、`POST /ipo/subscriptions/{id}/settle` | schema/合约规划，发行数据与中签服务待接 |
| 大宗交易 | `GET /block-trades/products`、`POST /block-trades/orders`、`POST /block-trades/orders/{id}/review|complete|cancel|settle` | schema/合约规划，OTC 对手方及结算待接 |
| AI 策略 | `/ai/strategies` CRUD/enable/disable、`POST /ai/strategies/{id}/signals`、`POST /ai/signals/{id}/orders` | schema/合约规划，策略运行器/风控待接 |
| 通知 | `GET /notifications`、`POST /notifications/{id}/read`；领域事件内部发布 | schema/枚举规划，邮件/SMS/Push provider 待接 |

错误码建议：`40000` 参数错误、`40001` 业务校验失败、`40100` 未认证、`40300` 无权限、`40401` 资源不存在、`40901` 状态冲突/幂等冲突、`42200` 风控拒绝、`50000` 内部错误。生产 API 应添加 OAuth/JWT、RBAC、速率限制、审计、requestId 传播与防重放。

## 7–9. Service/订单/冻结代码

主要可执行代码：`service/OrderService.java` 与 `service/LedgerService.java`。`create` 校验用户、权限、市场、证券、价格、数量、币种、余额/持仓；买入冻结 `notional + fee (+市价缓冲)`；卖出冻结可用持仓；使用 `Idempotency-Key` 和 DB 唯一键防止重复创建。`fill` 在事务内消费冻结资金或持仓、更新加权平均成本/已实现损益、生成流水；最后一笔成交释放超额预占。`cancel` 先走状态机再释放未成交预占。事务失败抛异常由 Spring 回滚。

注意：当前 demo 市价、手续费和风控数字只是示范参数；实时价格、开市时间、真实费率、借贷利息、交易所成交回报与清算必须来自受信服务，不能把 `DemoPriceProvider` 直接投入生产。管理员操作者 ID 在 API 里暂作为字段/头部占位；上线前必须由认证上下文注入，不可信任客户端自报。

## 10. 测试与运行

`OrderStateMachineTest`、`FundingStateMachineTest` 覆盖合法/非法转换；`AccountLedgerIntegrationTest` 与 `OrderLifecycleIntegrationTest` 在 H2 + Flyway 集成环境验证冻结/解冻、买单部分成交、幂等重放、撤单及流水。运行 `./mvnw test`。当前测试结果：9 项通过。本文及核心代码是首个后端切片，不包含真实银行、证券、币链、身份认证、AI 自动交易或法律/合规控制；投入生产前必须补齐各域 Controller/Service/Repository/DTO/VO、provider 契约测试、并发/故障注入、对账与安全审计。
