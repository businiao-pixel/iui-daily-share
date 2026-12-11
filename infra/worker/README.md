# 外部定时器（Cloudflare Worker Cron）

## 当前状态：已部署

| 项 | 值 |
|---|---|
| Worker 名 | `iui-cron` |
| 地址 | `https://iui-cron.andyxiao520.workers.dev` |
| Cron | `*/10 0-14 * * *`（UTC → 北京 08:00–22:50 每 10 分钟，90 次/天） |
| 凭据 | **GitHub App 模式（当前）**：`GH_APP_ID=6164262` + `GH_APP_KEY`（Secret）<br>App `iui-cron-dispatcher` / installation `191586006` / 只授权 `iui-daily-share` |
| 首次验证 | 2026-12-11 15:30:55 北京，`repository_dispatch` 起跑，13 秒跑完 ✅ |
| 切 App 模式 | 2026-12-11 16:44 北京，预览返回 `dispatched 204 via app` ✅（此后无凭据到期问题） |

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

## 凭据：优先用 GitHub App（不会过期）

细粒度 PAT **没有任何管理 API**，只能人工在网页上 Regenerate，所以「自动续期」做不到。
GitHub App 换了个机制：私钥永久、票据临时，Worker 每次自己换，不存在到期这件事。

### 一次性配置（约 5 分钟）

**A. 建 App**（<https://github.com/settings/apps/new>）

| 字段 | 填什么 |
|---|---|
| GitHub App name | `iui-cron-dispatcher`（随便，全局唯一即可） |
| Homepage URL | 仓库地址即可 |
| Webhook | **取消勾选 Active**（我们不需要回调） |
| Repository permissions | 只勾 **Contents: Read and write**，其余保持 No access |
| Where can this app be installed? | 选 **Only on this account** |

创建后：

1. 页面下方 **Generate a private key** → 浏览器会下载一个 `.pem`（**只给一次**，丢了只能重新生成）
2. 打开 `.pem`，把**全文**（含 `-----BEGIN` / `-----END` 两行）复制出来
3. 左侧 **Install App** → 选自己的账号 → 只勾 **Only select repositories** → 选 `iui-daily-share` → **Install**
4. 记下 **App ID**（App 设置页最上方那串数字）

**B. 写进 Cloudflare**（Worker → **Settings** → **Variables and Secrets** → Add）

| Key | Value | 类型 |
|---|---|---|
| `GH_APP_ID` | 那串数字（本仓库：`6164262`） | **Variable**（明文即可，App ID 是公开信息） |
| `GH_APP_KEY` | `.pem` 全文（多行直接粘；也可以把换行写成字面 `\n`） | **Secret** |

**C. 换成新代码**：Worker → **Edit code** → 粘贴本目录 `worker.js` → **Deploy**

### 验证

浏览器打开 `https://iui-cron.<子域>.workers.dev`：

- `dispatched 204 via app` → App 模式生效
- `dispatched 204 via pat` → 还在用 PAT（说明 `GH_APP_ID` / `GH_APP_KEY` 没存上）
- `[凭据 app] App 凭据被拒 401` → App ID 与私钥不匹配（私钥重新生成过？）
- `[凭据 app] App 未安装 404` → 第 3 步的 Install 没做

确认 `via app` 之后，就可以把 `GH_TOKEN` 这个 Secret 删掉（**已删除**，2026-12-11）。

> 为什么建议删：代码里 App 优先，两个都在时 PAT 不会被用到；但留着会掩盖问题——
> 万一 App 私钥失效，代码会静默回退到 PAT 继续跑，你不会知道 App 已经坏了。
> 删掉后 App 一坏就立刻报错、看门狗报警，问题暴露在第一现场。

### 手动入口的防护（可选，建议加）

`fetch()` 入口是给自测用的：任何人只要知道 Worker 地址，就能 GET 一次、触发一次 Actions run。
地址是随机子域、不好猜，但会随截图/日志外泄。Worker 支持一个可选的 `TRIGGER_KEY` Secret：

1. Cloudflare → `iui-cron` → Settings → Variables and Secrets → 新增 Secret `TRIGGER_KEY`，值随便一串随机字符
2. 之后自测要带 key：`https://iui-cron.<子域>.workers.dev/?key=<同一个值>[&mode=full]`
3. 不带 key 返回 `403 forbidden`；Cron 触发不受影响（cron 不走 `fetch`）

**当前状态：已配置并生效（2026-12-11）**。线上实测不带 key / 带错 key 均返回 `403 forbidden`，
带正确 key 返回 `200 dispatched 204 via app` 并真的触发一次 Actions run；Cron 每 10 分钟照常触发。
key 值只存在 Cloudflare Secret 里，**不要写进本仓库**（仓库是公开的）。

注意：`workers.dev` 在大陆网络下常被墙（代理 502、直连超时），本机无法直接自测，
需用境外探测服务或在能访问 Cloudflare 的网络下验证。

