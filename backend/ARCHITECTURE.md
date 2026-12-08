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

已经实现的核心实体：`AppUserEntity`、`AccountEntity`、`PositionEntity`、`TradeOrderEntity`、`LedgerEntryEntity`，以及本轮新增的充值与提现实体。新注册用户会在同一注册事务中获得 MXN、USD、USDT 的 MAIN/TRADING 零余额账户，不产生入账或资金流水。余额变更由 `LedgerService` 事务方法调用实体内部状态操作并同时写流水。持仓含 `userId/accountId/symbol/market/quantity/availableQuantity/frozenQuantity/averagePrice/currentPrice/marketValue/unrealizedProfit/realizedProfit/currency/updatedAt`。信用、IPO、大宗、VIP、AI、通知、银行卡和钱包仍只有迁移表与枚举/部分接口规划；后续 DTO/VO 不应直接暴露持卡人/钱包明文密钥等敏感数据。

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
状态转换校验在 `FundingStateMachine` 中实现并有单元/集成测试。账本不是业务状态机：冻结 `available -> frozen`、解冻 `frozen -> available`、入账/支出各生成不可变流水；同一业务事件唯一约束阻止重复记账。当前人工版已实现充值和提现实体、Repository、Controller 与 Service，外部收付仍未接入。

## 6. API 接口列表（统一 `/api/v1`，统一 `ApiResponse<T>`）

| 域 | 核心端点（草案） | 状态 |
|---|---|---|
| 用户/认证/KYC/VIP | `POST /users`、`POST /auth/login|refresh|logout`、`PATCH /users/{id}/status`、`POST /users/{id}/kyc/review`、`GET /users/{id}`、`PATCH /users/{id}/vip` | UI 演示已有；后端合约待实现 |
| 资产/账本 | `GET /accounts/{id}`、`GET /users/{id}/accounts`、`GET /users/{id}/ledger`、`POST /accounts/{id}/freeze|unfreeze`、`POST /transfers` | 查询 Controller + 核心 LedgerService 已实现；其他端点待接 |
| 持仓 | `GET /users/{id}/positions?state=open|closed`、`POST /positions/adjust`、`POST /positions/{id}/freeze|unfreeze` | 表结构已规划，需补 Controller/服务 |
| 行情/订单/成交 | `GET /markets`、`GET /instruments`、`GET /instruments/{symbol}`、`POST /orders`、`GET /orders/{id}`、`POST /orders/{id}/cancel`、`POST /orders/{id}/fills`、`POST /orders/{id}/settle` | 创建/撤单/成交/结算及账本服务实现；行情为 Demo Provider |
| 充值/提现 | `POST/GET /payments/deposits`、`GET /payments/deposits/{id}`、`POST /admin/funding/deposits/{id}/receive|approve|reject`；`POST/GET /withdrawals`、`GET /withdrawals/{id}`、`POST /withdrawals/{id}/cancel`、`GET /admin/funding/withdrawals` 与管理员状态动作 | 人工审核 API 与账本流程已实现；支付/出款 provider 与目的地验证待接 |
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

注意：当前 demo 市价、手续费和风控数字只是示范参数；实时价格、开市时间、真实费率、借贷利息、交易所成交回报与清算必须来自受信服务，不能把 `DemoPriceProvider` 直接投入生产。本轮人工充值/提现审核的操作者已从认证 principal 获取；其他尚未接入完整管理权限模型的业务域仍须从认证上下文取得操作人，不可信任客户端自报。

## 10. 测试与运行

`OrderStateMachineTest`、`FundingStateMachineTest` 覆盖合法/非法转换；`AccountLedgerIntegrationTest`、`OrderLifecycleIntegrationTest`、`FundingConsistencyIntegrationTest` 与 `WithdrawalLifecycleIntegrationTest` 在 H2 + Flyway 集成环境验证状态、幂等、冻结/解冻、结算及流水。运行 `./mvnw test`；测试数量和 PostgreSQL 并发专项是否执行以当前 Surefire 报告为准。本文及核心代码是后端可运行切片，不包含真实银行、证券、币链、AI 自动交易或法律/合规控制；投入生产前必须补齐各域 Controller/Service/Repository/DTO/VO、provider 契约测试、并发/故障注入、对账与安全审计。

