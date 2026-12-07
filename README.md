# UI 设计稿

| 类别 | 入口 |
| --- | --- |
| 登录页 | [纯黑主题动效版](login/index.html) |
| 客户端前台 | [可点击精修 v2](client/index.html) |
| 总账户后台 | [可点击精修 v2](admin/master/index.html) |
| 后台用户与子账户 | [资产与流水原型](后台_用户与子账户_资产流水.html) |
| 历史归档 | [UI 设计 ZIP](archive/UI%E8%AE%BE%E8%AE%A1.zip) |

表中页面为独立 HTML 原型。历史 ZIP 中保留三端合版及其子账户页面。

## 客户端扩展源码

- `account-ui-modules.js`、`trading-ui-modules.js`：移动端账户、市场、订单、持仓及资金服务扩展。
- `web-account-ui.js`、`web-investment-ui.js`：桌面端账户与投资服务扩展。
- `trade-demo-interactions.js`：稳定外层文档中的交易 iframe 本地交互监听器；模拟下单仅保存在浏览器中。
- `client/index.html`：已嵌入以上扩展脚本的可点击前台原型。

修改扩展源码后，在仓库根目录运行 `python3 embed-account-ui.py`，脚本会更新 `client/index.html`。页面中的余额、订单、行情与资金记录仍是演示数据；登录页已接入注册、登录、当前用户、Token 刷新和退出 API。

## 后端参考实现

Java 后端位于 `backend/`。当前登录与权限 API 说明见 [`backend/docs/identity-auth.md`](backend/docs/identity-auth.md)，接口目录见 `backend/ARCHITECTURE.md` 与 [`后台接口联调对接清单.md`](后台接口联调对接清单.md)。认证接入现有 `com.ace999.trading` 应用；详细能力边界和本地测试方法以后端文档为准。

认证 CORS 与登录页 API 联调说明见 [`backend/docs/identity-auth.md`](backend/docs/identity-auth.md)；前台验收记录见 [`UI验收报告.md`](UI验收报告.md)。

## Mercado Pilot 本地联调

使用带有后端依赖的 Python 环境，启动隔离测试服务。`--backend-git` 指向含后端提交 `51aedf27edca478ac30567a1f2cfc97513438746` 的 Git 仓库。

```powershell
python tests/serve_pilot_integration.py --backend-git <本地后端仓库路径>
```

打开 `http://127.0.0.1:8081/`，从统一登录入口进入工作台。本地测试邀请码为 `local-pilot-fixture`。后端在 `127.0.0.1:47327` 使用隔离 SQLite，把交易时间固定在三个市场都开盘的模拟演练时段。行情使用模拟回放，所有委托使用 `local` 路由。原交易页可从 `/client/demo.html` 打开。

| 路由 | 本地角色与内容 |
| --- | --- |
| `/login/` | 动态登录与客户注册 |
| `/client/` | `tester`，行情、委托、持仓和资金 |
| `/sub-account/` | `sub_account`，仅展示专用接口授权的账户和订单 |
| `/admin/` | `admin` 或 `operator`，客户与订单总览 |
| `/client/demo.html` | 离线模拟交易 |

统一登录沿用独立的客户和运营 API 会话。运营浏览器测试需要启动前设置 `PILOT_TEST_ADMIN_LOGIN`、`PILOT_TEST_ADMIN_PASSWORD`、`PILOT_TEST_OPERATOR_LOGIN`、`PILOT_TEST_OPERATOR_PASSWORD`，并在同一环境运行测试。使用专为隔离测试生成的账号。当前后端未提供子账户身份和数据接口，子账户页面通过 `/api/ops/sub-account/me` 和 `/api/ops/sub-account/dashboard` 的浏览器测试契约验证。

使用同一个服务运行浏览器联调测试。测试只允许向该本机前端和模拟后端发请求。

```powershell
$env:PILOT_TEST_INVITE = 'local-pilot-fixture'
python -m pytest --browser-channel chrome tests/test_pilot_integration.py
```
