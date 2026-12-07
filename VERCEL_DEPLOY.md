# Trading UI：GitHub Actions + Vercel 部署

本仓库的 `main` 分支在 `public/` 下保存可直接发布的 Trading UI。工作流文件 `.github/workflows/deploy-trading-ui.yml` 会在 `public/` 或工作流发生变化时自动执行：安装 Vercel CLI、拉取项目配置、构建并发布生产版本。

## GitHub Secrets

在 `Ace9999999/UI` 的 **Settings → Secrets and variables → Actions** 中添加以下三个 Repository secrets：

- `VERCEL_TOKEN`：Vercel 账户创建的个人访问令牌。
- `VERCEL_ORG_ID`：Vercel Team/账户 ID。
- `VERCEL_PROJECT_ID`：承载 Trading UI 的 Vercel 项目 ID。

这些值只作为 GitHub Actions Secrets 使用，不要提交到仓库，也不要发送到聊天中。

## Vercel 项目

将项目根目录设为仓库中的 `public/` 目录，框架选择 **Other**，构建命令留空或关闭，输出目录留空。也可以先在本地运行 `vercel link`，将 `public/` 关联到目标项目，再从项目设置中复制 Team/账户 ID 和 Project ID。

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

添加三个 Secrets 后，可在 Actions 页面手动运行 `Deploy Trading UI to Vercel`，或向 `main` 推送涉及 `public/` 的提交。成功后访问：

- `https://trade.sasakic.cc/`
- `https://trade.sasakic.cc/client/`
- `https://trade.sasakic.cc/login/`
