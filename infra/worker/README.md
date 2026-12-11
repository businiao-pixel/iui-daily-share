# 外部定时器（Cloudflare Worker Cron）

## 当前状态：已部署

| 项 | 值 |
|---|---|
| Worker 名 | `iui-cron` |
| 地址 | `https://iui-cron.andyxiao520.workers.dev` |
| Cron | `*/10 0-14 * * *`（UTC → 北京 08:00–22:50 每 10 分钟，90 次/天） |
| Secret | `GH_TOKEN`（细粒度 PAT，Contents: Read and write） |
| 首次验证 | 2026-12-11 15:30:55 北京，`repository_dispatch` 起跑，13 秒跑完 ✅ |

GitHub 侧的 `schedule` 已相应砍到只剩 `7 19 * * *`（每日 03:07 全量兜底）。

> 注意：`workers.dev` 在中国大陆网络下常被拦（本机实测 `CONNECT tunnel failed, 502`），
> 所以「浏览器打开 Worker 地址自测」这一步可能失败——**这不代表 Worker 有问题**，
> 定时触发跑在 Cloudflare 侧，与本地能否访问无关。要判断是否生效，直接看仓库 Actions 记录。

## 为什么需要它

GitHub 原生 `schedule` 是 **best-effort**：负载高时会延迟，排队久了直接丢槽。
本项目实测过两种状态：

| 时间 | 现象 |
|---|---|
| `*/20 0-3`（整点对齐） | 10:25 触发过一次，随后 10:40 / 11:00 / 11:20 / 11:40 四个槽位全空 |
| `3-59/10`（范围+步长） | 改完后 2 小时内 0 次触发，怀疑解析歧义 |
| `^13:19` 手动 dispatch | 20 秒内起跑，30 秒完成 ✅ |

所以稳定触发必须来自外部：**Cloudflare Worker Cron → GitHub `repository_dispatch`**。
GitHub 那边的 `schedule` 只保留每日 03:07 的全量兜底。

## 部署（网页版，约 3 分钟，无需装任何东西）

1. 打开 <https://dash.cloudflare.com> → **Workers & Pages** → **Create** → **Worker**
2. 名字填 `iui-cron` → **Deploy**（先部署默认的 Hello World）
3. 点 **Edit code**，把本目录 `worker.js` 的内容整段粘贴覆盖 → **Deploy**
4. 回到 Worker 页面 → **Settings** → **Variables and Secrets** → **Add**
   - 类型选 **Secret**，名字 `GH_TOKEN`
   - 值填 GitHub 细粒度 PAT（Repository access 选 `businiao-pixel/iui-daily-share`，
     Permissions 里 **Contents = Read and write** 即可）
5. **Settings** → **Trigger Events** → **Cron Triggers** → **Add**
   - 填 `*/10 0-14 * * *`（北京时间 08:00–22:50 每 10 分钟）
6. 自测：浏览器打开 `https://iui-cron.<你的子域>.workers.dev/?mode=full`
   - 返回 `dispatched 204 (full)` 即成功
   - 去仓库 Actions 页面应能看到一条 `repository_dispatch` 运行

## 用 wrangler 部署（可选）

```bash
cd infra/worker
npx wrangler deploy
npx wrangler secret put GH_TOKEN      # 粘贴 PAT
```

## 验证与排错

- Worker 日志：Cloudflare 控制台 → Worker → **Logs**，每次触发会打印 `dispatched 204`
- GitHub 侧：`Actions` → 运行事件显示 `repository_dispatch`
- 若返回 `401`：PAT 过期或权限不含 Contents write
- 若返回 `404`：PAT 的 Repository access 没勾到本仓库
- 若返回 `403`：触发太频繁被限流（正常不会，GitHub 允许每分钟多次 dispatch）

## 上线后建议

Worker 跑稳一两天后，可以把 `.github/workflows/daily.yml` 里的高频 `schedule`
只留 `7 19 * * *`（每日全量兜底），其余交给 Worker —— 避免同一分钟两路重复触发。