### PAT 模式（回退，当前已停用）

两个 App Secret 缺任意一个时，自动回退到 `GH_TOKEN`。这条路径留着是为了
切换过程不断流，日常不需要用。

## 部署（网页版，约 3 分钟，无需装任何东西）

1. 打开 <https://dash.cloudflare.com> → **Workers & Pages** → **Create** → **Worker**
2. 名字填 `iui-cron` → **Deploy**（先部署默认的 Hello World）
3. 点 **Edit code**，把本目录 `worker.js` 的内容整段粘贴覆盖 → **Deploy**
4. 回到 Worker 页面 → **Settings** → **Variables and Secrets** → **Add**
   - 推荐按上一节配 `GH_APP_ID` + `GH_APP_KEY`
   - 想先用 PAT 也可以：类型选 **Secret**，名字 `GH_TOKEN`，值填细粒度 PAT
     （Repository access 选 `businiao-pixel/iui-daily-share`，Permissions 里
     **Contents = Read and write** 即可）
5. **Settings** → **Trigger Events** → **Cron Triggers** → **Add**
   - 填 `*/10 0-14 * * *`（北京时间 08:00–22:50 每 10 分钟）
6. 自测：浏览器打开 `https://iui-cron.<你的子域>.workers.dev/?mode=full`
   - 返回 `dispatched 204 (full) via app` 即成功
   - 去仓库 Actions 页面应能看到一条 `repository_dispatch` 运行

## 用 wrangler 部署（可选）

```bash
cd infra/worker
npx wrangler deploy
npx wrangler secret put GH_APP_KEY      # 粘贴 .pem 全文，Ctrl-D 结束
# GH_APP_ID 是明文变量，写进 wrangler.toml 的 [vars] 即可，不必用 secret
# 回退模式才需要：
# npx wrangler secret put GH_TOKEN
```

## 验证与排错

- Worker 日志：Cloudflare 控制台 → Worker → **Logs**，每次触发会打印 `dispatched 204 via app`
- GitHub 侧：`Actions` → 运行事件显示 `repository_dispatch`
- 返回 `[凭据 app] App 凭据被拒 401` → App ID 与私钥不匹配（多半是私钥被重新生成过，旧的立即失效）
- 返回 `[凭据 app] App 未安装 404` → App 被卸载，或装到了别的仓库
- 返回 `[凭据 pat] ... 401` → 还在 PAT 模式且 token 过期/权限不足
- 返回 `403` → 触发太频繁被限流（正常不会，GitHub 允许每分钟多次 dispatch）

### 私钥格式坑（已处理，留个记录）

GitHub 下载的 `.pem` 开头是 `-----BEGIN RSA PRIVATE KEY-----`（**PKCS#1**），
而 WebCrypto 的 `importKey` 只认 `-----BEGIN PRIVATE KEY-----`（**PKCS#8**）。
直接拿去用会报「数据格式不支持」且毫无提示。

`worker.js` 里现在会自动识别并在需要时把 PKCS#1 转成 PKCS#8 ——
转换结果是手写的 ASN.1 包装，已用真实私钥验证与 `openssl pkcs8 -topk8 -nocrypt`
输出**逐字节一致**（1217 字节 DER）。

## 管道看门狗（长期运维项）

> 已切到 GitHub App，**凭据不再有到期问题**，这一节只剩看门狗部分需要长期关注。
> 下面关于 PAT 的内容只在回退模式下才适用。

看门狗要一直留着——它能发现的故障不止凭据这一种
（Cloudflare Cron 被停、Worker 挂掉、GitHub 限流、仓库改名、App 被卸载，都会触发它）。

`.github/workflows/daily.yml` 里的 `Pipeline watchdog` 挂在每日 03:07 的全量 run 上，
查「今天（UTC）触发了几次 `repository_dispatch`」，低于**应有次数的 70%** 就 `exit 1`，
复用 `Notify on failure` 给 wzmall@qq.com 发邮件。
所以断流最迟次日凌晨 3 点多就会被发现，而不是等到某天发现内容不更新。

「应有次数」不是写死的 90，而是拿**当天第一次触发的时刻**推算到窗口结束（UTC 14:50）的槽位数：

| 情况 | 第一次触发 | 应有 | 失败线 | 判定 |
|---|---|---|---|---|
| 正常一天 | 00:00 | 90 | 63 | 触发 90 次 → 通过 |
| Worker 部署/换证当天，中午才开跑 | 13:00 | 12 | 9 | 触发 12 次 → 通过（不冤枉） |
| 早上正常、6 点后断流 | 00:00 | 90 | 63 | 触发 36 次 → 告警 |
| 全天一次都没有 | — | — | — | 直接告警 |

