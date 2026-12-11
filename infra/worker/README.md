# 外部定时器（Cloudflare Worker Cron）

## 当前状态：已部署

| 项 | 值 |
|---|---|
| Worker 名 | `iui-cron` |
| 地址 | `https://iui-cron.andyxiao520.workers.dev` |
| Cron | `*/10 0-14 * * *`（UTC → 北京 08:00–22:50 每 10 分钟，90 次/天） |
| Secret | `GH_TOKEN`（细粒度 PAT，Contents: Read and write，**到期 2027-03-10 17:47 北京时间**） |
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

## PAT 到期与管道看门狗

`GH_TOKEN` 是细粒度 PAT，**有硬过期时间**（目前 2027-03-10 17:47 北京时间）。
到期或被吊销后，Worker 的 dispatch 全部返回 401 —— GitHub 侧连一条 run 都不会产生，
既不失败也不告警，站点会**静默**退化成「每天只跑一次全量」。

`.github/workflows/daily.yml` 里的 `Pipeline watchdog` 就是补这个盲区：
它挂在每日 03:07 的全量 run 上，查「今天（UTC）触发了几次 `repository_dispatch`」，
低于 70 次（正常 90 次，容忍 22% 抖动）就 `exit 1`，复用 `Notify on failure` 发邮件。
所以断流最迟次日凌晨 3 点多就会被发现，而不是等到某天发现内容不更新。

检查点还有一个前提：**每日全量 run 本身走 schedule，不依赖 PAT**，所以它一定跑得起来。

### 换 token（顺序不能反）

1. GitHub → <https://github.com/settings/tokens?type=beta> → 点开这个 token
2. 优先点右上 **Regenerate token**（权限配置保持不变，最省事）
   - 若 Regenerate 后过期时间没有顺延，改用新建：Repository access 选 `businiao-pixel/iui-daily-share`，
     Permissions 里 **Contents = Read and write**，其余留空
3. 复制新值（**不要贴进聊天或截图**，GitHub secret scanning 会扫描并自动吊销泄露的 token）
4. **立刻**去 Cloudflare → `iui-cron` → Settings → Variables and Secrets → 改 `GH_TOKEN` → 保存
5. 确认新值生效后，再删掉旧 token

> 顺序反了（先删旧再换新）会在中间那几分钟里 401，最多丢几拍探测，
> 下一次 Worker 触发就会自愈，不会污染数据。

### 查当前 token 到期时间

```bash
curl -sI -H "Authorization: Bearer $TOKEN" https://api.github.com/user \
  | grep -i github-authentication-token-expiration
# github-authentication-token-expiration: 2027-03-10 09:47:35 UTC
```

## 上线后建议

Worker 跑稳一两天后，可以把 `.github/workflows/daily.yml` 里的高频 `schedule`
只留 `7 19 * * *`（每日全量兜底），其余交给 Worker —— 避免同一分钟两路重复触发。

**已完成（`cb4fc12`）**：高频 schedule 已全部删除，只留每日全量 + 看门狗。
