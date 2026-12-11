# 不死鸟 · 每日分享（自动更新归档站）

把 [iui.su](https://iui.su/) 的「每日分享」栏目抓取成一个**每天自动更新**的静态网站：
- **首页**：深色大图横幅，按**年份标签**切换、按月份排列（最新在前）；
- **点进某月**：文章式详情页，按「X月X日」列出当天资源与说明。

已内置 **2021–2026 全部月度数据**（66 个月），并配置了**跟随源站更新节奏的自动抓取**（源站 75% 的更新落在北京时间 09–17 点、峰值 15–16 点；由 Cloudflare Worker Cron 每 10 分钟触发一次，延迟通常在 10 分钟以内；GitHub 原生 schedule 只做每日全量兜底）。

---

## 目录结构

```
iui-每日分享/
├─ crawl.py                  # 爬虫 + 站点生成器（核心）
├─ requirements.txt          # 依赖：requests、beautifulsoup4
├─ data.json                 # 结构化数据留档
├─ docs/                     # ★ 生成的网站本体（部署发布这个目录）
│  ├─ index.html             #   首页（年份标签 + 月份横幅）
│  ├─ month/YYYY-MM.html …   #   每月详情页
│  └─ assets/                #   style.css + covers/ 封面图
├─ .github/workflows/daily.yml   # 每日自动抓取（GitHub Actions）
└─ README.md
```

---

## 无障碍 / 语义结构

页面按地标分区，键盘和读屏用户可用「跳到正文」直接越过工具条与目录：

| 元素 | 地标 | 内容 |
|---|---|---|
| `<a class="skip">` | — | body 里第一个可聚焦元素，指向 `#main` |
| `<header class="toolbar">` | banner | 搜索 / 阅读设置两个按钮 |
| `<aside class="tools">` | complementary（阅读工具） | 阅读设置面板、文章目录、目录把手、搜索弹层 |
| `<main class="article" id="main" tabindex="-1">` | main | 正文 |
| `<footer class="foot">` | contentinfo | 版权行 + 回到顶部按钮（`position:fixed` 钉右下） |

改模板时的两个坑，CI 已加门禁（`daily.yml` → `Verify output`）：

1. **每页必须恰好 1 个 `<main>`**，且带 `id="main" tabindex="-1"`——少了 `tabindex` 浏览器不会把焦点交给它，skip 链接等于白发。
2. **浮动层的容器不能被 `inert`**：手机抽屉打开时脚本会把 `body.children` 里除目录外的顶层区块整体 `inert`，`<aside class="tools">` 因包裹着目录被跳过；若把目录挪出这个容器，记得同步改 `app.js` 里的 `setBackgroundInert`。

---

## 主题 / theme-color 与封面

**主题**由 `data-theme`（`light` / `dark` / `paper` / `green`）决定，CSS 里没有 `prefers-color-scheme` 规则——系统深浅色不参与。因此 `theme-color` 不能下发 `media` 双套，否则站内选米黄/护眼绿后，移动端地址栏会停在浅色，顶部出现一条错色带。

现在的做法：`<meta name="theme-color">` 只有一条，静态默认 `#fafafa`（无 JS 时页面就是浅色）；body 开头的引导脚本注入 `window.THEME_COLORS` 四色表并按 `localStorage.theme` 改写它，`app.js` 的 `applyTheme()` 在切换时再同步一次。

改主题底色时**必须同改两处**，否则 CI 会拦：`style.css` 的 `body[data-theme=X]{background}` 与页面引导脚本里的色表（`THEME_BOOTSTRAP`）。

**封面**统一压到 `COVER_MAX_W=1000` / `COVER_Q=80`（卡片最大显示 470px，2 倍屏仍够）。`optimize_cover()` 还有一条：图高不足 `OG_MIN_H=315px` 时用边缘色上下补边——OG 大卡片要求高度 ≥315px，超宽全景图（如 `2025-02` 的 1000×312）差几像素就会被平台降级成小卡片。`--optimize-covers` 幂等可重跑。

---

## 本地预览 / 手动更新

```bash
pip install -r requirements.txt
python crawl.py
# 打开 docs/index.html 预览
```

只重建页面、不重新抓取（如验证模板改动）：`python crawl.py --offline`（直接读取现有 `data.json`，不改动留档数据）。

想换年份范围：改 `crawl.py` 顶部 `MIN_YEAR`（默认 2000=全部，设 `2026` 就只留 2026 起）。

---

## ☁️ 免费部署到 Cloudflare Pages（推荐）

> 全程免费，且能**每天自动更新**。原理：
> **GitHub Actions 每天抓取并提交 → Cloudflare Pages 监听到仓库更新 → 自动重新部署**。

### 第 1 步：把代码放到 GitHub
1. 注册 / 登录 **GitHub**（github.com）。
2. 新建一个 **Public** 仓库（例如 `iui-daily`）。
3. 把本目录**全部文件**上传到该仓库（网页拖拽上传即可，或 `git push`）。
   - 注意包含 `docs/`、`crawl.py`、`.github/` 等隐藏目录。

### 第 2 步：在 Cloudflare 建 Pages 项目
1. 注册 / 登录 **Cloudflare**（cloudflare.com）。
2. 左侧 **Workers & Pages → Create → Pages → Connect to Git**。
3. 授权 Cloudflare 访问你的 GitHub，选择刚建的仓库 → Begin setup。
4. 构建设置（关键）：
   - **Framework preset**：`None`
   - **Build command**：**留空**
   - **Build output directory**：`docs`
5. 点 **Save and Deploy**。约 1 分钟，会得到一个免费域名：
   `https://<项目名>.pages.dev`

### 第 3 步：开启每日自动更新
- 先到仓库 **Settings → Actions → General → Workflow permissions**，确认选中 **Read and write permissions**（CI 需要写权限才能提交抓取结果）。
- 打开 GitHub 仓库的 **Actions** 标签，若提示请点 **启用** "Daily Crawl"。
- **稳定触发靠外部定时器**：Cloudflare Worker Cron 每 10 分钟打一次 `repository_dispatch`，
  部署方法见 [`infra/worker/README.md`](infra/worker/README.md)（约 3 分钟）。
  GitHub 原生 `schedule` 是尽力而为，实测会延迟甚至整段时间丢槽，只做兜底：
  北京时间 12:03–18:53 每 10 分钟、08:03–11:43 每 20 分钟、19:03–21:33 每 30 分钟。
- 无论谁触发，都先用 `python crawl.py --if-changed` 只探最新一篇文章（1 次请求 / 约 2 秒），
  没更新就直接退出；检测到变化才做完整抓取并提交，Cloudflare Pages 随即自动重新部署。
- **每天 03:07** 跑一次全量 `python crawl.py`，兜住历史月份的后台编辑与封面变更。
- 想立刻更新：在 Actions 里点 **Run workflow** 手动跑一次，或打开 Worker 地址加 `?mode=full`。

> 之后你**每天打开 `https://<项目名>.pages.dev` 看更新就行**。

**免费额度提示**：Cloudflare Pages 免费版每月约 500 次构建（实际每天只提交 1–3 次，远够用）、单文件 ≤ 25MB（本项目封面单张均很小）、文件总数上限 2 万（本项目约 130 个）。

可选：在 Pages 项目里绑定自己的自定义域名。

---

## 备选平台

- **GitHub Pages**：同一仓库 Settings→Pages，Source 选 `/docs` 分支发布，同样是免费的。
- **Netlify / Vercel**：免费额度可用，连仓库即可；每日更新同样靠 GitHub Actions 提交触发部署。

---

## 每天怎么更新

`.github/workflows/daily.yml` 每天 `00:00 UTC（= 北京 08:00）`：
1. 拉取最新代码；
2. `python crawl.py` 重新抓取并生成 `docs/`；
3. 有变化就自动提交，Cloudflare Pages（或 GitHub Pages）随即重新部署。

你**只需每天打开网址看一眼**即可。

---

## 次年 / 多个年份怎么展示

- 首页顶部有**年份标签**（如 2026 / 2025 / 2024 …），点击切换；默认显示**最新年份**。
- 到了 **2027 年**，官网一发布「2027 年 1 月 每日分享」，每日抓取会**自动发现**，首页自动多出 **2027** 标签，**无需改代码**。
- 发现机制：从栏目最新月度文章 ID 起，按「ID 连续」向下逐个识别 `YYYY 年 M 月 每日分享` 标题。
- 当前已抓取 **2021–2026 共 66 个月**；只想留 2026 及以后，把 `MIN_YEAR` 改成 `2026` 重跑。

---

## 内容来源与免责声明

- 内容抓取自 **不死鸟官网 iui.su**「每日分享」栏目，版权归原作者所有。
- 本项目仅作**个人学习 / 自用归档**，请勿用于商业传播；如原作者有异议，请移除并停止使用。

---

## 常见问题

- **某月没有封面？** 抓取时该月封面下载失败会退回深色纯色块，不影响使用。
- **Cloudflare 首次部署后没更新？** 确认 GitHub Actions 已启用、且推送到的是仓库默认分支（Cloudflare 监听生产分支）。
- **抓取失败？** 脚本对每个请求做了重试；在 Actions 里重跑即可。
- **日志出现「疑似文章结构变化，终止重建」？** 说明源站改版了（例如日期标题从 `h1` 换成 `h2`）。脚本会**主动拒绝更新**，线上保留上一版，不会被空数据覆盖——此时需要人工看一眼源站 HTML，调整 `parse_post()` 的标签匹配再跑。三道闸门：月份数骤降、条目总数骤降、当月解析为空。