## 11. 人工审核资金流程（当前实现边界）

用户充值申请：`POST /api/v1/payments/deposits`，本人查询：`GET /api/v1/payments/deposits`（最多 100 条）及 `GET /api/v1/payments/deposits/{id}`（严格 owner scope）。管理队列：`GET /api/v1/admin/funding/deposits`；人工操作：`POST /api/v1/admin/funding/deposits/{id}/receive|approve|reject`，请求体使用 `{manualReference,reason}`（未收款申请的 reject 可仅传 reason）。receive 仅作线下到账核实并转入审核队列，不记账；approve 从已收款审核状态转 APPROVED->COMPLETED，并在同一事务通过 LedgerService 入账；reject 不入账，支持拒绝未付款申请或拒绝已核实收款。人工 reference 独立于支付商 provider reference，并由数据库唯一索引防止跨充值重复认领。管理员权限为 FUNDING_REVIEW / FUNDING_SETTLE，注册默认权限不含这些代码，操作者从认证 principal 取值，动作写 `admin_audit`。

以上**不是自动收款或自动出款**：没有接入支付商户、第三方支付处理、验签回调、自动出款或支付 webhook；服务层历史 callback 方法不应映射为公开 endpoint。管理员只能在独立核实线下资金后手动填写真实人工 reference 与原因，禁止虚构 reference。银行卡/钱包表包含状态与验证字段，但项目没有面向用户的目的地绑定/验证 API；提现目标查询只返回真实、已验证、有效且币种匹配的既有目标，无目标时提现会被安全拒绝。

通用 admin 审核权限仅能由具备权限管理能力的操作者显式授予；普通用户不能自行授权。人工审核逻辑不构成生产支付接入；尚无目的地绑定/验证工作流与自动出款。

### 人工审核提现（新增，默认关闭）

提现接口：`POST /api/v1/withdrawals` `{accountId,destinationId,amount,idempotencyKey}`，本人记录最多 100 条及 owner-scoped 详情；仅 `PENDING_REVIEW` 可取消。`GET /api/v1/funding/withdrawal-status` 返回服务端提现开关。管理员队列为 `GET /api/v1/admin/funding/withdrawals`，approve/reject/process/complete/fail 分别经过 `FUNDING_SETTLE` 或 `FUNDING_REVIEW` 权限校验；complete/fail 记录 `{manualReference,reason}`，操作者来自认证 principal，每次管理员状态动作同事务写入 `admin_audit`。冻结、解冻及完成扣款只经 `LedgerService` 生成流水，合法状态转换由 `FundingStateMachine.require` 校验；金额、费用和限额均服务端计算，幂等重放必须一致匹配账户、金额及目标。

`WITHDRAWAL_ENABLED` 默认 `false`；启用时还必须显式配置费率、固定手续费（可显式配置为 0）、正数单笔上限与每日限额，否则服务启动失败。费用由服务端按币种精度计算；每日上限按滚动 24 小时、同一用户及同一币种分别累计，计入有效申请的金额+手续费。无已验证目标时目标列表为空且不能提现。银行卡仅接受本人 `ownership_verified=true AND status='ACTIVE'`，钱包仅接受本人 `status IN ('ACTIVE','VERIFIED')`，并匹配账户币种。本项目**尚无绑卡/绑定钱包及验证工作流**，不可通过客户端伪造 verified 状态。complete/fail 只是管理员手工记录线下出款结果，不调用银行/钱包支付 API，也不提供公开未验签回调；真实银行/钱包支付 API 与目标绑定/验证链路仍未实现。
