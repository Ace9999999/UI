# Trading UI：GitHub Actions + Vercel 部署

本仓库的 `main` 分支在 `public/` 下保存可直接发布的 Trading UI。`.github/workflows/deploy-trading-ui.yml` 会在部署相关文件变更后检查配置，将提交中的 `public/` 导出到独立目录，再通过 Vercel CLI 发布。

## GitHub Actions 认证

工作流使用 GitHub OIDC 获取短期 Vercel 凭据。Vercel 的 `trading-ui-main-production` 策略只允许 `Ace9999999/UI` 的 `main` 分支上此工作流的 `production` 环境部署指定项目。

在 `Ace9999999/UI` 的 `production` Environment Secrets 中配置两个 ID：

- `VERCEL_ORG_ID`：Vercel Team/账户 ID。
- `VERCEL_PROJECT_ID`：承载 Trading UI 的 Vercel 项目 ID。

工作流无需配置长期 `VERCEL_TOKEN`。

## Vercel 项目

将项目根目录设为 `public`，框架选择 **Other**，关闭安装与构建命令，输出目录设为 `.`。工作流从包含 `public/` 的导出目录调用 Vercel，项目设置会应用这一层根目录。Team/账户 ID 和 Project ID 可从 Vercel 项目设置复制。

## 自定义域名

在 Vercel 项目 **Settings → Domains** 中添加：

```text
trade.sasakic.cc
```

然后按照 Vercel 显示的 DNS 目标更新 Cloudflare DNS。当前域名原先指向 Manus：

```text
trade.sasakic.cc CNAME cname.manus.space
```

切换到 Vercel 后，应删除旧记录，并使用 Vercel 域名页面给出的 CNAME 目标（通常是 `cname.vercel-dns.com`，以控制台实际显示为准）。如果 Cloudflare 使用代理，建议先关闭代理（DNS only）完成验证。

## 触发部署

配置 OIDC 策略和两个项目 ID 后，可在 Actions 页面手动运行 `Deploy Trading UI to Vercel`，或向 `main` 推送涉及 `public/` 的提交。成功后访问：

- `https://trade.sasakic.cc/`
- `https://trade.sasakic.cc/client/`
- `https://trade.sasakic.cc/login/`
