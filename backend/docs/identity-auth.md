# 登录、会话与权限接口

本文说明已整合进现有 `com.ace999.trading` Spring Boot 应用的认证与权限实现。`login/index.html` 已接入注册、登录、当前用户、Token 刷新和退出 API；`client/index.html` 的账户、行情与交易数据仍为本地演示数据。

## 实现范围

- 在现有 `app_user` 用户实体与 UUID 主键上扩展认证；`loginId` 存入既有 `email` 字段并按 `trim + lowercase` 规范化。当前校验允许用户名样式标识，尚未强制 RFC 邮箱格式；若产品要求只能用邮箱，应在上线策略中收紧 DTO/服务校验。
- 密码以 BCrypt（cost 12）保存；密码长度为 12–128 个字符，并受 BCrypt 72 UTF-8 字节限制。
- access / refresh token 是随机 opaque token；数据库只保存 SHA-256 摘要。默认 access 有效期 15 分钟、refresh 有效期 14 天，可通过 `app.auth.access-token-minutes`、`app.auth.refresh-token-days` 覆盖。
- access token 用法：`Authorization: Bearer <accessToken>`。刷新会轮换该会话的 token 对；退出和改密会撤销相关会话。
- 用户状态枚举：`REGISTERED`、`KYC_PENDING`、`KYC_APPROVED`、`ACTIVE`、`FROZEN`、`CLOSED`。状态由管理员接口按允许的状态转移更新。
- 默认新注册账户为 `REGISTERED`、`VIP_0`，并获得基础只读/提交 KYC 权限；注册不会自动授予下单或管理员权限。

## 统一响应

成功响应使用现有封装：

```json
{
  "code": 0,
  "message": "success",
  "data": {},
  "requestId": "请求编号"
}
```

失败响应由统一异常处理器封装，`code` 为业务错误码。调用方应同时检查 HTTP 状态与 `code`，不要将失败响应中的 `data` 当作业务结果。

## API 清单

所有接口均以 `/api/v1` 为前缀。除注册、登录、刷新外，均需按下表附带 Bearer access token。

| 方法 | 路径 | 认证/权限 | 用途 |
| --- | --- | --- | --- |
| `POST` | `/auth/register` | 公开 | 注册并立即创建会话 |
| `POST` | `/auth/login` | 公开 | 使用注册时的 `loginId` 与密码登录；冻结、关闭或无密码哈希的旧账户不能登录 |
| `POST` | `/auth/token/refresh` | 公开，需 refresh token | 刷新并轮换 token |
| `POST` | `/auth/logout` | Bearer | 撤销当前会话 |
| `POST` | `/auth/password` | Bearer | 使用当前密码修改密码，并撤销该用户现有会话 |
| `GET` | `/users/me` | `USER_PROFILE_READ` | 获取当前用户资料 |
| `GET` | `/users/me/permissions` | Bearer | 获取当前用户权限 |
| `GET` | `/admin/users/{userId}/permissions` | `USER_PERMISSION_ADMIN` | 管理员读取指定用户权限 |
| `PUT` | `/admin/users/{userId}/permissions` | `USER_PERMISSION_ADMIN` | 授予/撤销权限，写管理员审计 |
| `PATCH` | `/admin/users/{userId}/status` | `USER_STATUS_ADMIN` | 更新用户状态与交易开关，写管理员审计 |

### 请求体示例

注册和登录：

```json
{"loginId":"user@example.com","password":"at-least-12-characters"}
```

成功的注册/登录响应 `data` 包含 `accessToken`、`refreshToken`、`expiresInSeconds` 与 `user`。`user` 含 `id`、`loginId`、`status`、`tradeEnabled`、`vipTierCode`、`createdAt`。

刷新：

```json
{"refreshToken":"<refreshToken>"}
```

改密：

```json
{"currentPassword":"<current-password>","newPassword":"<new-password>"}
```

授予/撤销权限：

```json
{"grant":["ORDER_CREATE"],"revoke":["ORDER_CANCEL"]}
```

更新用户状态：

```json
{"status":"ACTIVE","tradeEnabled":true,"reason":"人工审核通过"}
```

