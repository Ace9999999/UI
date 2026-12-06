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
