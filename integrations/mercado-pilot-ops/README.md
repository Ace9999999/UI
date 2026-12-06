# Mercado Pilot 运营后台

这里保存 2026-12-07 完成主账号与子账号联调的运营后台版本。

- [api/](api/) 保存当前 Pilot FastAPI 源码、依赖和账号回归测试。客户接口入口为 `backend.pilot_server:app`，运营接口入口为 `backend.pilot_ops:app`。
- [ops-web/](ops-web/) 保存 Vercel 上运行的 Next.js 运营后台、深色入口、品牌资源和读取同源应用 API 的客户镜像。
- [acceptance/](acceptance/) 保存测试与正式域名验收回执。账号写流程只使用临时 SQLite 和隔离账号。
- [客户前端仓库](https://github.com/Ace9999999/mercado-pilot-frontend)

## 构建和验收

在 `ops-web/` 使用 Node.js 24 和 pnpm 10，执行 `pnpm install --frozen-lockfile` 后运行 `pnpm build`。可在构建前通过 `PILOT_OPS_ORIGIN` 指定隔离运营 API 地址。运营后台请求使用同源 `/api/ops`。

在 `api/` 使用 Python 3.12，执行 `python -m pip install -r requirements-lock-win-py312.txt` 并创建 `.runtime/`。运行账号接口回归：

```powershell
New-Item -ItemType Directory -Force .runtime | Out-Null
python -m unittest -v tests.test_pilot_ops tests.test_pilot_suboperator_permissions tests.test_pilot_delegated_trades tests.test_customer_mirror tests.test_service_workflows
```

正式部署 `dpl_34Nj6fVVT56YDuR7hkhG7FassTgA` 的首页、登录、镜像资源和匿名 API 鉴权已验证。真实生产账号登录及写入尚未复测。