权限代码目前包括：`USER_PROFILE_READ`、`ACCOUNT_READ`、`LEDGER_READ`、`MARKET_READ`、`ORDER_READ`、`ORDER_CREATE`、`ORDER_CANCEL`、`ORDER_SETTLE_ADMIN`、`KYC_SUBMIT`、`USER_PERMISSION_ADMIN`、`USER_STATUS_ADMIN`。

## 现有业务接口的认证保护

- `GET /api/v1/accounts/{id}` 与 `GET /api/v1/accounts/by-user/{userId}` 要求 `ACCOUNT_READ`，并仅允许读取当前认证用户拥有的账户；越权以“未找到”方式拒绝。
- `GET /api/v1/users/{userId}/ledger` 要求 `LEDGER_READ`，仅允许当前用户查询自己的流水。
- `POST /api/v1/orders` 要求 `ORDER_CREATE` 和 `Idempotency-Key` 请求头；订单用户与操作人取自 Bearer 主体，忽略请求体里的兼容字段 `userId`、`operatorId`。
- `POST /api/v1/orders/{id}/cancel` 要求 `ORDER_CANCEL`，且只能撤销自己的订单。
- `POST /api/v1/orders/{id}/fills`、`POST /api/v1/orders/{id}/settle` 要求 `ORDER_SETTLE_ADMIN`。

上述内容不等同于全量交易、结算或资金产品实现；请以 `backend/ARCHITECTURE.md` 和现有服务代码为准。

## V2 数据库迁移与升级注意事项

`backend/src/main/resources/db/migration/V2__identity_auth_sessions.sql` 通过 Flyway 扩展现有 V1，不重写远端 V1：

- 在 `app_user` 增加 `email_normalized` 与可空 `password_hash`；
- 创建 `auth_session`、`user_permission`、`admin_audit` 表及索引。

迁移会把既有邮箱规范化后增加唯一索引。如果生产数据中存在 trim/lower 后重复的邮箱，V2 会失败；上线前先盘点并人工消歧：

```sql
SELECT lower(trim(email)) AS normalized_email, count(*)
FROM app_user
GROUP BY lower(trim(email))
HAVING count(*) > 1;
```

历史账户没有密码哈希，不能使用本接口直接登录；上线前必须设计经验证的凭据设置/重置流程。当前代码**没有**找回密码邮件、验证码、MFA、KYC 资料采集或审核工作流、VIP 升降级服务，也没有管理员种子账户。首位管理员应由部署负责人通过受控、可追溯的运维流程授予权限，不能向公开注册接口开放管理员自助提权。数据库默认配置及本地 H2 测试不代表已完成生产 PostgreSQL 部署验证。

## 本地验证

### CORS 与登录页联调

后端仅对 `app.cors.allowed-origins` 中的精确来源开放 `/api/**`，默认允许 `http://127.0.0.1:8001` 和 `http://localhost:8001`。部署到其他来源时设置逗号分隔的 `CORS_ALLOWED_ORIGINS`，例如：

```bash
CORS_ALLOWED_ORIGINS=https://ui.example.test mvn spring-boot:run
```

不要在生产配置中使用 `*`。登录页默认请求 `http://127.0.0.1:8080/api/v1`；可在页面 URL 使用 `?apiBase=https%3A%2F%2Fapi.example.test%2Fapi%2Fv1` 覆盖，或在加载脚本前设置 `window.UI_API_BASE`。Token 当前仅保存在 `sessionStorage`，页面关闭后清除，适用于联调而非生产级凭据存储；生产环境应评估 HttpOnly、Secure、SameSite Cookie 与 CSRF 防护方案。

认证浏览器回归（要求后端及静态前端服务已启动）：

```bash
FRONT_BASE_URL=http://127.0.0.1:8001 python3 -m pytest -q tests/test_auth_frontend_api.py
```

从 `backend/` 运行：

```bash
mvn test
```

测试覆盖认证/刷新/退出/改密、管理员权限与状态变更、未认证拒绝、账户/流水归属隔离和订单创建权限保护。前台回归：

```bash
FRONT_BASE_URL=http://127.0.0.1:8001 python3 -m pytest -q tests/test_front_trade_flow.py
```

该回归只测试纯静态原型的本地买卖交互，不调用 API，也不发起真实交易。