早期版本写死「低于 70 次报警」，结果部署当天只有 51 次，当晚就误发了一封
「定时器停摆」——固定阈值没法同时兼顾「当天才上线」和「中途断流」，才改成按首触发时刻推算。
另外低于应有次数 90% 但未到失败线时只打 `::warning` 注释，不进邮件，避免打扰。

前提：**每日全量 run 本身走 schedule，不依赖 Worker 凭据**，所以它一定跑得起来。

### 内容新鲜度（补「管道健康但没东西可抓」的盲区）

看门狗数的是「触发次数」，所以源站悄悄停更时它**永远不会报警** ——
90 次触发全部成功，只是每次都抓不到新内容而已。

`Content freshness check` 补这个洞：读 `data.json` 第一条（最新月份）的 `date_disp`，
算出「最新内容距今多少天」，超过 **7 天** 就 `exit 1` 触发同一封失败邮件。

几个设计取舍：

| 点 | 说明 |
|---|---|
| 用 `date_disp` 不用 `updated` | `updated` 是源站页面的修改时间，页面微调也会变；`date_disp` 是「当月最新一条内容的日期」，才是真正的停更指标 |
| 阈值 7 天 | 源站日更，7 天足够容忍节假日；想更灵敏就改 `MAX_GAP` |
| 放在 `Commit changes` **之后** | 先把当天抓到的历史修正提交掉，再判定新鲜度，避免误拦合法更新 |
| 只在非 dispatch 时跑 | 每日全量 run 一次就够，不必每 10 分钟查 |
| **只发一次** | 状态存 `.state/freshness.json`，记录「已就哪个内容日期告警过」；同一日期重复出现就静默通过，源站恢复后自动清空，再停更才重新提醒 |

### 「只发一次」的实现

GitHub Actions 每次 run 都是干净 checkout，状态没法留在 runner 上，所以写进仓库：

```
.state/freshness.json
{ "alerted_for": "2026-12-01", "alerted_at": "2026-12-11 17:02" }   # 已告警
{ "alerted_for": null, "recovered_at": "2026-12-14 03:07" }          # 已恢复
```

`Content freshness check` 判完会写这个文件，紧随其后的 `Persist freshness state`
用 `if: always()` 提交回仓库 —— 关键就在 `always()`：检查步骤 `exit 1` 之后
普通步骤会被跳过，状态就丢了，第二天又会重复发信。

实测的状态机（`qa14/freshness.py`）：

| 场景 | 退出码 | 行为 |
|---|---|---|
| 首次停更（10 天） | 1 | 发信 + 记状态 |
| 次日仍停更，内容日期未变 | 0 | 静默通过，不发信 |
| 源站恢复（gap 回到 1 天） | 0 | 清空状态，日志提示「已恢复」 |
| 恢复后再次停更（日期不同） | 1 | 重新发信 |

顺带覆盖了另一个盲点：GitHub 对公开仓库有「连续 60 天无提交自动禁用 schedule」的规则，
一旦触发，每日全量和看门狗都会静默失效。停更告警在第 8 天就会响，等不到 60 天。

### 失败邮件一天只发一封

`Notify on failure` 挂在每次失败上，而外部触发是**每 10 分钟一次**。
源站改版、被拦截这类持续性故障会让 90 次探测全部失败 —— 不去重就是一天 90 封同样的邮件。

做法：发信前查一次「今天（UTC）有没有别的失败 run」，有就静默跳过。
不落状态文件，所以不受 checkout 干净、推送失败影响：

| 情况 | 行为 |
|---|---|
| 当天第一次失败 | 发信 |
| 当天已有别的失败 | 跳过，日志写明「同一故障一天只提醒一次」 |
| 查询接口本身失败 | 照常发信（宁可多一封，不能丢告警） |

代价是同一天第二个「不同原因」的失败不会单独通知，需要时直接看 Actions 列表。

### 看门狗的第二只眼睛：失败率

次数够了不等于抓取成功。源站改版或开始拦 UA 时，90 次探测会全部「成功触发、抓取失败」，
「定时器停摆」永远不响。所以看门狗同时看当天失败占比：
超过 `max(6, 15%)` 就报「外部触发大面积失败」，提示去看最近一条失败 run 的 `Crawl & build` 日志。

### 跨月那天不做无谓的全量抓取

`--if-changed` 的闸门只探「最新一篇月度文章」，所以跨月必须转全量（新月份是新 ID）。
但源站通常要等当月第一条内容才建新文章，跨月当天上午往往还没有 —— 若直接转全量，
每 10 分钟就会跑一次 90 页抓取（≈8000 请求/天），既慢又容易被源站拦。

现在跨月分支会先花 **1 次请求**读栏目页，比对最新月度文章 ID 是否变大：
没变大就本轮跳过，变大了才转全量；栏目页本身抓不到也跳过（等每日 03:07 的全量兜底）。

### 回退模式下换 PAT（顺序不能反）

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
