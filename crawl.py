# -*- coding: utf-8 -*-
"""
不死鸟(iui.su)「每日分享」爬虫 + 静态站生成器（跨年份自适应）
- 自动发现所有「YYYY 年 M 月 每日分享」月度页面（不再写死年份）
- 首页按年份分组，顶部年份标签切换；每月详情页为文章样式
- 每日定时运行即可自动补齐当年新日期、跨年自动新增年份
"""
import os, re, json, time, hashlib, sys
from datetime import datetime
from html import unescape as _html_unescape
import requests
from bs4 import BeautifulSoup

# 浏览器 UA 打头（源站前置 WAF 对非浏览器 UA 直接 403），后缀标明真实来源与仓库地址，
# 便于站方在日志里识别是归档脚本而不是恶意爬虫，出问题也能找到人。
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/122.0 Safari/537.36 "
              "iui-daily-archive/1.1 (+https://github.com/businiao-pixel/iui-daily-share)")
HEADERS = {"User-Agent": USER_AGENT, "Referer": "https://iui.su/"}
CATEGORY_URL = "https://iui.su/fx/"   # 「每日分享」栏目
MIN_YEAR = 2000   # 只保留 >= 此年份的月份；想只留 2026 及以后，改成 2026 再运行即可
SITE_URL = "https://iui-daily-share.pages.dev"   # 线上站点根地址（sitemap / robots 用，无尾斜杠）

# Cloudflare Pages 对 pages.dev 域名会自动注入这段 content-signals 声明。
# 一旦仓库里出现自定义 robots.txt，Pages 就改用它、不再自动注入 —— 所以这里
# 逐字保留原文，只在末尾追加 Sitemap 指令，确保「不改变既有抓取策略」。
ROBOTS_CONTENT_SIGNALS = """# As a condition of accessing this website, you agree to abide by the following
# content signals:

# (a)  If a content-signal = yes, you may collect content for the corresponding
#      use.
# (b)  If a content-signal = no, you may not collect content for the
#      corresponding use.
# (c)  If the website operator does not include a content signal for a
#      corresponding use, the website operator neither grants nor restricts
#      permission via content signal with respect to the corresponding use.

# The content signals and their meanings are:

# search:   building a search index and providing search results (e.g., returning
#           hyperlinks and short excerpts from your website's contents). Search does not
#           include providing AI-generated search summaries.
# ai-input: inputting content into one or more AI models (e.g., retrieval
#           augmented generation, grounding, or other real-time taking of content for
#           generative AI search answers).
# ai-train: training or fine-tuning AI models.

# ANY RESTRICTIONS EXPRESSED VIA CONTENT SIGNALS ARE EXPRESS RESERVATIONS OF
# RIGHTS UNDER ARTICLE 4 OF THE EUROPEAN UNION DIRECTIVE 2019/790 ON COPYRIGHT
# AND RELATED RIGHTS IN THE DIGITAL SINGLE MARKET."""

ROOT = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(ROOT, "docs")
# ===== 同站文章镜像：把指向 iui.su 自身文章的链接做成站内 1:1 快照子页 =====
SOURCE_DIR = os.path.join(DOCS, "source")          # 镜像子页输出目录
SOURCE_ASSETS = os.path.join(SOURCE_DIR, "_assets") # 镜像页共享的 CSS/JS/字体（全站共用一套）
SOURCE_META = os.path.join(SOURCE_DIR, "_meta.json") # 各镜像页原文指纹（联动更新用，判断是否重建）
SOURCE_SHELL = os.path.join(ROOT, "source_shell.html")  # 固定模板（头尾/导航/抽屉壳），只替换文章内容
SOURCE_ORIGIN = "https://iui.su"
COVERS = os.path.join(DOCS, "assets", "covers")
# 封面显示尺寸：卡片最大约 470×210（桌面双列）/ 343×210（手机），2x 屏需 940px，
# 1000px 宽留少量余量即可；再宽只增体积不增清晰度（背景 cover 裁切，视觉无差）
COVER_MAX_W = 1000
COVER_Q = 80
os.makedirs(COVERS, exist_ok=True)
os.makedirs(os.path.join(DOCS, "month"), exist_ok=True)
os.makedirs(SOURCE_DIR, exist_ok=True)
os.makedirs(SOURCE_ASSETS, exist_ok=True)

# 移动端浏览器 UI（地址栏/状态栏）配色：分深浅两套 media，跟随系统主题。
# 与 body 背景一致：浅色 #fafafa、深色 --surface #2a2a2c，避免顶部出现一条异色带。
OG_MIN_H = 315  # 社交平台大卡片要求图高 ≥315px，低于此值分享图会被裁切或降级

# theme-color 必须等于「页面实际渲染出来的底色」。本站主题由 JS 写入 data-theme
# 决定（无 prefers-color-scheme 规则），所以不能按系统深浅色给两套 media —— 用户
# 在站内选米黄/护眼绿时，地址栏会仍停在浅色值上。这里给一个静态默认值（无 JS 时
# 页面就是浅色），再由 body 开头的引导脚本与 applyTheme() 按 data-theme 改写。
# 四个色值必须与 CSS 里 body[data-theme=X]{background} 保持一致，CI 有门禁比对。
THEME_COLOR_DEFAULT = "#fafafa"
THEME_COLOR_META = f'<meta name="theme-color" content="{THEME_COLOR_DEFAULT}">\n'

# 主题色表：一份定义在页面引导脚本里（window.THEME_COLORS），app.js 直接复用，
# 避免 Python 端与前端各存一份、改一处漏一处。
THEME_BOOTSTRAP = (
    '<script>try{var TM={light:"#fafafa",dark:"#1c1c1e",paper:"#faf6ea",green:"#e7efe7"};'
    'window.THEME_COLORS=TM;'
    'var m=document.getElementsByName("theme-color")[0];'
    'var t=localStorage.getItem("theme");'
    'if(/^(light|dark|paper|green)$/.test(t||"")){'
    'document.body.setAttribute("data-theme",t);'
    'if(m&&TM[t])m.setAttribute("content",TM[t]);'
    '}}catch(e){}</script>\n'
)


def fetch(url, tries=3):
    last = None
    for _ in range(tries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            if r.status_code == 200:
                return r.text
            last = f"HTTP {r.status_code}"
        except Exception as e:
            last = str(e)
        time.sleep(1.5)
    raise RuntimeError(f"fetch failed {url}: {last}")


def _is_monthly_title(soup):
    t = soup.select_one("h1.post-title")
    if not t:
        return False
    return bool(re.match(r"\s*\d{4}\s*年\s*\d{1,2}\s*月\s*每日分享", t.get_text(strip=True)))


def fallback_ids():
    """自动发现失败时，从栏目页提取全部文章 ID 逐个尝试，避免写死年份区间。"""
    try:
        soup = BeautifulSoup(fetch(CATEGORY_URL), "html.parser")
        ids = set()
        for a in soup.select("a[href]"):
            pm = re.search(r"iui\.su/(\d+)/?$", a.get("href", ""))
            if pm:
                ids.add(int(pm.group(1)))
        if ids:
            return sorted(ids, reverse=True)
    except Exception as e:
        print("  回退 ID 发现失败：", e)
    return list(range(205, 217))


def discover_month_ids():
    """从栏目页取所有「YYYY 年 M 月 每日分享」的月度文章 ID，降序返回（1 次请求）。

    抽成独立函数是为了给 probe_unchanged 的跨月判断复用：跨月当天如果源站还没开新一篇，
    只需要这 1 次请求就能判定「没事可做」，不必每隔 10 分钟跑一次 90 页的全量抓取。
    请求失败返回 None（与「确实一篇文章都没找到」区分开）。
    """
    try:
        soup = BeautifulSoup(fetch(CATEGORY_URL), "html.parser")
    except Exception as e:
        print("  栏目页抓取失败：", e)
        return None
    ids = []
    for a in soup.select("a[href]"):
        m = re.match(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*每日分享", a.get_text(" ", strip=True))
        pm = re.search(r"iui\.su/(\d+)/?$", a.get("href", ""))
        if m and pm:
            ids.append(int(pm.group(1)))
    return sorted(set(ids), reverse=True)


def crawl_all(max_back=90):
    """栏目页取最新月度文章 ID，再向下连续遍历（月度文章 ID 连续），逐个解析并下载封面。"""
    seeds = discover_month_ids()
    if not seeds:
        return []
    max_id = seeds[0]
    print(f"最新月度文章 ID = {max_id}，向下连续遍历 ...")

    months = []
    miss = 0          # 连续非月度文章数
    fetch_miss = 0    # 连续请求失败数（与 miss 分开，避免被普通文章打断后提前停止）
    pid = max_id
    while pid >= max_id - max_back and pid > 0:
        try:
            html = fetch(f"https://iui.su/{pid}/")
        except Exception:
            fetch_miss += 1
            pid -= 1
            if fetch_miss >= 5:
                break
            continue
        fetch_miss = 0
        soup = BeautifulSoup(html, "html.parser")
        if not _is_monthly_title(soup):
            miss += 1
            if miss >= 12:
                break        # 连续 12 个都不是月度文章，认为已到最早
            pid -= 1
            time.sleep(0.25)
            continue
        miss = 0
        m = parse_post(html, pid)
        if m and m["year"] < MIN_YEAR:
            break          # 已早于下限年份，停止向上追溯
        if m and m["month"]:
            m["cover_local"] = ""
            if m["cover"]:
                ext = ".jpg"
                low = m["cover"].lower()
                if ".png" in low: ext = ".png"
                elif ".webp" in low: ext = ".webp"
                base = f"{m['year']}-{m['month']:02d}"
                have = next((e for e in (".jpg", ".webp", ".png")
                             if os.path.exists(os.path.join(COVERS, base + e))), None)
                if have:
                    m["cover_local"] = f"assets/covers/{base}{have}"   # 本地已有（可能已转格式），直接复用
                else:
                    fn = base + ext
                    dest = os.path.join(COVERS, fn)
                    if download_cover(m["cover"], dest):
                        m["cover_local"] = f"assets/covers/{fn}"
            print(f"[{pid}] {m['year']}-{m['month']:02d}  日期块{m['day_count']}  条目{m['item_count']}  {m['title']}")
            months.append(m)
        pid -= 1
        time.sleep(0.4)
    return months


def parse_post(html, pid):
    soup = BeautifulSoup(html, "html.parser")
    art = soup.select_one(".post-content")
    if art is None:
        return None
    title_el = soup.select_one("h1.post-title")
    title = title_el.get_text(strip=True) if title_el else ""
    m = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月", title)
    year = int(m.group(1)) if m else 0
    month = int(m.group(2)) if m else 0

    cover = ""
    meta = soup.select_one('meta[itemprop="image"]') or soup.select_one('meta[property="og:image"]')
    if meta and meta.get("content"):
        cover = meta["content"].strip()

    updated = ""
    dm = soup.select_one('meta[itemprop="dateModified"]')
    if dm and dm.get("content"):
        updated = dm["content"].strip()

    days = []
    cur = None
    pending = None
    for child in art.children:
        if not getattr(child, "name", None):
            continue
        tag = child.name
        if tag == "h1":
            txt = child.get_text(strip=True)
            if re.match(r"\d{1,2}\s*月\s*\d{1,2}\s*日", txt):
                cur = {"date": txt, "items": []}
                days.append(cur)
                pending = None
        elif tag == "p":
            a = child.find("a")
            d = child.find("del")
            if a is not None:
                it = {"name": a.get_text(strip=True), "link": (a.get("href") or "").strip(), "desc": ""}
                if cur is not None:
                    cur["items"].append(it)
                pending = it
            elif d is not None:
                pending = None
            else:
                txt = child.get_text(strip=True)
                if txt and pending is not None and not pending["desc"]:
                    pending["desc"] = txt
                pending = None

    date_disp = ""
    if days:
        md = re.match(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", days[0]["date"])
        if md:
            date_disp = f"{year} 年 {int(md.group(1)):02d} 月 {int(md.group(2)):02d} 日"
    if not date_disp:
        mm2 = re.match(r"(\d{4})-(\d{2})-(\d{2})", updated)
        if mm2:
            date_disp = f"{mm2.group(1)} 年 {mm2.group(2)} 月 {mm2.group(3)} 日"

    return {
        "id": pid, "year": year, "month": month, "title": title,
        "cover": cover, "updated": updated, "date_disp": date_disp,
        "day_count": len(days), "item_count": sum(len(x["items"]) for x in days),
        "days": days,
    }


def pad_to_min_height(im, min_h):
    """图高不足 min_h 时上下补边（取左上角像素为补边色），不裁内容也不拉伸。

    OG 大卡片要求图高 ≥315px。少数源站配图是超宽全景（如 1000×312），差几个像素
    就会被平台判定不合格、降级成小卡片。补边对横幅图几乎不可见，且保内容零损失。
    """
    from PIL import Image as _Image
    w, h = im.size
    if h >= min_h:
        return im
    mode = im.mode if im.mode in ("RGB", "RGBA") else "RGB"
    base = im.convert(mode)
    canvas = _Image.new(mode, (w, min_h), base.getpixel((0, 0)))
    canvas.paste(base, (0, (min_h - h) // 2))
    return canvas


def fetch_month(pid):
    """抓取并解析单篇月度文章（含封面下载/复用）。"""
    html = fetch(f"https://iui.su/{pid}/")
    soup = BeautifulSoup(html, "html.parser")
    if not _is_monthly_title(soup):
        return None
    m = parse_post(html, pid)
    if not (m and m["month"]):
        return None
    m["cover_local"] = ""
    if m["cover"]:
        ext = ".jpg"
        low = m["cover"].lower()
        if ".png" in low: ext = ".png"
        elif ".webp" in low: ext = ".webp"
        base = f"{m['year']}-{m['month']:02d}"
        have = next((e for e in (".jpg", ".webp", ".png")
                     if os.path.exists(os.path.join(COVERS, base + e))), None)
        if have:
            m["cover_local"] = f"assets/covers/{base}{have}"
        else:
            fn = base + ext
            dest = os.path.join(COVERS, fn)
            if download_cover(m["cover"], dest):
                m["cover_local"] = f"assets/covers/{fn}"
    return m


def crawl_recent(limit=2):
    """增量读取：只抓栏目页上最新的 N 篇月度文章（默认 2，跨月时覆盖上月收尾）。"""
    seeds = discover_month_ids()
    if not seeds:
        return []
    months = []
    for pid in seeds[:limit]:
        try:
            m = fetch_month(pid)
        except Exception as e:
            print(f"  最新月度文章 {pid} 抓取失败（保留旧档）：{e}")
            continue
        if m:
            print(f"[{pid}] {m['year']}-{m['month']:02d}  日期块{m['day_count']}  条目{m['item_count']}  {m['title']}")
            months.append(m)
        time.sleep(0.2)
    return months


def item_key(it):
    """条目合并键：规范化链接；无链接时退回名称。

    只把协议/域名/端口转小写，路径与查询串保持原大小写——URL 路径和查询参数
    （如 YouTube 的 ?v=AbC）区分大小写，整串 lower() 会把两条不同资源并成一条。
    """
    link = (it.get("link") or "").strip()
    if link:
        link = link.rstrip("/")
        m = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*://)?([^/?#]*)(.*)$", link)
        scheme = (m.group(1) or "").lower()
        host = m.group(2).lower()
        if host.startswith("www."):
            host = host[4:]
        return "L:" + host + m.group(3)
    return "N:" + (it.get("name") or "").strip().lower()


def _item_copy(it):
    return {"name": it.get("name") or "", "link": it.get("link") or "",
            "desc": it.get("desc") or ""}


def _link_host(link):
    """取链接域名（去 www.），用于「同名但不同站」判别，避免把两家站点的同名条目误合并。"""
    m = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://([^/?#]+)", str(link or "").strip())
    if not m:
        return ""
    h = m.group(1).lower().rsplit("@", 1)[-1]
    if h.startswith("www."):
        h = h[4:]
    return h


_VOLATILE_MONTH_KEYS = ("updated", "source_day_count", "source_item_count", "source_hash")


def _months_content_equal(a, b):
    """只比展示内容（忽略 updated / source 计数 / source_hash 等易变元信息）。"""
    def norm(ms):
        out = []
        for m in ms or []:
            c = json.loads(json.dumps(m, ensure_ascii=False))
            for k in _VOLATILE_MONTH_KEYS:
                c.pop(k, None)
            out.append(c)
        return out
    return norm(a) == norm(b)


def _source_hashes_synced(new_months, old_months):
    """合并后的 source_hash 是否已在旧档落过盘（避免每次内容相同都重写一遍）。"""
    old_map = {(m.get("year"), m.get("month")): m for m in (old_months or [])}
    for m in new_months:
        h = m.get("source_hash")
        if not h:
            continue
        om = old_map.get((m.get("year"), m.get("month")))
        if not om or om.get("source_hash") != h:
            return False
    return True


def month_content_hash(m):
    """月度文章「源站内容」指纹：标题 / 封面 / 各日期块及条目（含是否已下架标记）。

    不含 updated（作者只改修改时间也会变）、source_* 计数等易变元信息，
    用于 1) 探测是否真有内容变化，2) 仅元信息变化时跳过无谓写盘/提交。
    """
    payload = {
        "title": m.get("title") or "",
        "cover": m.get("cover") or "",
        "days": [
            {"date": d.get("date") or "",
             "items": [[it.get("name") or "", it.get("link") or "",
                        it.get("desc") or "", 1 if it.get("removed") else 0]
                       for it in d.get("items", [])]}
            for d in m.get("days", [])
        ],
    }
    s = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def _day_cal(month_meta, date_text):
    """把日期块标题（如 '12月20日'）解析成 (年, 月, 日)，用于改名后仍能对齐同一天。"""
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", str(date_text or ""))
    if not m:
        return None
    mo, da = int(m.group(1)), int(m.group(2))
    if not (1 <= mo <= 12 and 1 <= da <= 31):
        return None
    y = int(month_meta.get("year") or 0)
    mm = int(month_meta.get("month") or 0)
    if y and mm and mo > mm:
        y -= 1          # 跨年：如 1 月文章里出现 12 月的日期
    return (y, mo, da)


def _day_text_key(date_text):
    return re.sub(r"\s+", "", str(date_text or ""))


def _merge_day_items(old_items, fresh_items, stats, fresh_keys_global=None):
    """同一天条目合并（快照 ∪ 最新）：

    - 同链接（或源站改了链接但名称未变）的条目：用源站最新 name/link/desc 覆盖
    - 源站删掉的旧条目：保留在当天末尾，不丢
    - 新增条目：按源站顺序追加
    - fresh_keys_global：本月所有新日期块里出现过的条目键；旧条目若出现在别的日期块，
      说明是源站把条目挪了日期（不是删除），不再在原地留一份「历史快照」造成重复
    """
    old_by_key, old_by_name = {}, {}
    for it in old_items:
        old_by_key.setdefault(item_key(it), it)
        nm = (it.get("name") or "").strip().lower()
        if nm:
            # 名称兜底必须同域名：防止"同名不同站"的两个条目被误当成同一条
            old_by_name.setdefault((nm, _link_host(it.get("link"))), it)

    used_old, seen_keys, merged = set(), set(), []
    for it in fresh_items:
        k = item_key(it)
        if k in seen_keys:
            continue
        nm = (it.get("name") or "").strip().lower()
        hit = None
        if k in old_by_key and id(old_by_key[k]) not in used_old:
            hit = old_by_key[k]
        elif nm and (nm, _link_host(it.get("link"))) in old_by_name:
            cand = old_by_name[(nm, _link_host(it.get("link")))]
            if id(cand) not in used_old:
                hit = cand    # 条目链接被改（同域名）：视为同一条目，跟随最新
        if hit is not None:
            used_old.add(id(hit))
            # 源站恢复曾被删除的条目（removed→正常）也算一次内容更新
            if _item_copy(hit) != _item_copy(it) or hit.get("removed"):
                stats["updated_items"] += 1
        else:
            stats["new_items"] += 1
        merged.append(_item_copy(it))
        seen_keys.add(k)
    for it in old_items:
        if id(it) in used_old:
            continue
        k = item_key(it)
        if k in seen_keys:
            continue
        if fresh_keys_global and k in fresh_keys_global:
            # 条目被源站挪到别的日期块了：那边已经按最新收录，这里不再算删除
            continue
        # 源站已删：保留快照并打上 removed 标记（前端置灰 + "历史快照"）
        c = _item_copy(it)
        c["removed"] = True
        merged.append(c)
        seen_keys.add(k)
        stats["kept_items"] += 1
    return merged


def merge_months(old_months, fresh_months):
    """存量快照合并（已发布快照 ∪ 源站最新），源站删改都不会丢每日内容：

    - 月份：源站仍有 → 标题/封面/更新时间/日期提示跟随最新覆盖；源站删除 → 整月保留
    - 日期块：按真实日期对齐（标题被改得认不出时按条目重合度对齐），标题跟随最新，
      不再产生「新旧两个日期块」；源站删掉的日期块继续保留
    - 条目：同链接/同名条目用源站最新内容覆盖（改名、改描述、改链接都跟随）；
      源站删掉的条目保留在当天末尾；新增条目追加
    - 抓取失败 / 解析为空的月份整月跳过，绝不用空结果覆盖
    返回 (合并后的月份列表, 统计)。
    """
    stats = {"new_months": 0, "new_days": 0, "kept_days": 0, "new_items": 0,
             "updated_items": 0, "kept_items": 0, "renamed_days": 0}
    old_by_key = {}
    for m in old_months or []:
        y, mo = m.get("year"), m.get("month")
        if y and mo and (y, mo) not in old_by_key:
            old_by_key[(y, mo)] = m

    out = []
    used = set()
    for fm in fresh_months or []:
        y, mo = fm.get("year"), fm.get("month")
        if not (y and mo):
            continue
        if not fm.get("days") or fm.get("item_count", 0) <= 0:
            continue   # 解析为空/异常的月份不写入，避免脏数据
        key = (y, mo)
        if key in used:
            continue
        used.add(key)

        if key not in old_by_key:
            nm = json.loads(json.dumps(fm, ensure_ascii=False))
            nm["source_day_count"] = fm.get("day_count", 0)
            nm["source_item_count"] = fm.get("item_count", 0)
            nm["source_hash"] = month_content_hash(fm)
            out.append(nm)
            stats["new_months"] += 1
            stats["new_days"] += fm.get("day_count", 0)
            stats["new_items"] += fm.get("item_count", 0)
            continue

        om = old_by_key[key]
        merged = json.loads(json.dumps(om, ensure_ascii=False))

        # 月份元信息跟随最新（标题 / 封面 / 日期提示 / 更新时间）；源站没有的字段保留旧值
        for f in ("title", "cover", "updated", "date_disp", "id"):
            if fm.get(f):
                merged[f] = fm[f]
        if fm.get("cover_local"):
            merged["cover_local"] = fm["cover_local"]
        merged["source_day_count"] = fm.get("day_count", 0)
        merged["source_item_count"] = fm.get("item_count", 0)
        merged["source_hash"] = month_content_hash(fm)

        old_days = list(om.get("days", []))
        fresh_days = list(fm.get("days", []))
        old_used = [False] * len(old_days)
        matched = {}   # fresh 下标 -> old 下标
        # 本月源站最新内容里出现过的全部条目键（跨日期块）：用来识别「条目被挪了日期」，
        # 避免旧日期块把它当「源站已删」再留一份历史快照，导致同一条目显示两次。
        fresh_keys_global = {item_key(x) for fd in fresh_days for x in fd.get("items", [])}

        # 第一轮：按真实日期对齐（无视空格等格式差异）
        old_by_cal = {}
        for i, od in enumerate(old_days):
            cal = _day_cal(om, od.get("date"))
            k = ("C", cal) if cal else ("S", _day_text_key(od.get("date")))
            old_by_cal.setdefault(k, i)
        for j, fd in enumerate(fresh_days):
            cal = _day_cal(fm, fd.get("date"))
            k = ("C", cal) if cal else ("S", _day_text_key(fd.get("date")))
            i = old_by_cal.get(k)
            if i is not None and not old_used[i]:
                matched[j] = i
                old_used[i] = True

        # 第二轮：日期块标题被改得认不出（改成别的写法）时，按条目重合度对齐同一天
        for j, fd in enumerate(fresh_days):
            if j in matched:
                continue
            fkeys = {item_key(x) for x in fd.get("items", [])}
            if not fkeys:
                continue
            best, best_n = None, 0
            for i, od in enumerate(old_days):
                if old_used[i]:
                    continue
                n = len(fkeys & {item_key(x) for x in od.get("items", [])})
                if n > best_n:
                    best, best_n = i, n
            if best is not None:
                matched[j] = best
                old_used[best] = True
                stats["renamed_days"] += 1

        res_days = []
        for j, fd in enumerate(fresh_days):
            if j in matched:
                od = old_days[matched[j]]
                # 日期块标题跟随最新（改名就是覆盖，不会再出现新旧两个块）
                res_days.append({
                    "date": fd.get("date") or od.get("date"),
                    "items": _merge_day_items(od.get("items", []), fd.get("items", []),
                                              stats, fresh_keys_global),
                })
            else:
                res_days.append({
                    "date": fd.get("date"),
                    "items": [_item_copy(x) for x in fd.get("items", [])],
                })
                stats["new_days"] += 1
                stats["new_items"] += len(fd.get("items", []))
        # 源站删掉的日期块继续保留（块内条目统一标记为源站已删）；
        # 但若某个条目已被源站挪到别的日期块（出现在 fresh_keys_global），这里不再重复保留
        for i, od in enumerate(old_days):
            if old_used[i]:
                continue
            kept_items = []
            for it in od.get("items", []):
                if item_key(it) in fresh_keys_global:
                    continue
                c = _item_copy(it)
                c["removed"] = True
                kept_items.append(c)
                stats["kept_items"] += 1
            if not kept_items:
                continue
            res_days.append({"date": od.get("date"), "items": kept_items})
            stats["kept_days"] += 1

        # 日期块按真实日期倒序（认不出日期的块排在最后，保持原相对顺序）
        def _sk(d):
            cal = _day_cal(fm, d.get("date"))
            return cal if cal else (-1, -1, -1)
        res_days.sort(key=_sk, reverse=True)

        merged["days"] = res_days
        merged["day_count"] = len(res_days)
        merged["item_count"] = sum(len(d.get("items", [])) for d in res_days)
        out.append(merged)

    # 本次没抓到的旧月份原样保留（例如只抓最新 2 个月时，其余 64 个月全部保留）
    for key, om in old_by_key.items():
        if key not in used:
            out.append(json.loads(json.dumps(om, ensure_ascii=False)))

    out.sort(key=lambda x: (x.get("year", 0), x.get("month", 0)), reverse=True)
    return out, stats


def optimize_cover(path):
    """封面落盘即压缩：源图常有 3840×2160 甚至 7680×4781，而卡片只显示约 470×210。
    缩到 1000px 宽并重编码（JPEG q80 4:2:2 渐进式），实测 6.3MB → 4.3MB，
    显示尺寸下 PSNR ≥ 37dB（肉眼无差）。幂等：已达标文件跳过，避免重复有损压缩。
    返回 (压缩前字节, 压缩后字节)。"""
    from PIL import Image
    try:
        before = os.path.getsize(path)
        ext = os.path.splitext(path)[1].lower()
        im = Image.open(path)
        w, h = im.size
        # 幂等阈值：PNG 是无损大体积格式，用更宽的阈值判定“已达标”，避免每次抓取都重编一遍；
        # 高度不足 OG_MIN_H 的图即使体积很小也要重处理（补边），所以一并纳入判定。
        limit = 1024 * 1024 if ext == ".png" else 320 * 1024
        if w <= COVER_MAX_W and before <= limit and h >= OG_MIN_H:
            return before, before
        if w > COVER_MAX_W:
            im = im.resize((COVER_MAX_W, max(1, round(h * COVER_MAX_W / w))), Image.LANCZOS)
        im = pad_to_min_height(im, OG_MIN_H)
        tmp = path + ".tmp"
        if ext == ".png":
            # 保留 PNG 以维持 data.json 里的扩展名；照片类 PNG 仍有收益（尺寸缩减）
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGBA" if "transparency" in im.info else "RGB")
            im.save(tmp, "PNG", optimize=True)
        elif ext == ".webp":
            im = im.convert("RGB")
            im.save(tmp, "WEBP", quality=COVER_Q, method=6)
        else:
            im = im.convert("RGB")
            im.save(tmp, "JPEG", quality=COVER_Q, optimize=True, progressive=True, subsampling=1)
        os.replace(tmp, path)
        after = os.path.getsize(path)
        print(f"  cover {os.path.basename(path)}: {before/1024:.0f}KB → {after/1024:.0f}KB ({w}px → {min(w, COVER_MAX_W)}px)")
        return before, after
    except Exception as e:
        print("  cover optimize fail:", path, e)
        try:
            if os.path.exists(path + ".tmp"):
                os.remove(path + ".tmp")
        except OSError:
            pass
        return 0, 0


def og_image_rel(cover_rel):
    """返回适合放进 og:image 的图片相对路径（相对 DOCS）。

    WebP 能给浏览器省带宽，但分享抓取端（微信、钉钉等）只稳定支持 JPG/PNG，
    直接指过去会得到「有标题、没缩略图」的卡片。所以遇到 WebP/AVIF 封面就按需
    生成一张同尺寸 JPEG 旁路文件（<名>.og.jpg），页面内的 <img> 仍用原图。
    封面未变时直接复用已有文件，不重复编码。
    """
    if not cover_rel:
        return "assets/og-default.png"
    if os.path.splitext(cover_rel)[1].lower() not in (".webp", ".avif"):
        return cover_rel
    from PIL import Image
    src = os.path.join(DOCS, cover_rel)
    dst_rel = os.path.splitext(cover_rel)[0] + ".og.jpg"
    dst = os.path.join(DOCS, dst_rel)
    try:
        if os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src):
            return dst_rel
        im = pad_to_min_height(Image.open(src).convert("RGB"), OG_MIN_H)
        im.save(dst, "JPEG", quality=COVER_Q, optimize=True, progressive=True, subsampling=1)
        print(f"  og image {os.path.basename(dst_rel)}: {os.path.getsize(dst)//1024}KB {im.size}")
        return dst_rel
    except Exception as e:
        print("  og image fail:", cover_rel, e)
        return "assets/og-default.png"


def optimize_all_covers():
    """一次性批量压缩存量封面（--optimize-covers），幂等可重复执行。"""
    if not os.path.isdir(COVERS):
        print("未找到 covers 目录")
        return
    n = skip = 0
    before = after = 0
    for f in sorted(os.listdir(COVERS)):
        if not f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            continue
        a, b = optimize_cover(os.path.join(COVERS, f))
        if b and a == b:
            skip += 1
        elif b:
            n += 1
            before += a
            after += b
    print(f"封面压缩完成：优化 {n} 张、已达标跳过 {skip} 张，"
          f"{before/1048576:.1f}MB → {after/1048576:.1f}MB")


def download_cover(url, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return True
    if not url:
        return False
    try:
        r = requests.get(url, headers=HEADERS, timeout=40, stream=True)
        ctype = (r.headers.get("Content-Type") or "").lower()
        if r.status_code != 200 or not ctype.startswith("image/"):
            return False
        size = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(64 * 1024):
                size += len(chunk)
                if size > 8 * 1024 * 1024:   # 单张封面上限 8MB，避免异常大文件拖垮首屏
                    f.close()
                    os.remove(dest)
                    return False
                f.write(chunk)
        if size > 0:
            optimize_cover(dest)   # 下载即压缩：新月份的封面不会再把体积顶回去
        return size > 0
    except Exception as e:
        print("  cover fail:", url, e)
        try:
            if os.path.exists(dest):
                os.remove(dest)
        except OSError:
            pass
    return False


# ============================================================================
# 同站文章镜像（1:1 快照子页）
# ----------------------------------------------------------------------------
# 月页里指向 iui.su 自身文章的条目（如 https://iui.su/1620/），不再直接跳外站，
# 而是跳到本站的 /source/{id}.html —— 该页是源站文章的完整 HTML 快照，样式 1:1。
# 做法：字节级保留源站 HTML，仅把「样式/脚本/图标/logo」等静态资源 URL 改写为
# 本站共享副本；动态内容（二维码、正文外链图片）保持原样。页尾追加「原文」链接。
# ============================================================================

# 同站文章链接 → 文章 ID。接受 iui.su/{id}/ 及带锚点的形式。
_SAME_SITE_RE = re.compile(r"^https?://(?:www\.)?iui\.su/(\d+)/?(?:[#?].*)?$", re.I)

def same_site_pid(link):
    """返回同站文章的数字 ID；外站链接返回 None。"""
    if not link:
        return None
    m = _SAME_SITE_RE.match(link.strip())
    return int(m.group(1)) if m else None


def source_href(pid):
    """镜像子页在站内相对月页目录的 URL（月页在 /month/ 下）。"""
    return f"../source/{pid}.html"


def _download_asset(url, dest):
    """下载单个静态资源到 dest（存在且非空则跳过），返回相对 _assets 的文件名或 None。"""
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return os.path.basename(dest)
    try:
        r = requests.get(url, headers=HEADERS, timeout=40, stream=True)
        if r.status_code != 200:
            return None
        size = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(64 * 1024):
                size += len(chunk)
                if size > 12 * 1024 * 1024:   # 单资源上限 12MB，防异常
                    f.close()
                    os.remove(dest)
                    return None
                f.write(chunk)
        return os.path.basename(dest) if size > 0 else None
    except Exception as e:
        print("  asset fail:", url, e)
        try:
            if os.path.exists(dest):
                os.remove(dest)
        except OSError:
            pass
        return None


def prepare_source_assets():
    """下载镜像页共享资源（CSS/JS/图标/logo），全站共用一套。返回 URL→本地文件名 映射。"""
    # 源站 Mirages 主题版本固定，这里写死官方路径；改版后若路径失效，镜像页仍保留
    # 上一版资源（本地文件在），不会白屏。
    assets = {
        "https://iui.su/li.css": "li.css",
        "https://iui.su/usr/themes/Mirages/css/7.10.6/mirages.min.css": "mirages.min.css",
        "https://iui.su/usr/themes/Mirages/static/jquery/2.2.4/jquery.min.js": "jquery.min.js",
        "https://iui.su/usr/themes/Mirages/js/7.10.6/mirages.main.min.js": "mirages.main.min.js",
        "https://iui.su/2024.ico": "favicon.ico",
        "https://iui.su/logo.png": "logo.png",
    }
    mapping = {}
    for url, name in assets.items():
        got = _download_asset(url, os.path.join(SOURCE_ASSETS, name))
        if got:
            mapping[url] = got
            print(f"  [asset] {name} ({os.path.getsize(os.path.join(SOURCE_ASSETS, name))} B)")
        else:
            print(f"  [asset] 失败，保留外链：{url}")
    # 处理 mirages.min.css 内的相对字体引用：下载字体，改写 CSS 里的 ./fonts/... ./webfonts/...
    # 每次从源站重新取原始 CSS 再改，保证幂等（避免重复运行时基于已改写版本二次处理）。
    css_path = os.path.join(SOURCE_ASSETS, "mirages.min.css")
    css_base = "https://iui.su/usr/themes/Mirages/css/7.10.6/"
    try:
        r = requests.get(css_base + "mirages.min.css", headers=HEADERS, timeout=40)
        if r.status_code == 200 and r.content:
            # 源站 CSS 带 UTF-8 BOM(EF BB BF)。用 r.text 解码会把 BOM 变成 ï»¿ 字符，
            # 写回后紧跟其后的第一条 @font-face(FontAwesome) 会被浏览器吞掉，导致全站
            # 字体图标(下载/回到顶部/导航等)失效。这里按字节去掉 BOM 再解码，保证干净。
            raw_css = r.content
            if raw_css.startswith(b"\xef\xbb\xbf"):
                raw_css = raw_css[3:]
            css = raw_css.decode("utf-8", errors="replace")
            def _fix_font(m):
                rel = m.group(1)                       # 例 ./webfonts/fa-brands-400.svg#fontawesome
                clean = rel.split("#")[0].split("?")[0]  # 去掉 fragment/query 得到真实文件路径
                fname = os.path.basename(clean)
                frag = rel[len(clean):]                # 保留 #fragment / ?query 供 CSS 引用
                local = os.path.join(SOURCE_ASSETS, fname)
                if _download_asset(css_base + rel, local):
                    return f"url({fname}{frag})"
                return m.group(0)
            css2 = re.sub(r"url\(['\"]?(\./(?:fonts|webfonts)/[^)'\"]+)['\"]?\)", _fix_font, css)
            open(css_path, "w", encoding="utf-8").write(css2)
            print("  [asset] 字体已本地化并改写 CSS")
    except Exception as e:
        print("  [asset] CSS 字体处理失败（保留现有）：", e)
    return mapping


# 页尾「原文」提示条：浅色底、细边框，轻量化不喧宾夺主；内联样式避免依赖主题 CSS 版本。
_ORIGINAL_BAR = (
    '<div style="margin:28px auto 8px;max-width:820px;padding:14px 18px;'
    'background:rgba(127,127,127,.08);border:1px solid rgba(127,127,127,.25);'
    'border-radius:8px;font:14px/1.7 -apple-system,BlinkMacSystemFont,\'Segoe UI\',sans-serif;'
    'text-align:center;opacity:.9;">'
    '原文：<a href="{url}" target="_blank" rel="noopener noreferrer" '
    'style="color:#0b6b60;text-decoration:none;word-break:break-all;">{url}</a>'
    '</div>'
)


# 镜像子页主题桥接：让子页跟随主内容页（月页）用户在 localStorage 选的主题。
# 月页与子页同源(pages.dev)，共用 localStorage 的 theme 键(light/dark/paper/green)。
# 子页是官网原文快照，没有月页那套主题系统，故注入一段 head 脚本在 CSS 之前同步读取
# theme 并写到 <html data-mm-theme>，再注入针对官网 DOM 的覆盖样式——这样打开即跟随、
# 无浅色闪现，且子页自身不显示任何切换面板（只读，不提供切换）。
# 色值与抓取站 style.css 的 4 套主题保持一致，保证月页/子页视觉连贯。
_THEME_BRIDGE_JS = (
    '<script>(function(){try{var t=localStorage.getItem("theme");'
    'if(!/^(light|dark|paper|green)$/.test(t||""))t="light";'
    'document.documentElement.setAttribute("data-mm-theme",t);'
    '}catch(e){}})();</script>'
    # 正文图片走源站/图床直链，失效时把裂图换成「图片已失效」占位块，
    # 避免破图图标破坏排版。error 事件不冒泡，必须用捕获阶段监听；
    # 再加一次 DOMContentLoaded 兜底扫描（脚本绑定前就已失败的图片）。
    '<script>(function(){'
    'function mk(img){'
    'try{'
    'if(!img||img.tagName!=="IMG"||img.getAttribute("data-mm-broken"))return;'
    'img.setAttribute("data-mm-broken","1");'
    'var r=img.getBoundingClientRect();'
    'var s=document.createElement("span");'
    's.className="mm-img-fallback"+(r.width&&r.width<64?" mm-img-fallback-sm":"");'
    's.textContent="图片已失效";'
    'img.style.display="none";'
    'if(img.parentNode)img.parentNode.insertBefore(s,img.nextSibling);'
    '}catch(e){}'
    '}'
    'document.addEventListener("error",function(e){mk(e.target)},true);'
    'document.addEventListener("DOMContentLoaded",function(){'
    'try{var a=document.images;for(var i=0;i<a.length;i++){'
    'var im=a[i];if(im.complete&&im.naturalWidth===0&&im.getAttribute("src"))mk(im);'
    '}}catch(e){}'
    '});'
    '})();</script>'
    # 手机端目录抽屉遮罩：面板不再全屏，左侧露出正文并压暗，点遮罩即关闭
    '<script>(function(){'
    'function init(){'
    'try{'
    'var wrap=document.getElementById("wrap");if(!wrap)return;'
    'var m=document.getElementById("mm-toc-mask");'
    'if(!m){m=document.createElement("div");m.id="mm-toc-mask";document.body.appendChild(m);}'
    'function sync(){document.body.classList.toggle("mm-toc-open",wrap.classList.contains("display-menu-tree"));}'
    'try{new MutationObserver(sync).observe(wrap,{attributes:true,attributeFilter:["class"]});}catch(e){}'
    'sync();'
    'm.addEventListener("click",function(){'
    'var t=document.getElementById("toggle-menu-tree");'
    'if(t&&t.click){t.click();}else{wrap.classList.remove("display-menu-tree");document.body.classList.remove("mm-toc-open");}'
    '},false);'
    '}catch(e){}'
    '}'
    'if(document.readyState==="loading"){document.addEventListener("DOMContentLoaded",init);}else{init();}'
    '})();</script>'
    # 回到顶部按钮：页脚进入视口时隐藏，避免压在页脚版权文字上
    '<script>(function(){'
    'function init(){'
    'try{'
    'var f=document.getElementById("footer");if(!f)return;'
    'function on(){document.body.classList.toggle("mm-bt-off",f.getBoundingClientRect().top<window.innerHeight);}'
    'if("IntersectionObserver" in window){new IntersectionObserver(on,{threshold:0}).observe(f);}'
    'window.addEventListener("scroll",on,{passive:true});window.addEventListener("resize",on);'
    'on();'
    '}catch(e){}'
    '}'
    'if(document.readyState==="loading"){document.addEventListener("DOMContentLoaded",init);}else{init();}'
    '})();</script>'
)
_THEME_BRIDGE_CSS = (
    '<style id="mm-theme-bridge">'
    # 正文卡片/容器：在浅色主题下不覆盖（保持官网原样），其他主题覆盖
    'html[data-mm-theme="dark"] body{background:#1c1c1e!important;color:#c8c8c8!important}'
    'html[data-mm-theme="dark"] .post-content,'
    'html[data-mm-theme="dark"] .content-tabs,'
    'html[data-mm-theme="dark"] .content-tabs-body,'
    'html[data-mm-theme="dark"] .container,'
    'html[data-mm-theme="dark"] .post,'
    'html[data-mm-theme="dark"] .post-near,'
    'html[data-mm-theme="dark"] .post-buttons{background:#1c1c1e!important;color:#c8c8c8!important}'
    'html[data-mm-theme="dark"] .content-tab-content,'
    'html[data-mm-theme="dark"] .content-tab-content.selected,'
    'html[data-mm-theme="dark"] .content-tab-title{background:#2a2a2c!important;color:#c8c8c8!important;border-color:#3a3a3c!important}'
    'html[data-mm-theme="dark"] .content-tab-title.selected{background:#3a3a3c!important;color:#f0f0f0!important;border-color:#3a3a3c!important}'
    'html[data-mm-theme="dark"] .content-file,'
    'html[data-mm-theme="dark"] .content-file-filename,'
    'html[data-mm-theme="dark"] .content-tab-content a,'
    'html[data-mm-theme="dark"] .content-file-icon{color:#e8e8e8!important}'
    'html[data-mm-theme="dark"] .post-content a,'
    'html[data-mm-theme="dark"] a{color:#2ec4b6!important}'
    'html[data-mm-theme="dark"] h1,html[data-mm-theme="dark"] h2,'
    'html[data-mm-theme="dark"] h3,html[data-mm-theme="dark"] .post-title{color:#f0f0f0!important}'
    'html[data-mm-theme="dark"] pre,html[data-mm-theme="dark"] code{background:#2a2a2c!important;color:#ddd!important}'
    # 弹出面板：导航侧栏 / 目录侧栏 / 搜索框 / 下拉菜单（官网这些是写死的浅色，需单独覆盖）
    'html[data-mm-theme="dark"] #wrap.display-nav,'
    'html[data-mm-theme="dark"] #wrap.display-menu-tree,'
    'html[data-mm-theme="dark"] #nav,'
    'html[data-mm-theme="dark"] #post-menu,'
    'html[data-mm-theme="dark"] #qr-box,'
    'html[data-mm-theme="dark"] .navbar navbar-color,'
    'html[data-mm-theme="dark"] #navbar,'
    'html[data-mm-theme="dark"] .dropdown-menu{background:#1c1c1e!important;color:#c8c8c8!important}'
    'html[data-mm-theme="dark"] .category-list{background:#2a2a2c!important}'
    'html[data-mm-theme="dark"] .category-list a{background:#343436!important;color:#2ec4b6!important}'
    'html[data-mm-theme="dark"] .navbar-search-container,'
    'html[data-mm-theme="dark"] #nav input.search,'
    'html[data-mm-theme="dark"] .search-form-input{background:#2a2a2c!important;color:#c8c8c8!important;border-color:#3a3a3c!important}'
    'html[data-mm-theme="dark"] #toc-content,'
    'html[data-mm-theme="dark"] #toc-content a{color:#a8a8a8!important}'
    # 米黄
    'html[data-mm-theme="paper"] body{background:#faf6ea!important;color:#333!important}'
    'html[data-mm-theme="paper"] .post-content,html[data-mm-theme="paper"] .content-tabs,'
    'html[data-mm-theme="paper"] .content-tabs-body,html[data-mm-theme="paper"] .container,'
    'html[data-mm-theme="paper"] .post,html[data-mm-theme="paper"] .post-near{background:#fffdf7!important;color:#333!important}'
    'html[data-mm-theme="paper"] .post-content a,html[data-mm-theme="paper"] a{color:#7a5f14!important}'
    'html[data-mm-theme="paper"] .content-tab-title{background:#f2ece0!important;color:#5a5040!important;border-color:#e0d8c0!important}'
    'html[data-mm-theme="paper"] .content-tab-title.selected{background:#fffdf7!important;color:#7a5f14!important;border-color:#e0d8c0!important}'
    'html[data-mm-theme="paper"] #wrap.display-nav,html[data-mm-theme="paper"] #wrap.display-menu-tree,'
    'html[data-mm-theme="paper"] #nav,html[data-mm-theme="paper"] #post-menu,'
    'html[data-mm-theme="paper"] #qr-box,html[data-mm-theme="paper"] .dropdown-menu{background:#faf6ea!important;color:#333!important}'
    'html[data-mm-theme="paper"] .category-list{background:#f2ece0!important}'
    'html[data-mm-theme="paper"] .category-list a{background:#fffdf7!important;color:#7a5f14!important}'
    'html[data-mm-theme="paper"] .navbar-search-container,html[data-mm-theme="paper"] #nav input.search,'
    'html[data-mm-theme="paper"] .search-form-input{background:#fffdf7!important;color:#333!important;border-color:#e0d8c0!important}'
    # 护眼绿
    'html[data-mm-theme="green"] body{background:#e7efe7!important;color:#333!important}'
    'html[data-mm-theme="green"] .post-content,html[data-mm-theme="green"] .content-tabs,'
    'html[data-mm-theme="green"] .content-tabs-body,html[data-mm-theme="green"] .container,'
    'html[data-mm-theme="green"] .post,html[data-mm-theme="green"] .post-near{background:#f4f8f4!important;color:#333!important}'
    'html[data-mm-theme="green"] .post-content a,html[data-mm-theme="green"] a{color:#2d6a42!important}'
    'html[data-mm-theme="green"] .content-tab-title{background:#dde8dd!important;color:#3f5a48!important;border-color:#cfe0cf!important}'
    'html[data-mm-theme="green"] .content-tab-title.selected{background:#f4f8f4!important;color:#2d6a42!important;border-color:#cfe0cf!important}'
    'html[data-mm-theme="green"] #wrap.display-nav,html[data-mm-theme="green"] #wrap.display-menu-tree,'
    'html[data-mm-theme="green"] #nav,html[data-mm-theme="green"] #post-menu,'
    'html[data-mm-theme="green"] #qr-box,html[data-mm-theme="green"] .dropdown-menu{background:#e7efe7!important;color:#333!important}'
    'html[data-mm-theme="green"] .category-list{background:#dde8dd!important}'
    'html[data-mm-theme="green"] .category-list a{background:#f4f8f4!important;color:#2d6a42!important}'
    'html[data-mm-theme="green"] .navbar-search-container,html[data-mm-theme="green"] #nav input.search,'
    'html[data-mm-theme="green"] .search-form-input{background:#f4f8f4!important;color:#333!important;border-color:#cfe0cf!important}'
    # Next/Prev 卡片标题：官网 a/span 写死深黑(rgb(32,32,32))，深色主题下压在深底看不见，需提亮
    'html[data-mm-theme="dark"] .post-near a,'
    'html[data-mm-theme="dark"] .post-near a span,'
    'html[data-mm-theme="dark"] .post-near .post-near-span span{color:#c8c8c8!important}'
    'html[data-mm-theme="dark"] .post-near a .color-main{color:#2ec4b6!important}'
    'html[data-mm-theme="paper"] .post-near a,html[data-mm-theme="paper"] .post-near a span{color:#333!important}'
    'html[data-mm-theme="green"] .post-near a,html[data-mm-theme="green"] .post-near a span{color:#333!important}'
    # 返回首页 / 访问原文 按钮：官网 .btn 左右 padding 高达 45px + ellipsis，手机上「返回首页」被截成「返…」。
    # 原 .post-buttons a 写死 1/3 宽且无间距，两个按钮紧贴在一起。统一改为弹性居中 + 明确间距 + 自适应宽度。
    '.post-buttons{display:flex!important;justify-content:center!important;align-items:center!important;gap:.9rem!important;flex-wrap:wrap!important}'
    '.post-buttons a{width:auto!important;min-width:7.6rem!important;margin:0!important;padding:.5rem 1.2rem!important;text-align:center!important;text-overflow:clip!important;white-space:nowrap!important;-webkit-tap-highlight-color:transparent!important}'
    # 官网 .btn.btn-grey:hover/:active 是深底白字；触屏点一下后 hover 态会粘住，页面往返/切回时按钮
    # 就像“变了色”，visited 也可能命中浏览器默认色。这里把各状态统一锁成常态配色，并去掉焦点描边。
    'html[data-mm-theme] .post-buttons .btn.btn-grey,'
    'html[data-mm-theme] .post-buttons .btn.btn-grey:link,'
    'html[data-mm-theme] .post-buttons .btn.btn-grey:visited,'
    'html[data-mm-theme] .post-buttons .btn.btn-grey:hover,'
    'html[data-mm-theme] .post-buttons .btn.btn-grey:focus,'
    'html[data-mm-theme] .post-buttons .btn.btn-grey:active{background:#fafafa!important;color:#333!important;border-color:#ccc!important;outline:none!important}'
    'html[data-mm-theme="dark"] .post-buttons .btn.btn-grey,'
    'html[data-mm-theme="dark"] .post-buttons .btn.btn-grey:link,'
    'html[data-mm-theme="dark"] .post-buttons .btn.btn-grey:visited,'
    'html[data-mm-theme="dark"] .post-buttons .btn.btn-grey:hover,'
    'html[data-mm-theme="dark"] .post-buttons .btn.btn-grey:focus,'
    'html[data-mm-theme="dark"] .post-buttons .btn.btn-grey:active{background:#2a2a2c!important;color:#e8e8e8!important;border-color:#3a3a3c!important}'
    # 页脚与文末区域白边：#wrap(整页wrapper)、#body-bottom(Next/Prev+按钮区, 写死白底)、
    # #footer(写死浅灰底) 在深色下各露白边，统一纳入 4 套主题覆盖
    'html[data-mm-theme="dark"] #wrap,html[data-mm-theme="dark"] #body-bottom,'
    'html[data-mm-theme="dark"] #footer{background:#1c1c1e!important}'
    'html[data-mm-theme="paper"] #wrap,html[data-mm-theme="paper"] #body-bottom,'
    'html[data-mm-theme="paper"] #footer{background:#faf6ea!important}'
    'html[data-mm-theme="green"] #wrap,html[data-mm-theme="green"] #body-bottom,'
    'html[data-mm-theme="green"] #footer{background:#e7efe7!important}'
    # 模板外壳固定写死 body.desktop.chrome（源站桌面端类名），源站 CSS 对
    # body.desktop.chrome 的 #wrap/#footer 设了 -10px 负边距、navbar 设了左右 -10px，
    # 于是任何视口下页面都比屏幕宽 20px、可横向拖动 10px（真机手机同样命中）。
    # 覆盖回 0，并保留桌面端展开目录树时 #wrap 让出 260px 的原规则。
    'html[data-mm-theme] body.desktop.chrome #wrap{margin-left:0!important;margin-right:0!important;width:100%!important}'
    'html[data-mm-theme] body.desktop.chrome #wrap.display-menu-tree{width:calc(100% - 260px)!important}'
    'html[data-mm-theme] body.desktop.chrome #footer{margin-left:0!important;margin-right:0!important;width:100%!important}'
    'html[data-mm-theme] body.desktop.chrome .navbar.fixed-top{left:0!important;right:0!important}'
    # 深色下表格行（tr/td 写死白底/浅灰斑马纹）和折叠面板头部仍是刺眼白块，一并压成主题色
    'html[data-mm-theme="dark"] .post-content table,'
    'html[data-mm-theme="dark"] .post-content tbody,'
    'html[data-mm-theme="dark"] .post-content tr,'
    'html[data-mm-theme="dark"] .post-content td,'
    'html[data-mm-theme="dark"] .post-content th{background:#2a2a2c!important;color:#c8c8c8!important;border-color:#3a3a3c!important}'
    'html[data-mm-theme="dark"] .collapse-header,'
    'html[data-mm-theme="dark"] .collapse-header.show{background:#2a2a2c!important;color:#e8e8e8!important}'
    # 站内搜索框 action 指向 https://iui.su/，被本站 CSP form-action 'none' 拦死，
    # 是点了没反应的死控件；本地也没有对应搜索页，直接隐藏，避免误导。
    'html[data-mm-theme] .search-box,html[data-mm-theme] .navbar-search-container{display:none!important}'
    # 手机端目录抽屉：源站把 #post-menu 设计成右侧滑出 280px 面板 + #wrap 缩窄 280px，
    # 在 390px 屏幕上展开后正文只剩 86px 宽，标题被挤成一字一行的竖排（源站组件自身缺陷）。
    # 这里改为全宽覆盖式抽屉：正文宽度不变、目录盖在页面上方，右上角圆钮关闭。
    # 图片失效占位块（配合 _THEME_BRIDGE_JS 的 error 捕获）
    '.mm-img-fallback{display:inline-flex!important;align-items:center!important;justify-content:center!important;min-width:140px;min-height:64px;padding:12px 18px;border:1px dashed #c9c9c9;border-radius:8px;background:#fafafa;color:#8a8a8a;font-size:13px;line-height:1.4;vertical-align:middle;box-sizing:border-box}'
    '.mm-img-fallback-sm{min-width:0;min-height:0;padding:5px 8px;font-size:11px;border-radius:6px}'
    'html[data-mm-theme="dark"] .mm-img-fallback{background:#2a2a2c;border-color:#3a3a3c;color:#8f8f8f}'
    'html[data-mm-theme="paper"] .mm-img-fallback{background:#f2ece0;border-color:#d8cfb5;color:#8a7f63}'
    'html[data-mm-theme="green"] .mm-img-fallback{background:#e3ece3;border-color:#c5d7c5;color:#5f7a66}'
    # 回到顶部：源站默认 bg rgba(255,255,255,.1) 在浅色下只剩一圈阴影，像"幽灵圆"，
    # 还会叠在页脚文字上；这里改成实心圆钮，跟随四套主题，滚到页脚时自动隐藏。
    # 注意：源站 #backtop 带 .waves-button 类，padding:.85em 1.1em + line-height:1em，
    # 会把 44px 圆里的图标挤出中心（箭头偏下）。这里重置 padding、改 flex 居中，
    # 并隐藏字体图标，改用 ::before 画 2.5px 描边 chevron，不依赖字体加载、放大不糊。
    'html[data-mm-theme] #backtop{display:flex!important;align-items:center!important;justify-content:center!important;box-sizing:border-box!important;padding:0!important;bottom:20px!important;right:16px!important;width:46px!important;height:46px!important;line-height:1!important;overflow:hidden!important;border-radius:50%!important;background:#fff!important;color:#222!important;border:1px solid #c8c8c8!important;box-shadow:0 3px 12px rgba(0,0,0,.22)!important;font-size:0!important;transform:none!important;transition:opacity .2s ease,box-shadow .2s ease!important}'
    'html[data-mm-theme] #backtop i{display:none!important}'
    'html[data-mm-theme] #backtop::before{content:""!important;display:block!important;width:12px!important;height:12px!important;box-sizing:border-box!important;border-left:3px solid currentColor!important;border-top:3px solid currentColor!important;transform:translateY(3.5px) rotate(45deg)!important}'
    'html[data-mm-theme] #backtop:hover{color:#16a085!important;transform:none!important;box-shadow:0 5px 16px rgba(0,0,0,.28)!important}'
    'html[data-mm-theme="dark"] #backtop{background:#3d3d40!important;color:#f2f2f2!important;border-color:#5c5c60!important;box-shadow:0 4px 14px rgba(0,0,0,.55)!important}'
    'html[data-mm-theme="dark"] #backtop:hover{color:#2dd4bf!important}'
    'html[data-mm-theme="paper"] #backtop{background:#fffaf0!important;color:#4a4235!important;border-color:#d5cab0!important}'
    'html[data-mm-theme="green"] #backtop{background:#f1f7f2!important;color:#245a37!important;border-color:#b9d0bd!important}'
    'html[data-mm-theme] #backtop.mm-hide,html[data-mm-theme] body.mm-bt-off #backtop,html[data-mm-theme] body.display-menu-tree #backtop{opacity:0!important;pointer-events:none!important}'
    '#mm-toc-mask{display:none}'
    '@media (max-width:767px){'
    '#mm-toc-mask{display:block;position:fixed;left:0;top:0;right:0;bottom:0;background:rgba(0,0,0,.38);z-index:870;opacity:0;pointer-events:none;transition:opacity .25s ease}'
    'body.mm-toc-open #mm-toc-mask{opacity:1;pointer-events:auto}'
    'html[data-mm-theme] body.desktop.chrome #wrap.display-menu-tree{width:100%!important;margin-left:0!important}'
    'html[data-mm-theme] #post-menu{right:0!important;width:76vw!important;max-width:320px!important;border-left:1px solid rgba(0,0,0,.08)!important;transition:transform .25s ease!important;transform:translateX(100%)!important;box-shadow:-8px 0 24px rgba(0,0,0,.16)!important}'
    'html[data-mm-theme] #wrap.display-menu-tree #post-menu{transform:translateX(0)!important}'
    'html[data-mm-theme] body.display-menu-tree{overflow:hidden!important}'
    # 正文里的宽表格（如 3635 的 CDN 节点对照表）在 390px 屏上溢出正文被裁掉：
    # 源站 mirages.min.css 的 .table-responsive{overflow:inherit} 把 Bootstrap 自带的
    # overflow-x:auto 覆盖成了 visible，这里把它恢复，让表格在自己的容器里横向滚动。
    'html[data-mm-theme] .post-content .table-responsive{display:block!important;width:100%!important;max-width:100%!important;overflow-x:auto!important;-webkit-overflow-scrolling:touch!important}'
    'html[data-mm-theme] .post-content .table-responsive table{width:max-content!important;max-width:none!important;min-width:100%!important}'
    # 长英文标题（如 3635「Docker/Huggingface/NPM…」）在 390px 屏无法断词会溢出被裁，允许任意位置断行。
    'html[data-mm-theme] .post-title{overflow-wrap:anywhere!important;word-break:break-word!important}'
    'html[data-mm-theme] #toc-content{padding:64px 24px 32px 28px!important}'
    'html[data-mm-theme] #post-menu-title{padding:0 0 10px!important}'
    'html[data-mm-theme] #post-menu .index-menu-link{padding:12px 0!important;font-size:16px!important;line-height:1.5!important}'
    'html[data-mm-theme] a#toggle-menu-tree,html[data-mm-theme] #wrap.display-menu-tree a#toggle-menu-tree{top:45%!important;bottom:auto!important;right:-14px!important;margin:0!important;width:44px!important;height:44px!important;line-height:44px!important;padding:0 0 0 9px!important;text-align:left!important;border-radius:44px 0 0 44px!important;transform:none!important;font-size:1.15rem!important;z-index:1001!important;box-shadow:0 2px 10px rgba(0,0,0,.18)!important}'
    'html[data-mm-theme] a#toggle-menu-tree.hide{right:-50px!important}'
    'html[data-mm-theme] #wrap.display-menu-tree a#toggle-menu-tree{top:14px!important;right:12px!important;padding:0!important;text-align:center!important;border-radius:50%!important;box-shadow:none!important;z-index:1002!important}'
    '}'
    '</style>'
)
_THEME_BRIDGE = _THEME_BRIDGE_CSS + _THEME_BRIDGE_JS


def source_fingerprint(html):
    """提取源站文章正文的「内容指纹」用于联动判重。

    只取标题 + 正文可见文本 + 正文内所有链接 href + <pre> 代码块——这些是读者真正
    关心的内容；导航、统计脚本、时间戳、二维码等动态噪声一律排除，避免误判为「变了」
    导致每天无谓重写文件、触发 Cloudflare 重新部署。
    """
    soup = BeautifulSoup(html, "html.parser")
    parts = []
    title = soup.select_one("h1.post-title")
    if title:
        parts.append(title.get_text(" ", strip=True))
    art = soup.select_one(".post-content")
    if art:
        parts.append(art.get_text(" ", strip=True))
        for a in art.find_all("a", href=True):
            parts.append("A:" + a.get("href", "").strip())
        for pre in art.find_all("pre"):
            parts.append("PRE:" + pre.get_text(" ", strip=True))
    raw = "\n".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_source_meta():
    """读取 {pid: 内容指纹} 映射；文件缺失/损坏时返回空 dict（首次运行）。"""
    try:
        with open(SOURCE_META, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_source_meta(meta):
    """原子写回指纹映射。"""
    tmp = SOURCE_META + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, SOURCE_META)


def strip_qr_codes(html):
    """移除两种二维码的触发按钮与弹层（本页二维码 / 打赏码）。

    这两类图片都是外链：本页二维码来自 api.sjtu.edu.cn 动态生成接口，
    打赏码来自美团图床。归档站脱离官网域名后，这些外链在部分网络环境
    （尤其移动网络）下经常加载失败显示为裂图，故直接过滤。按钮与弹层
    一并移除，避免留下点不开的空按钮。
    """
    # 触发按钮：<a id="toggle-post-qr-code">QR Code</a> / <a id="toggle-reward-qr-code">Tip</a>
    html = re.sub(r'''<a\b[^>]*\bid=["']toggle-post-qr-code["'][^>]*>.*?</a\s*>''', '', html, flags=re.I | re.S)
    html = re.sub(r'''<a\b[^>]*\bid=["']toggle-reward-qr-code["'][^>]*>.*?</a\s*>''', '', html, flags=re.I | re.S)
    # 弹层：<div class="post-qr-code-box">…</div> / <div class="reward-qr-code-box">…</div>
    html = re.sub(r'''<div\b[^>]*\bclass=["'][^"']*\bpost-qr-code-box\b[^"']*["'][^>]*>.*?</div\s*>''', '', html, flags=re.I | re.S)
    html = re.sub(r'''<div\b[^>]*\bclass=["'][^"']*\breward-qr-code-box\b[^"']*["'][^>]*>.*?</div\s*>''', '', html, flags=re.I | re.S)
    return html


def add_visit_original_button(html, pid):
    """在「返回首页」按钮旁加一个「访问原文」按钮，指向官网原文（新标签打开）。"""
    original_url = f"https://iui.su/{pid}/"
    btn = (
        '<a class="btn btn-grey" href="' + esc(original_url) + '" '
        'target="_blank" rel="noopener noreferrer">访问原文</a>'
    )
    # 幂等：先清掉此前可能注入过的同名按钮，避免对已快照页面重复处理时出现两个
    html = re.sub(
        r'<a\b[^>]*href=["\']https://iui\.su/' + re.escape(str(pid)) + r'/["\'][^>]*>\s*访问原文\s*</a\s*>',
        '', html, flags=re.I | re.S,
    )
    # 插在「返回首页」按钮(#toggle-archives)之后；找不到则插到 .post-buttons 内；
    # 老文章连 .post-buttons 都没有时，补一个按钮区挂在 </article> 前，保证两个按钮都在
    if re.search(r'<a\b[^>]*\bid=["\']toggle-archives["\'][^>]*>.*?</a\s*>', html, flags=re.I | re.S):
        html = re.sub(
            r'(<a\b[^>]*\bid=["\']toggle-archives["\'][^>]*>.*?</a\s*>)',
            lambda m: m.group(1) + btn, html, count=1, flags=re.I | re.S,
        )
    elif re.search(r'<div\b[^>]*\bclass=["\'][^"\']*\bpost-buttons\b[^"\']*["\'][^>]*>', html, re.I):
        html = re.sub(
            r'(<div\b[^>]*\bclass=["\'][^"\']*\bpost-buttons\b[^"\']*["\'][^>]*>)',
            lambda m: m.group(1) + btn, html, count=1, flags=re.I,
        )
    elif '</article>' in html:
        block = ('<div class="post-buttons">'
                 '<a id="toggle-archives" class="btn btn-grey" href="/">返回首页</a>'
                 + btn + '</div>')
        html = html.replace('</article>', block + '</article>', 1)
    return html


# 防域名校验：main.js 用 atob 解出含 iui.su 的域名种子，host 不匹配就清空 body。
# head 最前注入 atob 钩子，把解码结果里的 iui.su 换成当前访问域名，任何域名下都能通过。
_SOURCE_ATOB_HOOK = (
    '<script>(function(){var _a=window.atob;window.atob=function(s){'
    'var r=_a.call(window,s);try{if(r.indexOf("iui.su")>=0)'
    'r=r.replace(/iui\\.su/g,location.hostname);}catch(e){}return r;};})();</script>'
)

_SOURCE_SHELL_CACHE = None


def load_source_shell():
    """读取固定模板 source_shell.html（只读一次）。"""
    global _SOURCE_SHELL_CACHE
    if _SOURCE_SHELL_CACHE is None:
        with open(SOURCE_SHELL, encoding="utf-8") as f:
            _SOURCE_SHELL_CACHE = f.read()
    return _SOURCE_SHELL_CACHE


def source_template_hash():
    """固定模板 + 主题桥接的指纹：二者任一改动，下一次全量抓取自动重建全部子页。"""
    h = hashlib.sha256()
    h.update(load_source_shell().encode("utf-8"))
    h.update(_THEME_BRIDGE.encode("utf-8"))
    return h.hexdigest()[:16]


def extract_source_parts(html):
    """从源站文章页抽出每篇会变的内容：正文 article / 目录抽屉 / 上下篇 / 标题 / 描述。
    壳（页头、导航、页脚、主题、脚本）由固定模板统一提供，不再逐页快照。"""
    m = re.search(r'<article\b[^>]*class="[^"]*\bpost\b[^"]*"[^>]*>.*?</article>', html, re.S)
    article = m.group(0) if m else ""
    toc = ""
    if '<div id="post-menu">' in html and '<a id="toggle-menu-tree"' in html:
        s = html.find('<a id="toggle-menu-tree"')
        e = html.find('<div class="container">', s)
        if e > s:
            toc = html[s:e].strip()
    near = ""
    m2 = re.search(r'<div class="post-near">.*?</div>', html, re.S)
    if m2:
        near = m2.group(0).strip()
    mt = re.search(r"<title>(.*?)</title>", html, re.S)
    title = _html_unescape(mt.group(1).strip()) if mt else ""
    md = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', html)
    desc = _html_unescape(md.group(1)) if md else ""
    return article, toc, near, title, desc


_SAME_SITE_HREF_RE = re.compile(
    r'''(href=)(["'])(?:https?:)?//(?:www\.)?iui\.su/(\d+)/?(?:[#?][^"']*)?\2''', re.I)


def rewrite_source_links(fragment, own_pid, known_pids=None, month_map=None):
    """把正文/上下篇里的同站链接改为站内地址，源站不可达时导航仍可用。

    - 指向已镜像文章（known_pids）→ ./{pid}.html
    - 指向月度文章（month_map: pid → YYYY-MM）→ ../month/{ym}.html
    - 其余（分类页、未镜像的文章、外站）保持原样
    自身链接、「访问原文」按钮（在本函数之后注入）不受影响。
    """
    if not fragment:
        return fragment

    # 源站个别链接把 URL 多包了一层括号（如 3154: href="(https://iui.su/3397/"），
    # 浏览器会把它当相对路径拼出 404，这里先剥掉首尾括号/空白再改写。
    fragment = re.sub(
        r'''href=(["'])[\s(]*(https?://[^"'()\s]+)[\s)]*\1''',
        r'href=\1\2\1', fragment)

    def repl(m):
        target = m.group(3)
        if str(target) == str(own_pid):
            return m.group(0)
        if known_pids and int(target) in known_pids:
            return f'{m.group(1)}{m.group(2)}./{target}.html{m.group(2)}'
        if month_map and target in month_map:
            return f'{m.group(1)}{m.group(2)}../month/{month_map[target]}.html{m.group(2)}'
        return m.group(0)

    return _SAME_SITE_HREF_RE.sub(repl, fragment)


def build_source_page(pid, html, asset_map=None, known_pids=None, month_map=None):
    """把源站文章页套进固定模板：壳固定，只同步文章内容 + 目录 + 上下篇。"""
    article, toc, near, title, desc = extract_source_parts(html)
    if not article:
        raise ValueError("未找到文章正文 <article>")
    # 过滤两种二维码（外链易裂图）：触发按钮 + 弹层一并移除
    article = strip_qr_codes(article)
    # 正文与上下篇里的同站文章链接改走本地镜像/月页，避免跳出归档站
    article = rewrite_source_links(article, pid, known_pids, month_map)
    near = rewrite_source_links(near, pid, known_pids, month_map)
    # 「访问原文」按钮：放在「返回首页」按钮旁
    article = add_visit_original_button(article, pid)
    page = load_source_shell()
    page = (page
            .replace("<!--MM_HEAD_INJECT-->", _THEME_BRIDGE + _SOURCE_ATOB_HOOK)
            .replace("{{PAGE_TITLE}}", esc(title))
            .replace("{{PAGE_DESC}}", esc(desc))
            .replace("{{TOC_BLOCK}}", (toc + "\n        ") if toc else "")
            .replace("{{ARTICLE}}", article)
            .replace("{{NEAR}}", near))
    # 静态资源 URL → 本站共享副本（相对 docs/source/ 的 ./_assets/）
    if asset_map:
        for url, name in asset_map.items():
            page = page.replace(url, f"./_assets/{name}")
    return page


def collect_source_pids(months):
    """从月度数据中提取所有同站文章 ID（外链天然不在其中）。"""
    pids = set()
    for m in months or []:
        for d in m.get("days", []):
            for it in d.get("items", []):
                pid = same_site_pid(it.get("link"))
                if pid:
                    pids.add(pid)
    return pids


# 存量快照模式：历史子页默认永久冻结，不自动重抓、不自动覆盖（源站编辑/删除都不影响本地存档）。
# 需要跟随源站更新时手动运行：--verify-source（全量比对指纹，变化才重建）或 --refresh-source（强制重建）。
SOURCE_VERIFY_DAYS = 0


def crawl_source_pages(months, force=False, old_months=None, verify=False):
    """同步同站文章镜像子页（存量快照模式）。返回 {pid: True/False}。

    默认只抓「相对旧档新增的同站条目」+ 本地缺失兜底；已有子页不再请求源站。
    - 外站条目不在 pids 内，天然不碰子页
    - 模板变更时优先用本地快照重套新模板，不依赖源站存活
    - --verify-source / --refresh-source 仅在手动需要跟随源站更新时使用
    """
    pids = collect_source_pids(months)
    if not pids:
        print("没有同站文章链接，跳过镜像抓取")
        return {}

    old_pids = collect_source_pids(old_months) if old_months else set()
    new_pids = pids - old_pids

    meta = load_source_meta()
    tpl_hash = source_template_hash()
    tpl_changed = meta.get("_template") != tpl_hash
    # 链接改写上下文：已知可用的站内镜像 + 月页 ID→年月映射
    known_pids = set(pids)
    for k in meta:
        if str(k).isdigit():
            known_pids.add(int(k))
    month_map = {str(m.get("id")): f"{m.get('year')}-{int(m.get('month', 0)):02d}"
                 for m in months or [] if m.get("id") and m.get("year") and m.get("month")}

    missing = set()
    for pid in pids:
        dest = os.path.join(SOURCE_DIR, f"{pid}.html")
        if (str(pid) not in meta or not os.path.exists(dest)
                or os.path.getsize(dest) == 0):
            missing.add(pid)

    if force or verify:
        fetch_targets = set(pids)      # 手动全量校对/强制重建，才联网重抓全部
        local_targets = set()
        mode = "强制重建全部" if force else "手动全量校对"
    elif tpl_changed:
        # 模板更新不联网：有本地快照的用旧 HTML 抽出正文重套新壳，只补抓缺失的
        fetch_targets = set(missing)
        local_targets = set(pids) - fetch_targets
        mode = f"模板更新→本地重套 {len(local_targets)} 篇、补抓缺失 {len(fetch_targets)} 篇"
    else:
        fetch_targets = set(new_pids) | set(missing)
        local_targets = set()
        mode = f"增量（新增同站 {len(new_pids)} 篇）"

    skipped = len(pids) - len(fetch_targets) - len(local_targets)
    print(f"=== 同站文章镜像：共 {len(pids)} 篇，{mode}，本轮待处理 {len(fetch_targets) + len(local_targets)} 篇，"
          f"冻结历史 {skipped} 篇 ===")

    result = {pid: True for pid in (pids - fetch_targets - local_targets)}
    changed = 0

    # 1) 模板更新：本地快照重套模板（不依赖源站）
    for pid in sorted(local_targets):
        dest = os.path.join(SOURCE_DIR, f"{pid}.html")
        try:
            old_html = open(dest, encoding="utf-8").read()
            snapshot = build_source_page(pid, old_html, {}, known_pids, month_map)
            tmp = dest + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(snapshot)
            os.replace(tmp, dest)
            changed += 1
            result[pid] = True
            print(f"  [本地] {pid} → 重套模板 source/{pid}.html ({len(snapshot.encode())} B)")
        except Exception as e:
            print(f"  [本地] {pid} 重套模板失败（保留旧文件）：{e}")
            result[pid] = False

    # 2) 需要联网的目标（新增/缺失/手动校对）：此时才准备共享资源并发起源站请求
    if fetch_targets:
        asset_map = prepare_source_assets()
        for i, pid in enumerate(sorted(fetch_targets), 1):
            dest = os.path.join(SOURCE_DIR, f"{pid}.html")
            try:
                html = fetch(f"https://iui.su/{pid}/")
                if not html or ".post-content" not in html:
                    print(f"  [{i}/{len(fetch_targets)}] {pid} 结构异常，保留旧档跳过")
                    result[pid] = False
                    continue
                fp = source_fingerprint(html)
                existed = str(pid) in meta
                need = (force
                        or tpl_changed
                        or not existed
                        or meta[str(pid)] != fp
                        or not os.path.exists(dest)
                        or os.path.getsize(dest) == 0)
                if not need:
                    result[pid] = True   # 原文未变，子页保持不动
                    continue
                snapshot = build_source_page(pid, html, asset_map, known_pids, month_map)
                tmp = dest + ".tmp"
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    f.write(snapshot)
                os.replace(tmp, dest)
                meta[str(pid)] = fp
                changed += 1
                result[pid] = True
                tag = ("强制刷新" if force else
                       ("模板更新→重建" if tpl_changed and existed else
                        ("新建" if not existed else "原文变化→更新")))
                print(f"  [{i}/{len(fetch_targets)}] {pid} → {tag} source/{pid}.html ({len(snapshot.encode())} B)")
            except Exception as e:
                print(f"  [{i}/{len(fetch_targets)}] {pid} 抓取失败（保留旧档）：{e}")
                result[pid] = False
            time.sleep(0.3)

    ok = sum(1 for v in result.values() if v)
    if changed or tpl_changed:
        if ok == len(pids):
            meta["_template"] = tpl_hash
        save_source_meta(meta)
    print(f"镜像同步完成：{ok}/{len(pids)} 篇就绪，本轮重建 {changed} 篇（历史快照保持不变）")
    return result


def is_ad_item(it):
    """识别推广/广告条目，分两类：
    1) 源站显式 @广告 标记（标记可能在描述开头或末尾；要求 @ 前是开头或空白，
       避免误删『无广告的软件』『广告自动观看器』等正常介绍）；
    2) 早期无标记的推广内容：靠广告话术/跳板域名识别（莆田高仿鞋、低价会员
       倒卖、POS 机拉新、会员代充等），均为商业推广而非工具分享。
    话术规则用组合条件，避免误伤『复刻/高仿界面/找货源』等正常用法。"""
    name = it.get("name") or ""
    desc = it.get("desc") or ""
    text = name + " " + desc
    # 1) 显式 @广告 标记
    pat = re.compile(r"(?:^|\s)@\s*广告")
    if pat.search(name.strip()) or pat.search(desc.strip()):
        return True
    # 2) 无标记的广告话术 / 已知推广跳板域名
    link = it.get("link") or ""
    m = re.match(r"https?://([^/]+)", link)
    domain = m.group(1).lower().lstrip("www.") if m else ""
    if domain in {"sstagweb.cn", "yeix.cn", "t759.cn", "xie.yixuev.com",
                  "oe.do", "ta11.cn", "gpt88.cn"}:
        return True
    if "莆田" in text and any(k in text for k in ("鞋", "潮牌", "货源", "一比一", "耐克", "阿迪")):
        return True
    if any(k in text for k in ("一比一品质", "工厂直供货源", "一手货源")):
        return True
    if ("低价会员" in text and any(k in text for k in ("月月", "集合", "开通"))) or "月卡低至" in text:
        return True
    if ("POS机" in text.upper() and any(k in text for k in ("红包", "返利", "注册", "领取"))) or "代充值" in text:
        return True
    # 3) 无任何文字的裸链接：源站用来放推广跳转位（如 promo.aipyaipy.com），
    #    渲染出来是一个 0×0 的空 <a>，用户看不见也点不到，但屏幕阅读器会读成「链接」，
    #    归档无价值，直接丢弃
    if not name.strip() and not desc.strip():
        return True
    return False


def strip_ads(months):
    """就地清除 @广告 条目，并丢弃清空后的空日期块；重算计数与 date_disp。

    源站偶有空日期（只有 h1 日期标题、下面一条内容都没有），广告条目被过滤后
    也会制造出新的空块。这类块渲染出来是两个相邻的日期标题（间距仅 18px），
    目录里也挂着一个点了没内容的锚点，必须整块丢弃。
    返回 (清除条目数, 清除日期块数)。
    """
    removed = 0
    removed_days = 0
    for m in months:
        days = []
        for d in m.get("days", []):
            items = d.get("items", [])
            kept = [it for it in items if not is_ad_item(it)]
            removed += len(items) - len(kept)
            d["items"] = kept
            if kept:
                days.append(d)
            else:
                removed_days += 1
        m["days"] = days
        m["day_count"] = len(days)
        m["item_count"] = sum(len(d["items"]) for d in days)
        # date_disp 表示「本月最新一天」，首块被丢弃后必须跟着换，
        # 否则首页卡片会显示一个本月根本没有内容的日期
        if days and m.get("year"):
            md = re.match(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", days[0]["date"])
            if md:
                m["date_disp"] = f'{m["year"]} 年 {int(md.group(1)):02d} 月 {int(md.group(2)):02d} 日'
    return removed, removed_days


def esc(s):
    """HTML 转义：属性上下文必须覆盖引号，防止外链数据突破 href。"""
    return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")


def safe_href(u):
    """外链协议白名单：只放行 http/https/mailto 与安全相对形式。"""
    s = (u or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low.startswith(("http://", "https://", "mailto:", "#", "/", "./", "../")):
        return s
    if re.match(r"^[a-z0-9.-]+\.[a-z]{2,}([/:#?]|$)", low):
        return "https://" + s
    return ""


def day_anchor(date_str):
    """把 '12月11日' 映射为稳定锚点 day-1211。

    月页按 YYYY-MM 分文件，同一月内月日唯一，所以 MMDD 足以定位到具体一天。
    相比 day-N 序号，每天往最前面插一条时不会让所有旧链接整体后移一位。
    解析不出来时返回 None，调用方回退到 day-N，保证不产出坏锚点。
    """
    m = re.match(r"\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", date_str or "")
    if not m:
        return None
    return f"day-{int(m.group(1)):02d}{int(m.group(2)):02d}"


def day_anchors(days):
    """按顺序为一个月内的日期块分配唯一稳定锚点，返回与 days 等长的列表。

    优先级：day-MMDD（稳定）> day-{序号}（回退）。同月出现重复日期（抓取端偶发
    「10月5日」出现两次）时，第二个不能再复用 day-1005，否则页面会有两个相同 id、
    搜索结果与目录都只能落到其中一个；此时回退到 day-{i} 保证唯一。
    月页渲染与搜索索引必须共用本函数，否则索引会指向页面上不存在的锚点。
    """
    used = set()
    out = []
    for i, d in enumerate(days):
        a = day_anchor(d.get("date"))
        if not a or a in used:
            a = f"day-{i}"
        n = i
        while a in used:  # 极端兜底：day-{i} 也被占用时继续顺延
            n += 1
            a = f"day-{n}"
        used.add(a)
        out.append(a)
    return out



def asset_ver(*paths):
    """用产物内容指纹生成版本号，解决静态资源更新后的 CDN 缓存问题。"""
    h = hashlib.md5()
    for p in paths:
        if os.path.exists(p):
            with open(p, "rb") as f:
                h.update(f.read())
    return h.hexdigest()[:8]


def build_favicon():
    """用纯标准库生成 64x64 PNG favicon（深底 + 不死鸟火焰），零第三方依赖，CI 可直接重建。"""
    import struct, zlib
    S = 64
    def in_poly(x, y, poly):
        inside = False
        n = len(poly)
        j = n - 1
        for i in range(n):
            xi, yi = poly[i]; xj, yj = poly[j]
            if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
                inside = not inside
            j = i
        return inside
    def rounded(x, y, x0, y0, x1, y1, r):
        if not (x0 <= x < x1 and y0 <= y < y1):
            return False
        cx = x0 + r if x < x0 + r else (x1 - r if x >= x1 - r else x)
        cy = y0 + r if y < y0 + r else (y1 - r if y >= y1 - r else y)
        return (x - cx) ** 2 + (y - cy) ** 2 <= r * r
    outer = [(32, 11), (41, 27), (39, 35), (47, 43), (44, 53), (20, 53), (17, 43), (25, 35), (23, 27)]
    inner = [(32, 27), (36, 38), (34, 49), (30, 49), (28, 38)]
    rows = []
    for y in range(S):
        row = bytearray()
        for x in range(S):
            if rounded(x, y, 4, 4, 60, 60, 13):
                if in_poly(x, y, inner):
                    c = (255, 212, 59)
                elif in_poly(x, y, outer):
                    c = (232, 89, 12)
                else:
                    c = (31, 32, 36)
                row += bytes((c[0], c[1], c[2], 255))
            else:
                row += bytes((0, 0, 0, 0))
        rows.append(bytes(row))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", S, S, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + r for r in rows), 9))
    png += chunk(b"IEND", b"")
    d = os.path.join(DOCS, "assets")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "favicon.png"), "wb") as f:
        f.write(png)


def build_style():
    css = r"""
/* 文字与焦点环统一走 --teal-ink：原来的亮青 #1abc9c 在白底只有 2.4:1，
   够不上 WCAG AA（正文 4.5:1、非文本 3:1），故按主题各给一个加深版（实测 5.5–7.9:1）。
   --on-accent 是压在 ink 上的反白字色，--scrim 是手机抽屉打开时压暗正文的那层 */
:root{--mut:#5f6368;--mut-2:#5f6368;--teal-ink:#097461;--on-accent:#fff;--scrim:rgba(0,0,0,.14);--line:#ececec;--handle:#333;--handle-fg:#fff;--panel:#fafafa;--panel-fg:#333;--surface:#fff;--hover:#f0f0f0}
*{box-sizing:border-box;margin:0;padding:0}
/* 搜索弹层要锁滚动（overflow:hidden），滚动条随之消失、整页会右跳 15px。
   先量出滚动条宽度存进 --sbw，再给正文和右侧浮动按钮补等宽内边距/外边距把位置钉住；
   scrollbar-gutter:stable 在 overflow:hidden 下不保留槽位（实测仍跳 15px），所以走显式补偿 */
body.s-open{padding-right:var(--sbw,0px)}
body.s-open .toolbar,body.s-open .toTop,body.s-open .toc-toggle{margin-right:var(--sbw,0px)}
:focus-visible{outline:2px solid var(--teal-ink);outline-offset:2px}
body{font-family:"Open Sans","PingFang SC","Hiragino Sans GB","Microsoft YaHei","WenQuanYi Micro Hei",Helvetica,Arial,sans-serif;font-size:15px;color:#555;background:#fafafa;line-height:1.8;-webkit-font-smoothing:antialiased}
a{color:inherit;text-decoration:none}
[hidden]{display:none!important}
/* 跳到正文：键盘/读屏用户不必逐个 Tab 穿过工具条和目录。
   收起用 transform 而不是 display:none —— 后者会把链接移出焦点序列，等于白发。
   配色沿用强调色（实测四主题 5.70/7.4/6.05/6.46，均过 AA 正文 4.5） */
.skip{position:fixed;top:10px;left:10px;z-index:300;padding:10px 16px;border-radius:8px;background:var(--teal-ink);color:var(--on-accent);font-size:14px;font-weight:600;line-height:1.4;box-shadow:0 6px 20px rgba(0,0,0,.25);transform:translateY(-240%);transition:transform .18s ease}
.skip:focus{transform:translateY(0)}
/* 跳到正文后焦点落在 <main> 上：整块正文描一圈焦点环既无意义又挡住内容。
   #main 带 tabindex="-1" 只用于程序化聚焦，不是键盘可操作控件，不受 2.4.7 约束 */
.article:focus,.article:focus-visible{outline:none}
/* 主题配色：强调色/按钮/目录把手全部随主题变化（对齐官网 theme-dark 机制） */
body[data-theme="dark"]{--teal-ink:#2ec4b6;--on-accent:#10201e;--scrim:rgba(0,0,0,.34);--mut:#8e8e93;--mut-2:#a8a8a8;--handle:#ccc;--handle-fg:#333;--panel:#343232;--panel-fg:#ddd;--line:#3a3a3c;--surface:#2a2a2c;--hover:#3d3b3b}
body[data-theme="paper"]{--teal-ink:#7a5f14;--handle:#8c7a4f;--handle-fg:#fff;--panel:#faf6ea;--panel-fg:#333;--surface:#fffdf7;--hover:#f2ece0}
body[data-theme="green"]{--teal-ink:#2d6a42;--handle:#4a7c59;--handle-fg:#fff;--panel:#e7efe7;--panel-fg:#333;--surface:#f4f8f4;--hover:#dde8dd}
.top{text-align:center;padding:40px 16px 6px}
.top h1{font-size:20px;font-weight:700;letter-spacing:2px;color:#111}
.top p{color:var(--mut);font-size:13px;margin-top:6px}
.years{display:flex;gap:8px;justify-content:center;flex-wrap:wrap;margin:14px auto 4px}
.ytab{border:1px solid var(--line);background:#fff;color:#555;padding:6px 18px;border-radius:20px;font-size:14px;cursor:pointer;font-weight:500}
.ytab:hover{border-color:#bbb}
.ytab.active{background:#111;color:#fff;border-color:#111}
.list{max-width:960px;margin:14px auto 60px;padding:0 16px;display:flex;flex-direction:column;gap:16px}
.banner{position:relative;display:block;height:210px;border-radius:6px;overflow:hidden;background:linear-gradient(135deg,#3b4652 0%,#232830 55%,#171b20 100%) center/cover no-repeat;color:#fff;box-shadow:0 6px 22px rgba(0,0,0,.10)}
.banner .ov{position:absolute;inset:0;background:linear-gradient(rgba(0,0,0,.45),rgba(0,0,0,.55))}
.banner .inner{position:relative;height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;gap:0;padding:0 20px}
.banner h2{font-size:clamp(19px,6.4vw,25px);font-weight:400;line-height:1.15;letter-spacing:0;margin-bottom:12px;text-align:center;text-shadow:0 2px 10px rgba(0,0,0,.35)}
.banner .sub{font-size:13px;color:#e9e9e9;letter-spacing:1px;line-height:1.15}
.banner:hover .ov{background:linear-gradient(rgba(0,0,0,.35),rgba(0,0,0,.45))}
@media(min-width:720px){.list{display:grid;grid-template-columns:1fr 1fr;gap:18px}.banner{height:190px}.banner h2{font-size:25px}}
/* 月份页排版对齐官网 .post-title / .post-meta / .post-content 计算样式 */
.article{max-width:760px;margin:0 auto;padding:46px 22px 90px;background:#fff;min-height:100vh;zoom:var(--fs,1);font-family:var(--fam);overflow-wrap:break-word}
.article .back{display:inline-block;color:var(--mut);font-size:13px;padding:2px 0;margin-bottom:22px}
.article h1.pt{font-size:clamp(24px,8vw,32px);font-weight:300;text-align:center;letter-spacing:0;color:#333;line-height:1.15;margin-bottom:15px}
.article .date{text-align:center;color:#555;font-size:14px;line-height:1.15;margin:0 0 20px}
.article .date .dot{color:#c9c9c9;margin:0 6px}
.article .date .tag{color:var(--teal-ink);font-weight:500}
.article .intro{color:#202020;font-size:15px;line-height:27px;letter-spacing:.208px;text-align:justify;margin:0 0 20px}
.article .intro a{color:var(--teal-ink);font-weight:500}
.article .about{color:#202020;font-weight:700;font-size:15px;line-height:27px;letter-spacing:.208px;margin:0 0 20px}
.article h2.day{font-size:27px;font-weight:700;line-height:1.2;color:#202020;letter-spacing:.208px;margin:18px 0;padding-bottom:4.8px;scroll-margin-top:calc(64px / var(--fs,1))}
/* 旧版 day-N 收藏链接落在这个空 span 上，给它同样的吸顶栏偏移，别让日期标题被遮住 */
.article h2.day .day-legacy{scroll-margin-top:calc(70px / var(--fs,1))}
.article .item{margin:0 0 20px}
.article .item .nm{color:var(--teal-ink);font-size:15px;font-weight:500;line-height:27px}
.article .item .nm:hover{text-decoration:underline}
.article .item .nm.is-mirror::after{content:"站内镜像";display:inline-block;margin-left:8px;padding:1px 7px;font-size:11px;font-weight:400;line-height:18px;color:var(--teal-ink);border:1px solid currentColor;border-radius:10px;vertical-align:1px;opacity:.65}
.article .item.is-removed .nm{opacity:.6}
.article .item.is-removed .ds{opacity:.6}
.article .item .rm-tag{display:inline-block;margin-left:8px;padding:1px 7px;font-size:11px;font-weight:400;line-height:18px;color:var(--mut-2);border:1px solid currentColor;border-radius:10px;vertical-align:1px;opacity:.75}
.article .item .ds{color:#202020;font-size:15px;line-height:27px;letter-spacing:.208px;margin-top:0}
.foot{max-width:760px;margin:0 auto;color:var(--mut);font-size:12px;text-align:center;padding:0 20px 40px}
/* 上下月导航：正文末尾卡片，深/浅主题与移动端均用主题变量 */
.month-nav{display:flex;gap:12px;justify-content:space-between;margin:34px 0 8px;padding-top:18px;border-top:1px solid var(--line)}
.month-nav a{flex:1 1 0;min-width:0;padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--teal-ink);text-decoration:none;font-size:14px;line-height:1.5}
.month-nav a:hover{background:var(--hover);text-decoration:none}
.month-nav a.mn-next{text-align:right}
.month-nav a .mn-label{display:block;color:var(--mut-2);font-size:12px;margin-bottom:2px}
.month-nav .mn-empty{visibility:hidden}
@media(max-width:600px){.month-nav{flex-direction:column}.month-nav a.mn-next{text-align:left}}
/* 中等宽度(981–1240)：右侧固定目录会撞居中正文，收窄正文栏留出约 40px 间距 */
@media(min-width:981px) and (max-width:1240px){
  /* 目录固定占右侧 210px，正文再收窄 230px 才能留出约 40px 间距（原先 420px 只剩 13–20px） */
  .article,.foot{max-width:calc(100% - 460px)}
}
/* 锚点落点补偿：h2.day 的 scroll-margin-top 会被父级 zoom(--fs) 一起放大/缩小，
   而工具条是 position:fixed 不跟着缩放 —— 直接写死 64px 的话，字号 80% 时标题会落到
   51px 处、被高 54px 的工具条压住 3px；160% 时又空出 40px。除以 --fs 后视觉间隙恒定 10px。 */
/* ===== 阅读工具条 ===== */
.toolbar{position:fixed;top:16px;right:22px;display:flex;gap:10px;z-index:80}
.tbtn{width:38px;height:38px;border-radius:50%;background:#fff;border:1px solid var(--line);box-shadow:0 2px 10px rgba(0,0,0,.08);display:flex;align-items:center;justify-content:center;cursor:pointer;color:var(--teal-ink)}
.tbtn:hover{background:var(--teal-ink);color:var(--on-accent);border-color:var(--teal-ink)}
.rpanel{position:fixed;top:62px;right:22px;width:262px;background:#2b2b2d;color:#eee;border-radius:12px;padding:16px 18px;box-shadow:0 12px 40px rgba(0,0,0,.35);z-index:90;display:none}
.rpanel.show{display:block}
.rpanel .fnt{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}
.rpanel .fnt button{background:none;border:0;color:inherit;font:inherit;cursor:pointer;user-select:none;padding:8px 14px;min-width:44px;text-align:center;font-size:16px;border-radius:8px}
.rpanel .fnt button:first-child{font-size:13px}
/* 设置面板恒为深色底，全局焦点环用的 --teal-ink 在这里对比度不足，单独提高亮度 */
.rpanel :focus-visible{outline-color:#5fd6c3}
.rpanel .fnt span{font-size:13px;color:#bbb}
.rpanel .sw{display:flex;gap:16px;justify-content:center;margin:6px 0 16px}
.swatch{width:32px;height:32px;border-radius:50%;cursor:pointer;border:2px solid transparent;box-shadow:inset 0 0 0 1px rgba(0,0,0,.12)}
.swatch.on{border-color:#ffd43b}
button.swatch{padding:0;font-size:0}
.rpanel .fam{display:flex;gap:10px}
.fam button{flex:1;padding:8px;border-radius:8px;border:0;background:#3a3a3c;color:#ddd;cursor:pointer;font-size:14px}
.fam button.on{background:#ffd43b;color:#222;font-weight:700}
/* 主题配色 */
body[data-theme="dark"]{background:#1c1c1e}
body[data-theme="dark"] .article{background:#1c1c1e}
body[data-theme="dark"] .article h1.pt{color:#f0f0f0}
body[data-theme="dark"] .article .intro,body[data-theme="dark"] .article .item .ds{color:#c8c8c8}
body[data-theme="dark"] .article .about,body[data-theme="dark"] .article h2.day{color:#fff}
body[data-theme="dark"] .article .date{color:#aaa}
body[data-theme="dark"] .article .back{color:#aaa}
/* 首页（.top/.years）此前缺暗色覆盖：h1 #111 落在 #1c1c1e 上对比度仅 1.1，等于看不见 */
body[data-theme="dark"] .top h1{color:#f0f0f0}
body[data-theme="dark"] .ytab{background:transparent;color:#c8c8c8;border-color:#3a3a3c}
body[data-theme="dark"] .ytab:hover{border-color:#666}
body[data-theme="dark"] .ytab.active{background:#f0f0f0;color:#1c1c1e;border-color:#f0f0f0}
body[data-theme="dark"] .toc .toc-title{color:#eee}
body[data-theme="dark"] .toc a{color:#999}
body[data-theme="dark"] .tbtn{background:#2a2a2c;border-color:#3a3a3c;color:var(--teal-ink)}
body[data-theme="paper"]{background:#faf6ea}
body[data-theme="paper"] .article{background:#faf6ea}
body[data-theme="green"]{background:#e7efe7}
body[data-theme="green"] .article{background:#e7efe7}
/* 文章目录 */
.toc{position:fixed;top:92px;right:18px;width:172px;max-height:72vh;overflow:auto;z-index:40}
/* 目录面板会被程序化聚焦（键盘/读屏入口），但它是滚动容器不是控件：
   整块 2px 外框在手机上表现为一条贯穿全高的青线，故只保留内部链接的焦点环 */
.toc:focus,.toc:focus-visible{outline:none}
.toc .toc-title{font-size:16px;font-weight:800;margin-bottom:10px;color:#1a1a1a}
/* 目录未选中项 13px：原来 #999 在浅色底只有 2.4–2.7，暗色 4.5 徘徊，读起来发飘 */
.toc a{display:block;color:#666;font-size:13px;padding:5px 0 5px 12px;border-left:2px solid transparent;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.toc a:hover,.toc a.on{color:var(--teal-ink);border-left-color:var(--teal-ink)}
.toc-toggle{position:fixed;top:44%;right:192px;width:40px;height:40px;border-radius:50%;background:#fff;color:var(--teal-ink);border:1px solid var(--line);display:flex;align-items:center;justify-content:center;cursor:pointer;z-index:55;font-size:16px;box-shadow:0 4px 16px rgba(0,0,0,.12)}
button.toc-toggle{padding:0;font-family:inherit;line-height:1}
.toc-toggle:hover{background:var(--teal-ink);color:var(--on-accent);border-color:var(--teal-ink)}
.toc.hide{display:none}
.toc.hide ~ .toc-toggle{right:16px}
.toTop{position:fixed;right:24px;bottom:28px;width:44px;height:44px;border-radius:50%;background:#fff;color:var(--teal-ink);border:1px solid var(--line);display:none;align-items:center;justify-content:center;cursor:pointer;z-index:55;box-shadow:0 6px 20px rgba(0,0,0,.15);font-size:18px}
button.toTop{padding:0;font-family:inherit;line-height:1}
.toTop.show{display:flex}
.toTop:hover{background:var(--teal-ink);color:var(--on-accent);border-color:var(--teal-ink)}
body[data-theme="dark"] .toc-toggle,body[data-theme="dark"] .toTop{background:#2d2d2f;color:var(--teal-ink);border-color:#3d3d3f}
body[data-theme="dark"] .toc-toggle:hover,body[data-theme="dark"] .toTop:hover{background:var(--teal-ink);color:var(--on-accent)}
body[data-theme="dark"] .toc-toggle,body[data-theme="dark"] .toTop{box-shadow:0 6px 20px rgba(0,0,0,.3)}
body[data-theme="dark"] .toc a{color:#a8a8a8}
body[data-theme="dark"] .toc a.on{color:var(--teal-ink)}
/* 滚动时浮层按钮滑出隐藏，停住后滑回（对齐官网 Headroom hide/show） */
.toolbar,.toc-toggle,.toTop{transition:transform .3s ease,opacity .3s ease,background .2s ease,color .2s ease,border-color .2s ease}
body.scrolling .toolbar,body.scrolling .toTop{transform:translateX(80px);opacity:0;pointer-events:none}
body.scrolling .toc-toggle{transform:translateX(90px);opacity:0;pointer-events:none}
body.nav-open.scrolling .toc-toggle{transform:none;opacity:1;pointer-events:auto}
/* 搜索弹层 */
.smodal{position:fixed;inset:0;background:rgba(0,0,0,.35);display:none;z-index:200;justify-content:center;align-items:flex-start;touch-action:none;overscroll-behavior:contain}
.smodal.show{display:flex}
.sbox{margin-top:12vh;width:min(620px,92vw);background:var(--panel);color:var(--panel-fg);border:1px solid var(--line);border-radius:12px;padding:16px;box-shadow:0 20px 60px rgba(0,0,0,.3)}
.sbox input{width:100%;padding:12px 14px;font-size:16px;background:var(--surface);color:inherit;border:1px solid var(--line);border-radius:8px;outline:none;transition:border-color .15s ease,box-shadow .15s ease}
.sbox input::placeholder{color:var(--mut-2);opacity:1}
/* outline:none 之后必须有替代焦点指示，否则键盘用户看不到焦点在哪 */
.sbox input:focus{border-color:var(--teal-ink);box-shadow:0 0 0 3px rgba(10,143,120,.18)}
.sres{margin-top:10px;max-height:56vh;overflow:auto;touch-action:pan-y}
.sres a{display:block;padding:9px 6px;border-bottom:1px solid var(--line);color:var(--panel-fg);font-size:14px;line-height:1.55;overflow-wrap:break-word}
.sres a:hover{background:var(--hover)}
.sres a .m{color:var(--mut-2);font-size:12px}
.smore{color:var(--mut-2);font-size:12px;padding:10px 6px;text-align:center}
/* 加载中/无结果/索引加载失败：原来用内联 style 写死 #999 与 #c00，浅色下 #999 只有 2.9:1、
   深色下 #c00 只有 2.3:1，都读不清。改成类名，颜色随主题走。 */
.smsg{color:var(--mut-2);padding:8px 4px}
.serr{color:#b3261e;padding:8px 4px}
/* --mut-2 是「浅色卡片底上的次级文字」专用色：--mut(#8e8e93) 在深色的 #343232 弹层底、
   #2a2a2c 导航卡底上只有 3.9 / 4.39，达不到 12px 文字所需的 4.5:1。
   深色主题把 --mut-2 提到 #a8a8a8（5.24 / 6.03:1），浅色主题与 --mut 同值、视觉不变。 */
body[data-theme="dark"] .serr{color:#ff8a80}
body[data-theme="dark"] .smodal{background:rgba(0,0,0,.55)}
/* 移动端目录：右侧滑入（对齐官网手机版，本站无导航菜单，故不设导航按钮） */
/* 抽屉左侧的正文原先没有任何遮罩，和面板一样抢眼：补一层极淡 scrim 把注意力收进面板。
   用 opacity+visibility 而不是 display，才能淡入淡出；visibility:hidden 同时保证桌面端不拦截点击 */
.toc-mask{position:fixed;inset:0;background:var(--scrim);z-index:95;opacity:0;visibility:hidden;transition:opacity .22s ease,visibility 0s .22s}
.toc-mask.show{opacity:1;visibility:visible;transition:opacity .22s ease,visibility 0s}
@media(max-width:980px){
  .toTop{display:none}
  .article{padding-top:46px}
  /* 触屏尺寸：38px 圆钮、30px 高的年份胶囊都偏小，且 390px 下 6 个胶囊会折成 5+1 */
  .toolbar{top:14px;right:16px;gap:8px}
  .tbtn{width:42px;height:42px}
  .years{gap:6px}
  .ytab{padding:8px 12px;font-size:13px;min-height:40px}
  /* 目录面板从右侧滑入，左侧留出约 110px 原文可见；面板/文字色随主题变化 */
  .toc{top:0;left:auto;right:0;bottom:0;width:calc(100% - 110px);max-width:none;height:100%;height:100dvh;max-height:none;padding:46px 24px 30px 56px;background:var(--panel);z-index:100;transform:translateX(100%);transition:transform .22s ease,visibility 0s .22s;visibility:hidden;box-shadow:-2px 0 16px rgba(0,0,0,.06);border-radius:0}
  /* 展开时可见性立即生效（不延迟），收起时延迟到滑出动画结束，兼顾动画与可聚焦性 */
  .toc.show{transform:translateX(0);visibility:visible;transition:transform .22s ease,visibility 0s}
  /* 抽屉占满整屏，打开时把 body 钉在原地：仅 overflow:hidden 在 iOS 上挡不住手势滚动，
     手指在抽屉里滑动会滚动链到正文，关掉后面板位置已跑偏 */
  body.nav-open{position:fixed;left:0;right:0;width:100%;top:calc(-1 * var(--toc-lock,0px));overflow:hidden}
  .toc .toc-title{font-size:26px;font-weight:800;margin-bottom:30px;color:var(--panel-fg)}
  .toc a{font-size:15px;line-height:27px;padding:10px 0;border-left:0;color:#555}
  .toc a:hover,.toc a.on{color:#555;border-left-color:transparent}
  /* 圆形箭头把手：收起时贴右缘呈半圆（整体留在视口内，保证 44px 可点宽度），展开时移到面板左边缘 */
  .toc-toggle{display:flex;position:fixed;top:44%;right:0;left:auto;width:44px;height:44px;border-radius:50% 0 0 50%;background:var(--handle);color:var(--handle-fg);border:0;font-size:0;z-index:105;box-shadow:0 4px 16px rgba(0,0,0,.22)}
  .toc-toggle::before{content:'‹';font-size:22px;line-height:1}
  .toc-toggle:hover{background:var(--teal-ink);color:var(--on-accent)}
  body.nav-open .toc-toggle{right:auto;left:88px;border-radius:50%;background:var(--panel);color:var(--panel-fg);box-shadow:0 4px 16px rgba(0,0,0,.15)}
  body.nav-open .toc-toggle::before{content:'›'}
  body.nav-open .toc-toggle:hover{background:var(--teal-ink);color:var(--on-accent)}
  /* 暗色主题在手机端沿用主题变量，覆盖桌面段固定色 */
  body[data-theme="dark"] .toc{background:var(--panel)}
  body[data-theme="dark"] .toc .toc-title{color:var(--panel-fg)}
  body[data-theme="dark"] .toc a,body[data-theme="dark"] .toc a:hover,body[data-theme="dark"] .toc a.on{color:#aaa}
  body[data-theme="dark"] .toc-toggle{background:var(--handle);color:var(--handle-fg)}
  body[data-theme="dark"].nav-open .toc-toggle{background:var(--panel);color:var(--panel-fg)}
  body[data-theme="dark"] .toc-toggle:hover,body[data-theme="dark"].nav-open .toc-toggle:hover{background:var(--teal-ink);color:var(--on-accent)}
}
@media(max-width:340px){.ytab{padding:7px 9px;font-size:12px}}
/* 打印：固定工具条 / 目录 / 回顶 / 遮罩都是屏幕上的辅助控件，打印时必须全部拿掉，
   否则它们会以 position:fixed 直接盖在正文上；阅读字号缩放（zoom）也不该带进纸面，
   160% 时正文只有 349px 宽，排出来是一条窄缝。 */
@media print{
  .toolbar,.toc,.toc-toggle,.toc-mask,.toTop,.rpanel,.smodal,.skip,.month-nav{display:none!important}
  .article{zoom:1!important;max-width:none;min-height:0;padding:0!important;border:0;box-shadow:none;background:#fff!important}
  /* 页边距统一加在 main 上：月页正文与首页列表共用，且不依赖打印对话框里的「页边距」设置
     （用户常选「无边距」，那样 0 内边距会让首尾字落进打印机非可打印区） */
  main#main{padding:0 8mm!important}
  /* 打印统一走浅色：浏览器默认「不印背景图形」，若只把 body 刷白、不重置文字色，
     深色/护眼绿主题就会变成白纸白字（浅色文字落在白纸上，几乎不可读）。
     这里显式压掉各主题的正文配色，保证任何主题打印出来都是深字浅底。 */
  body,body[data-theme]{background:#fff!important;color:#1a1a1a!important}
  .article h1.pt,.article h2.day,.article .about{color:#111!important}
  .article .intro,.article .item .ds{color:#1a1a1a!important}
  .article .date,.article .back{color:#444!important}
  .article .item .nm,.article .date .tag{color:#0b6b60!important}
  /* 首页：标题与年份页签同样按浅色重排 */
  .top h1,.top p{color:#111!important}
  .ytab{background:#fff!important;color:#111!important;border-color:#ccc!important}
  .ytab.active{background:#f0f0f0!important;color:#111!important;border-color:#999!important}
  /* 首页月份卡片是「深色渐变底 + 白字」，不印背景时会整块消失（浅色主题也会）。
     打印时降级为「标题 + 日期」的纯文本条目，去掉背景图/阴影/固定高度。 */
  .banner,.banner .ov{background:none!important;box-shadow:none!important}
  .banner{height:auto!important;min-height:0!important;border-bottom:1px solid #ddd;border-radius:0;color:#111!important;padding:6px 0;break-inside:avoid}
  .banner .inner{height:auto!important;align-items:flex-start;justify-content:flex-start;text-align:left;padding:0}
  .banner h2{color:#111!important;text-shadow:none!important;font-size:15px!important;line-height:1.35;margin:0 0 2px;text-align:left}
  .banner .sub{color:#555!important;font-size:12px!important}
  .list{grid-template-columns:1fr!important;gap:0!important}
  .article h2.day{scroll-margin-top:0;break-after:avoid-page}
  .item{break-inside:avoid}
  a{color:inherit}
  .foot{margin:18px 0 0;padding:0;border-top:1px solid #ddd;color:#555!important}
}
/* 尊重系统「减少动态效果」：滑入、滚动隐藏、平滑滚动一律降级为瞬变 */
@media (prefers-reduced-motion: reduce){
  *,*::before,*::after{animation-duration:.001ms!important;animation-iteration-count:1!important;transition-duration:.001ms!important;transition-delay:0s!important;scroll-behavior:auto!important}
}
"""
    open(os.path.join(DOCS, "assets", "style.css"), "w", encoding="utf-8", newline="\n").write(css)


def build_404(ver):
    """缺失路径返回真正的 404（Cloudflare Pages 默认拿 index.html 兜底，会变成 200 软 404）。
    404 页可能在任何层级被命中，资源一律用绝对路径。"""
    html = (
        '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="UTF-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<meta name="robots" content="noindex">\n'
        '<link rel="icon" type="image/png" href="/assets/favicon.png">\n'
        '<title>页面不存在 · 不死鸟 · 每日分享</title>\n'
        + THEME_COLOR_META +
        '<meta name="description" content="页面不存在或链接已失效。可返回不死鸟 · 每日分享首页，按年份浏览 2021 年至今的全部往期内容。">\n'
        # 404 是 noindex，但链接仍可能被贴进聊天工具生成预览卡片；补齐 og 结构
        # 免得只有图、没有标题与地址。og:url 用 /404（Pages 的 200 友好地址）。
        '<meta property="og:site_name" content="不死鸟 · 每日分享">\n'
        '<meta property="og:type" content="website">\n'
        '<meta property="og:title" content="页面不存在 · 不死鸟 · 每日分享">\n'
        '<meta property="og:description" content="页面不存在或链接已失效。可返回首页按年份浏览全部往期内容。">\n'
        f'<meta property="og:url" content="{SITE_URL}/404">\n'
        '<meta property="og:locale" content="zh_CN">\n'
        f'<meta property="og:image" content="{SITE_URL}/assets/og-default.png">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
        f'<link rel="stylesheet" href="/assets/style.css?v={ver}">\n'
        '</head><body data-theme="light">\n'
        + THEME_BOOTSTRAP +
        '<a class="skip" href="#main">跳到正文</a>\n'
        '<main class="article" id="main" tabindex="-1">\n'
        '<h1 class="pt">页面不存在</h1>\n'
        '<p class="intro">你访问的页面可能已被移除，或链接有误。</p>\n'
        '<p class="intro"><a class="nm" href="/index.html">← 返回首页</a></p>\n'
        '</main>\n'
        '</body></html>'
    )
    open(os.path.join(DOCS, "404.html"), "w", encoding="utf-8", newline="\n").write(html)


def build_sitemap(months):
    """生成 sitemap.xml：首页 + 每个月份页。

    只列到「月页」层级，不列 #day-MMDD 锚点 —— 搜索引擎会忽略 URL 里的 fragment，
    列了也收录不到，还会把 sitemap 撑到 4000+ 条无意义 URL。lastmod 用文章真实的
    updated（内容变更时间），不是构建时间，避免每天无内容变化却误导搜索引擎重抓。
    """
    def w3c(updated, date_disp):
        """把 updated 归一到 W3C Datetime；缺失时退回 date_disp 的日期。"""
        u = (updated or "").strip()
        # 形如 2026-12-11T09:52:24+08:00 —— 已是合法 W3C，原样返回
        if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$", u):
            return u
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", u)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        d = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", date_disp or "")
        if d:
            return f"{int(d.group(1)):04d}-{int(d.group(2)):02d}-{int(d.group(3)):02d}"
        return None

    urls = []  # (loc, lastmod, changefreq, priority)
    # 首页 lastmod 取所有月份里最新的 updated
    newest = max((w3c(m.get("updated"), m.get("date_disp")) or "") for m in months)
    urls.append((SITE_URL + "/", newest or None, "daily", "1.0"))
    for m in months:
        ym = f'{m["year"]}-{m["month"]:02d}'
        # 用无 .html 的规范形式：Cloudflare Pages 会把 /x.html 308 跳到 /x，
        # sitemap 必须列最终 200 的 URL，否则 Search Console 报「已重定向」。
        urls.append((f"{SITE_URL}/month/{ym}",
                     w3c(m.get("updated"), m.get("date_disp")), "monthly", "0.8"))

    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, lastmod, freq, prio in urls:
        lines.append("  <url>")
        lines.append(f"    <loc>{esc(loc)}</loc>")
        if lastmod:
            lines.append(f"    <lastmod>{esc(lastmod)}</lastmod>")
        lines.append(f"    <changefreq>{freq}</changefreq>")
        lines.append(f"    <priority>{prio}</priority>")
        lines.append("  </url>")
    lines.append("</urlset>")
    xml = "\n".join(lines) + "\n"
    open(os.path.join(DOCS, "sitemap.xml"), "w", encoding="utf-8", newline="\n").write(xml)
    return len(urls)


def build_robots():
    """生成 robots.txt：保留 Cloudflare content-signals 原文，仅追加 Sitemap 指令。"""
    body = ROBOTS_CONTENT_SIGNALS + "\n\nSitemap: " + SITE_URL + "/sitemap.xml\n"
    open(os.path.join(DOCS, "robots.txt"), "w", encoding="utf-8", newline="\n").write(body)


def build_headers(ver):
    """生成 Cloudflare Pages 的 _headers 缓存策略。

    核心矛盾：带 ?v=<md5> 的资源内容变了 URL 也变，可放心 immutable 长缓存；
    但 HTML 每天可能补当天内容、URL 不变，必须短缓存 + 重新校验，否则 CDN 会把旧页
    缓存住、用户看不到当天新增。封面按月份文件名固定（assets/covers/YYYY-MM.jpg），
    源站改封面后文件名不变，所以只给中等缓存，不能 immutable。

    两个 Cloudflare Pages 的实际行为（已线上验证，与直觉不同）：
    ① 多条 path 「共用」一个 header 块只有最后一条生效，所以每个路径必须独立成块；
    ② 同一 header 在 /* 与具体路径同时出现时是「逗号拼接」而非覆盖，会产生
       `max-age=0, ..., max-age=31536000` 这种非法双 max-age —— 因此 /* 绝不设
       Cache-Control，只放安全头，缓存全部按具体路径分别声明。
    """
    lines = [
        "# 安全响应头（全站）：注意不要在这里写 Cache-Control，否则会和下面的具体路径",
        "# 规则拼接成非法的双 max-age",
        "/*",
        "  X-Content-Type-Options: nosniff",
        "  Referrer-Policy: strict-origin-when-cross-origin",
        # 禁止被 iframe 嵌套：防点击劫持。CSP 的 frame-ancestors 是现代等价物，
        # X-Frame-Options 兼容老浏览器，两者都给。
        "  X-Frame-Options: DENY",
        "  Permissions-Policy: geolocation=(), microphone=(), camera=(), payment=(), usb=()",
        # CSP：本站大量使用内联 <script>（主题/字号引导）与内联 <style>/style 属性，
        # 无法去掉 'unsafe-inline'；但把「外部资源一律禁止、插件/表单/base 劫持禁止、
        # 只能自我嵌入」锁死，仍能挡住外域脚本注入与点击劫持这类主攻击面。
        # 图片允许 https 外链：镜像子页正文里保留了源站的外链图片（如美团图床截图，37 篇），
        # 只放 'self' data: 会让这些图片全部被 CSP 拦成裂图；img-src 放开 https 不影响脚本执行面。
        # frame-src/media-src 仅用于少数带 B 站播放器/视频的原文快照（被 default-src 'self' 拦掉原本播放不了）。
        # font-src 放开 https：源站 CSS 的 @font-face 指向 npm.webcache.cn（Open Sans），
        # 只放 'self' 时 140 篇子页每次打开都报 CSP 拦截错误且字体回退系统字体；放开后实测每页仅 2 个字体请求。
        "  Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; media-src https:; frame-src https://player.bilibili.com; font-src 'self' https:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'; upgrade-insecure-requests",
        "",
        "# HTML 页面：短缓存 + 每次回源校验，保证每日新增当天可见",
        "/",
        "  Cache-Control: public, max-age=0, must-revalidate",
        "/index.html",
        "  Cache-Control: public, max-age=0, must-revalidate",
        "/month/*",
        "  Cache-Control: public, max-age=0, must-revalidate",
        "/source/*",
        "  Cache-Control: public, max-age=0, must-revalidate",
        "/404.html",
        "  Cache-Control: public, max-age=0, must-revalidate",
        "",
        f"# 带 ?v={ver} 指纹的静态资源：内容变则 URL 变，可长缓存（每路径独立成块）",
        "/assets/style.css",
        "  Cache-Control: public, max-age=31536000, immutable",
        "/assets/app.js",
        "  Cache-Control: public, max-age=31536000, immutable",
        "/data/index.js",
        "  Cache-Control: public, max-age=31536000, immutable",
        "",
        "# 封面/图标：文件名固定但可能被源站替换，中等缓存",
        "/assets/covers/*",
        "  Cache-Control: public, max-age=86400",
        "/assets/favicon.png",
        "  Cache-Control: public, max-age=86400",
        "",
        "# 站点地图/robots：短缓存，避免改了不生效",
        "/sitemap.xml",
        "  Cache-Control: public, max-age=3600",
        "/robots.txt",
        "  Cache-Control: public, max-age=3600",
    ]
    open(os.path.join(DOCS, "_headers"), "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")


def seo_meta(canonical_url, title, description, image_rel=None, otype="website"):
    """生成 canonical + Open Graph + Twitter Card 元信息。

    canonical 用绝对 URL，避免 http/https、带/不带尾斜杠被当成不同页面；og:image 用
    绝对 URL（社交平台不会相对本站根解析）。image_rel 是相对 DOCS 的路径，如
    assets/covers/2026-12.jpg。调用方没给封面（该月源站无配图）时回退到站点默认图，
    保证每页都有 og:image —— 缺图会让分享卡片退化成无预览的纯文字链接。
    """
    if not image_rel:
        image_rel = "assets/og-default.png"
    out = [f'<link rel="canonical" href="{esc(canonical_url)}">',
           '<meta property="og:site_name" content="不死鸟 · 每日分享">',
           f'<meta property="og:type" content="{otype}">',
           f'<meta property="og:title" content="{esc(title)}">',
           f'<meta property="og:description" content="{esc(description)}">',
           f'<meta property="og:url" content="{esc(canonical_url)}">',
           '<meta property="og:locale" content="zh_CN">']
    if image_rel:
        out.append(f'<meta property="og:image" content="{esc(SITE_URL + "/" + image_rel.lstrip("/"))}">')
    out.append('<meta name="twitter:card" content="' + ("summary_large_image" if image_rel else "summary") + '">')
    return "\n".join(out) + "\n"


def build_index(months, ver):
    by_year = {}
    for m in months:
        by_year.setdefault(m["year"], []).append(m)
    years = sorted(by_year.keys(), reverse=True) or [0]

    tabs, secs = [], []
    for i, y in enumerate(years):
        sel = "true" if i == 0 else "false"
        tab_index = "0" if i == 0 else "-1"
        active = " active" if i == 0 else ""
        tabs.append(
            f'<button class="ytab{active}" type="button" role="tab" id="tab-{y}" '
            f'aria-controls="year-{y}" aria-selected="{sel}" tabindex="{tab_index}" data-y="{y}">{y}</button>'
        )
        ms = sorted(by_year.get(y, []), key=lambda x: x["month"], reverse=True)
        cards = []
        for m in ms:
            cov = m.get("cover_local")
            if cov and i == 0:
                style = f' style="background-image:linear-gradient(rgba(0,0,0,.45),rgba(0,0,0,.55)),url(\'{esc(cov)}\')"'
                data_bg = ""
            elif cov:
                style = ""
                data_bg = f' data-bg="{esc(cov)}"'
            else:
                style = data_bg = ""
            sub = (m["date_disp"] + " · 每日分享") if m["date_disp"] else "每日分享"
            cards.append(
                f'<a class="banner" href="month/{m["year"]}-{m["month"]:02d}.html"{style}{data_bg}>'
                f'<div class="ov"></div><div class="inner"><h2>{esc(m["title"])}</h2>'
                f'<div class="sub">{esc(sub)}</div></div></a>'
            )
        joined = "".join(cards)
        hidden = "" if i == 0 else " hidden"
        secs.append(
            f'<div class="list year-sec" id="year-{y}" role="tabpanel" aria-labelledby="tab-{y}" '
            f'data-year="{y}"{hidden}>{joined}</div>'
        )

    total = sum(len(v) for v in by_year.values())
    if len(years) == 1:
        sub = f"收录 {years[0]} 年 · 共 {total} 个月"
    else:
        sub = f"收录 {min(years)}–{max(years)} 年 · 共 {total} 个月"

    tabs_html = "".join(tabs)
    secs_html = "".join(secs)
    home_js = r"""(function(){
  var tabs=document.querySelectorAll('.ytab');
  var secs=document.querySelectorAll('.year-sec');
  function show(y,noUrl){
    tabs.forEach(function(t){
      var on=t.getAttribute('data-y')===y;
      t.classList.toggle('active',on);
      t.setAttribute('aria-selected',on?'true':'false');
      t.setAttribute('tabindex',on?'0':'-1');
    });
    secs.forEach(function(s){
      var on=s.getAttribute('data-year')===y;
      s.hidden=!on;
      if(!on)return;
      var cs=s.querySelectorAll('.banner[data-bg]');
      for(var i=0;i<cs.length;i++){
        var c=cs[i];
        c.style.backgroundImage="linear-gradient(rgba(0,0,0,.45),rgba(0,0,0,.55)),url('"+c.getAttribute('data-bg')+"')";
        c.removeAttribute('data-bg');
      }
    });
    /* 把当前年份写进地址栏（replaceState 不新增历史条目）：
       否则从月页后退回来会滚在 600px 处、面板却复位到最近一年，看到的完全是另一年的卡片 */
    if(!noUrl&&window.history&&history.replaceState){
      try{history.replaceState(null,'','#y'+y);}catch(e){}
    }
  }
  function hasYear(y){
    for(var i=0;i<tabs.length;i++){if(tabs[i].getAttribute('data-y')===y)return true;}
    return false;
  }
  function fromHash(){
    var m=/^#y(\d{4})$/.exec(location.hash||'');
    return (m&&hasYear(m[1]))?m[1]:null;
  }
  tabs.forEach(function(t,i){
    t.addEventListener('click',function(){show(t.getAttribute('data-y'));});
    t.addEventListener('keydown',function(e){
      if(e.key!=='ArrowRight'&&e.key!=='ArrowLeft'&&e.key!=='Home'&&e.key!=='End')return;
      e.preventDefault();
      var ni=e.key==='Home'?0:e.key==='End'?tabs.length-1
        :(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
      tabs[ni].focus();show(tabs[ni].getAttribute('data-y'));
    });
  });
  /* 首屏按 URL 还原；前进/后退或手改 hash 时同步（noUrl 避免把 hash 再写一遍） */
  var y0=fromHash();
  if(y0)show(y0,true);
  window.addEventListener('hashchange',function(){
    var y=fromHash();
    if(y)show(y,true);
  });
})();"""
    html = (
        '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="UTF-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<link rel="icon" type="image/png" href="assets/favicon.png">\n'
        '<title>不死鸟 · 每日分享</title>\n'
        f'<meta name="description" content="{esc(sub)}，每日更新优质资源与工具分享，可按年份浏览全部内容。">\n'
        + THEME_COLOR_META
        + seo_meta(SITE_URL + "/", "不死鸟 · 每日分享",
                   f"{sub}，每日更新优质资源与工具分享，可按年份浏览全部内容。") +
        f'<link rel="stylesheet" href="assets/style.css?v={ver}">\n'
        # 无 JS 兜底：其余年份区块带 hidden，脚本不可用时 54/66 张卡片不可达；
        # 同时隐藏失效的年份 tab（点了没反应），让全部月份直接铺开
        '<noscript><style>.years{display:none}'
        '.year-sec[hidden]{display:flex!important}'
        '@media(min-width:720px){.year-sec[hidden]{display:grid!important}}</style></noscript>\n'
        '</head><body>\n'
        + THEME_BOOTSTRAP +
        '<a class="skip" href="#main">跳到正文</a>\n'
        # 语义地标：.top 是页头（banner），年份标签+卡片列表是正文（main）。
        # 原来全是 div，读屏用户拿不到「页头/正文」的分区信息，也没有跳转锚点。
        f'<header class="top"><h1>不死鸟 · 每日分享</h1><p>{sub}</p></header>\n'
        '<main id="main" tabindex="-1">\n'
        f'<div class="years" role="tablist" aria-label="选择年份">{tabs_html}</div>\n'
        f'{secs_html}\n'
        '</main>\n'
        f'<script>window.ASSET_VER="{ver}";</script>\n'
        f'<script>\n{home_js}\n</script>\n'
        '</body></html>'
    )
    open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8", newline="\n").write(html)


def build_month(m, ver, neighbors=None):
    """neighbors: {'newer': (year, month) 或 None, 'older': (year, month) 或 None}。
    月份按时间倒序：newer 是更新的一个月（列表中前一个），older 是更早的一个。"""
    parts = []
    toc = []
    anchors = day_anchors(m["days"])
    for i, d in enumerate(m["days"]):
        items = []
        for it in d["items"]:
            removed = bool(it.get("removed"))
            src_pid = same_site_pid(it["link"])
            if src_pid:
                # 同站文章 → 站内镜像子页（同窗口打开，外链 rel 保留原文可追溯）
                href = source_href(src_pid)
                nm = (f'<a class="nm is-mirror" href="{esc(href)}" '
                      f'title="站内镜像：{esc(it["link"])}">{esc(it["name"])}</a>')
            else:
                href = safe_href(it["link"])
                if href:
                    nm = f'<a class="nm" href="{esc(href)}" target="_blank" rel="noopener noreferrer">{esc(it["name"])}</a>'
                else:
                    nm = f'<span class="nm" title="原链接无效">{esc(it["name"])}</span>'
            badge = ('<span class="rm-tag" title="源站已删除，本地保留历史快照">历史快照</span>'
                     if removed else "")
            ds = f'<div class="ds">{esc(it["desc"])}</div>' if it["desc"] else ""
            row_cls = "item is-removed" if removed else "item"
            items.append(f'<div class="{row_cls}">{nm}{badge}{ds}</div>')
        # 稳定锚点做主 id：搜索结果/目录/外部分享都指向它，跨天新增内容不会让链接漂移。
        # 同时保留 day-{i} 序号锚点（空 span），让已收藏的旧 #day-N 链接仍可定位。
        stable = anchors[i]
        legacy = f"day-{i}"
        compat = f'<span class="day-legacy" id="{legacy}"></span>' if stable != legacy else ""
        parts.append(f'<h2 class="day" id="{stable}">{compat}{esc(d["date"])}</h2>{"".join(items)}')
        toc.append(f'<a href="#{stable}">{esc(d["date"])}</a>')
    body = "".join(parts) if parts else '<p class="intro">本月暂无内容。</p>'
    toc_html = "".join(toc)

    toolbar = (
        '<header class="toolbar">'
        '<button class="tbtn" id="btnSearch" type="button" title="搜索" aria-label="搜索全年分享" aria-expanded="false" aria-controls="smodal">'
        '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
        '<circle cx="11" cy="11" r="7"></circle><line x1="16.5" y1="16.5" x2="21" y2="21"></line></svg></button>'
        '<button class="tbtn" id="btnSet" type="button" title="阅读设置" aria-label="阅读设置" aria-expanded="false" aria-controls="rpanel">A</button>'
        '</header>'
    )
    panel = (
        '<div class="rpanel" id="rpanel">'
        '<div class="fnt"><button type="button" id="fsMinus" aria-label="减小字号">A</button><span id="fsPct" aria-live="polite">100%</span><button type="button" id="fsPlus" aria-label="增大字号">A</button></div>'
        '<div class="sw">'
        '<button class="swatch" type="button" data-theme="dark" style="background:#1c1c1e" aria-label="暗色主题" aria-pressed="false" title="暗色"></button>'
        '<button class="swatch on" type="button" data-theme="light" style="background:#ffffff" aria-label="白色主题" aria-pressed="true" title="白色"></button>'
        '<button class="swatch" type="button" data-theme="paper" style="background:#faf6ea" aria-label="米黄主题" aria-pressed="false" title="米黄"></button>'
        '<button class="swatch" type="button" data-theme="green" style="background:#e7efe7" aria-label="护眼绿主题" aria-pressed="false" title="护眼绿"></button>'
        '</div>'
        '<div class="fam"><button type="button" data-fam="serif" aria-pressed="false">宋体</button>'
        '<button type="button" data-fam="sans" class="on" aria-pressed="true">黑体</button></div>'
        '</div>'
    )
    toc_panel = (
        f'<nav class="toc" id="toc" tabindex="-1" aria-label="文章目录"><div class="toc-title">文章目录</div>{toc_html}</nav>'
        '<div class="toc-mask" id="tocMask" aria-hidden="true"></div>'
        '<button class="toc-toggle" id="tocToggle" type="button" aria-label="切换文章目录" aria-expanded="true" aria-controls="toc">›</button>'
    )
    search_modal = (
        '<div class="smodal" id="smodal" role="dialog" aria-modal="true" aria-label="搜索全年分享"><div class="sbox">'
        '<input id="sinput" type="search" aria-label="搜索关键词" placeholder="搜索全年分享（名称 / 描述 / 日期）…">'
        '<div class="sres" id="sres" aria-live="polite"></div>'
        '</div></div>'
    )

    # 摘要：条数 + 前两条名称，控制在 150 字内（搜索引擎展示友好）
    _names = [it["name"] for d in m["days"] for it in d["items"]][:2]
    _cnt = sum(len(d["items"]) for d in m["days"])
    desc = f"{m['title']}，共 {_cnt} 条分享" + (("：" + "、".join(_names) + " 等") if _names else "") + "。不死鸟每日分享栏目。"

    # canonical / og：月页 URL 固定，封面图的绝对地址给社交平台抓缩略图。
    # 用无 .html 的规范形式 —— Cloudflare Pages 会把 /x.html 308 跳到 /x，
    # canonical 必须指向最终 200 的 URL，指向重定向会被 Google 判为无效 canonical。
    ym = f'{m["year"]}-{m["month"]:02d}'
    canonical = f"{SITE_URL}/month/{ym}"
    cover_rel = m.get("cover_local") or None
    # og:image 不能直接给 WebP：微信/钉钉等抓取端只稳定支持 JPG/PNG，拿到 WebP
    # 会当成无效图，分享卡片退化成只有标题、没有缩略图。页面内的 <img> 仍用原图。
    og_rel = og_image_rel(cover_rel)

    # 上下月导航：neighbors 由 main 按时间倒序计算；缺失侧用不可见占位保持 flex 对齐
    neighbors = neighbors or {}
    newer = neighbors.get("newer")
    older = neighbors.get("older")
    def _nav_btn(target, label):
        if not target:
            return '<span class="mn-empty"></span>'
        y, mo = target
        href = f"../month/{y}-{mo:02d}.html"
        arrow = "← " if label == "older" else ""
        return (f'<a class="mn-{label}" href="{href}" rel="'
                + ("prev" if label == "older" else "next") + f'">'
                f'<span class="mn-label">{"更早一个月" if label == "older" else "更新一个月"}</span>'
                f'{arrow}{y} 年 {mo} 月</a>')
    # 视觉左=更早、右=更新；rel 语义 prev/next 按时间方向
    month_nav = (
        '<nav class="month-nav" aria-label="相邻月份导航">'
        + _nav_btn(older, "older")
        + _nav_btn(newer, "next")
        + '</nav>'
    )

    html = (
        '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="UTF-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<link rel="icon" type="image/png" href="../assets/favicon.png">\n'
        f'<title>{esc(m["title"])}</title>\n'
        f'<meta name="description" content="{esc(desc[:150])}">\n'
        + THEME_COLOR_META
        + seo_meta(canonical, m["title"], desc[:150], image_rel=og_rel, otype="article") +
        f'<link rel="stylesheet" href="../assets/style.css?v={ver}">\n'
        '<script>try{var f=parseFloat(localStorage.getItem("fs")||"1");'
        'if(isFinite(f)&&f>=0.8&&f<=1.6)document.documentElement.style.setProperty("--fs",f);'
        'if(localStorage.getItem("family")==="serif")document.documentElement.style.setProperty("--fam",\'"Songti SC","SimSun",serif\');'
        '}catch(e){}</script>\n'
        '</head><body data-theme="light">\n'
        + THEME_BOOTSTRAP +
        '<a class="skip" href="#main">跳到正文</a>\n'
        # ===== 语义地标 =====
        # 工具条 → header(banner)；正文 → main；页脚 → footer；
        # 浮动阅读工具（设置面板/目录/把手/搜索弹层）→ 一个命名的 aside(complementary)。
        # 这一层容器不改变任何排版：里面的元素全是 position:fixed，套静态父级仍相对视口定位。
        # 少了它，axe 的 region 规则会判定「读到一半的内容不在任何地标内」。
        + toolbar +
        '<aside class="tools" aria-label="阅读工具">' + panel + toc_panel + search_modal + '</aside>'
        '<main class="article" id="main" tabindex="-1">\n'
        '<a class="back" href="../index.html">← 返回首页</a>\n'
        f'<h1 class="pt">{esc(m["title"])}</h1>\n'
        f'<div class="date">{esc(m["date_disp"])}<span class="dot">·</span><span class="tag">每日分享</span></div>\n'
        '<p class="intro">收藏「不死鸟官网」<a href="https://oe.do" target="_blank" rel="noopener noreferrer">oe.do</a> 可以快速访问本页</p>\n'
        '<p class="about">关于不死鸟每日分享栏目</p>\n'
        '<p class="intro">发现一些不错的资源，点击<a href="https://wj.qq.com/s2/26413457/ypqh/" target="_blank" rel="noopener noreferrer">这里</a>快速投稿。</p>\n'
        + body +
        '\n' + month_nav + '\n'
        '</main>\n'
        # 回顶按钮放页脚：它仍是 position:fixed 钉在右下角，但留在 footer 里有两个好处——
        # ① 有地标归属（不在正文也不孤立）；② 手机抽屉打开时页脚整体 inert，它跟着一起冻住，
        #    不会出现焦点跑到遮罩底下（原本靠 JS 逐个点名，现在靠结构）
        '<footer class="foot"><button class="toTop" id="toTop" type="button" aria-label="回到顶部" title="回到顶部">∧</button>内容来源：不死鸟官网 iui.su · 每日分享栏目</footer>\n'
        f'<script>window.ASSET_VER="{ver}";</script>\n'
        f'<script src="../assets/app.js?v={ver}"></script>\n'
        '</body></html>'
    )
    open(os.path.join(DOCS, "month", f"{m['year']}-{m['month']:02d}.html"), "w", encoding="utf-8", newline="\n").write(html)


def build_appjs():
    js = r"""(function(){
  var art=document.querySelector('.article');
  function all(s){return Array.prototype.slice.call(document.querySelectorAll(s));}
  var store={
    get:function(k){try{return localStorage.getItem(k);}catch(e){return null;}},
    set:function(k,v){try{localStorage.setItem(k,v);}catch(e){}}
  };

  /* 字号：存储值不可信（旧版本、手工改过、同源其他页面写入），
     <head> 里的预置脚本只认 0.8–1.6，这里必须同样兜底——
     否则 fs=9 会把 .article 的 zoom 设成 900%，正文横向溢出、整页不可读 */
  var fs=parseFloat(store.get('fs')||'1');
  if(!(fs>=0.8&&fs<=1.6))fs=1;
  function applyFs(){ if(art)art.style.zoom=fs; document.documentElement.style.setProperty('--fs',fs); var p=document.getElementById('fsPct'); if(p)p.textContent=Math.round(fs*100)+'%'; }
  var bm=document.getElementById('fsMinus'), bp=document.getElementById('fsPlus');
  if(bm)bm.addEventListener('click',function(){fs=Math.max(0.8,Math.round((fs-0.1)*10)/10);store.set('fs',fs);applyFs();});
  if(bp)bp.addEventListener('click',function(){fs=Math.min(1.6,Math.round((fs+0.1)*10)/10);store.set('fs',fs);applyFs();});

  /* 主题背景：非法值（如 "blue"）会让四套主题规则全部落空，
     四个色块也跟着全部 aria-pressed=false，用户看到「一个都没选中」 */
  var THEMES=['light','dark','paper','green'];
  var theme=store.get('theme')||'light';
  if(THEMES.indexOf(theme)<0)theme='light';
  /* 主题切换要同步 theme-color：否则站内选米黄/护眼绿后，移动端地址栏还停在浅色，
     顶部会出现一条与页面对不上的色带。色表由页面引导脚本注入（window.THEME_COLORS），
     与 CSS 的 body[data-theme=X]{background} 一一对应。 */
  function applyTheme(){ document.body.setAttribute('data-theme',theme);
    var mt=document.getElementsByName('theme-color')[0], tmap=window.THEME_COLORS;
    if(mt&&tmap&&tmap[theme])mt.setAttribute('content',tmap[theme]);
    all('.swatch').forEach(function(s){var on=s.getAttribute('data-theme')===theme;
      s.classList.toggle('on',on);s.setAttribute('aria-pressed',on?'true':'false');}); }
  all('.swatch').forEach(function(s){s.addEventListener('click',function(){theme=s.getAttribute('data-theme');store.set('theme',theme);applyTheme();});});

  /* 字体 */
  var fam=store.get('family')==='serif'?'serif':'sans';
  function applyFam(){ document.documentElement.style.setProperty('--fam',(fam==='serif')?'"Songti SC","SimSun",serif':'inherit');
    all('.fam button').forEach(function(b){var on=b.getAttribute('data-fam')===fam;
      b.classList.toggle('on',on);b.setAttribute('aria-pressed',on?'true':'false');}); }
  all('.fam button').forEach(function(b){b.addEventListener('click',function(){fam=b.getAttribute('data-fam');store.set('family',fam);applyFam();});});

  /* 设置面板开关 */
  var panel=document.getElementById('rpanel'), btnSet=document.getElementById('btnSet');
  if(btnSet)btnSet.addEventListener('click',function(e){e.stopPropagation();
    var on=panel.classList.toggle('show');btnSet.setAttribute('aria-expanded',on?'true':'false');});
  document.addEventListener('click',function(e){ if(panel&&panel.classList.contains('show')&&!panel.contains(e.target)&&e.target!==btnSet&&!btnSet.contains(e.target)){panel.classList.remove('show');btnSet.setAttribute('aria-expanded','false');} });

  applyFs();applyTheme();applyFam();

  /* 文章目录 */
  var toc=document.getElementById('toc'), tg=document.getElementById('tocToggle');
  var tocMask=document.getElementById('tocMask'), tocLastFocus=null;
  /* 复用同一个 MediaQueryList：resize 回调里重新查询可能仍返回旧值，导致断点切换后 aria 卡在另一侧 */
  var mqMobile=window.matchMedia?window.matchMedia('(max-width:980px)'):null;
  function isMobile(){return !!(mqMobile&&mqMobile.matches);}
  /* 可聚焦判定：body/documentElement 调用 focus() 是空操作（Safari 点按钮、程序化触发时 activeElement 就是 body），
     必须当作不可用，否则关闭浮层后焦点会滞留在已移出屏幕的面板里 */
  function canFocus(el){return !!(el&&el!==document.body&&el!==document.documentElement&&typeof el.focus==='function'&&document.contains(el));}
  /* aria-expanded 跟随真实可见状态：桌面默认展开，手机默认收起 */
  function syncAria(){
    if(!tg||!toc)return;
    var open=isMobile()?toc.classList.contains('show'):!toc.classList.contains('hide');
    tg.setAttribute('aria-expanded',open?'true':'false');
    if(isMobile()){
      tg.setAttribute('aria-label',open?'收起文章目录':'展开文章目录');
      /* 收起时目录整体移出屏幕，必须同时退出无障碍树，否则屏幕阅读器仍会读到不可见条目 */
      if(open)toc.removeAttribute('aria-hidden');else toc.setAttribute('aria-hidden','true');
    }else{
      toc.removeAttribute('aria-hidden');
    }
  }
  if(tg)tg.addEventListener('click',function(){
    if(isMobile()){ toc.classList.contains('show')?closeNav():openNav(); return; }
    var hide=toc.classList.toggle('hide');
    tg.textContent=hide?'‹':'›';
    tg.setAttribute('aria-label',hide?'展开文章目录':'收起文章目录');
    syncAria();
  });
  if(toc)all('.toc a').forEach(function(a){a.addEventListener('click',function(e){e.preventDefault();var id=a.getAttribute('href').slice(1);var t=document.getElementById(id);
    var reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var navWasOpen=isMobile()&&toc.classList.contains('show');
    closeNav(true);  /* 不先归位：目的地就在正文里 */
    function go(){ if(t)try{t.scrollIntoView({behavior:reduce?'auto':'smooth',block:'start'});}catch(err){t.scrollIntoView();} }
    /* 解锁 body 之后文档才重新可滚，等一帧再定位 */
    if(navWasOpen&&window.requestAnimationFrame)window.requestAnimationFrame(function(){window.requestAnimationFrame(go);});
    else go();});});

  /* 移动端目录：右侧滑入（对齐官网手机版，本站无导航菜单，仅圆形把手开关） */
  /* 抽屉覆盖整屏，背景必须锁住：否则手指在抽屉里滑动会滚动链到正文，关掉后页面已经跑位 */
  /* 抽屉打开时背景只剩「看」，不该还能 Tab 进去：把其余顶层区块整体 inert。
     不支持的浏览器（Safari<15.5 等）靠下面的 Tab 循环兜底 */
  var inertTargets=null;
  function setBackgroundInert(on){
    if(!inertTargets){
      inertTargets=[];
      var kids=document.body.children;
      for(var i=0;i<kids.length;i++){
        var el=kids[i];
        if(!el||el===toc||el===tocMask||el===tg||el.id==='smodal')continue;
        /* 目录/把手现在包在 <aside class="tools"> 里（语义地标）：容器整体跳过，
           否则 inert 会连抽屉一起冻住——看得见却点不动。 */
        if(el.contains&&(el.contains(toc)||el.contains(tg)||el.contains(tocMask)))continue;
        if(el.tagName==='SCRIPT'||el.tagName==='STYLE'||el.tagName==='LINK')continue;
        inertTargets.push(el);
      }
    }
    for(var i=0;i<inertTargets.length;i++){
      if(on)inertTargets[i].setAttribute('inert','');
      else inertTargets[i].removeAttribute('inert');
    }
  }
  function tocFocusables(){
    var nodes=toc?toc.querySelectorAll('a[href],button:not([disabled]),input:not([disabled]),[tabindex]:not([tabindex="-1"])'):[];
    var out=[];
    for(var i=0;i<nodes.length;i++){
      var el=nodes[i];
      if(el.offsetWidth||el.offsetHeight||el.getClientRects().length)out.push(el);
    }
    return out;
  }
  document.addEventListener('keydown',function(e){
    if(e.key!=='Tab'||!toc||!isMobile()||!toc.classList.contains('show'))return;
    var f=tocFocusables(); if(!f.length)return;
    var first=f[0], last=f[f.length-1], act=document.activeElement, inside=toc.contains(act);
    if(e.shiftKey){ if(!inside||act===first||act===toc){e.preventDefault();last.focus();} }
    else{ if(!inside||act===last){e.preventDefault();first.focus();} }
  });
  var lockY=0;
  function lockScroll(){
    if(!isMobile())return;
    lockY=window.pageYOffset||document.documentElement.scrollTop||0;
    document.documentElement.style.setProperty('--toc-lock',lockY+'px');
  }
  function unlockScroll(skipRestore){
    if(!lockY)return;
    var y=lockY;lockY=0;
    document.documentElement.style.setProperty('--toc-lock','0px');
    if(skipRestore)return;
    /* body 恢复静态后文档高度重建，滚动位置要在下一帧再放回去 */
    if(window.requestAnimationFrame)window.requestAnimationFrame(function(){try{window.scrollTo(0,y);}catch(e){}});
    else try{window.scrollTo(0,y);}catch(e){}
  }
  function openNav(){
    if(!toc)return;
    tocLastFocus=document.activeElement;
    /* 先记位移再加锁：加锁后 body 变 fixed，pageYOffset 立刻归零，反过来就读不到原位置 */
    lockScroll();
    setBackgroundInert(true);
    toc.classList.remove('hide'); toc.classList.add('show');
    if(tocMask)tocMask.classList.add('show');
    document.body.classList.add('nav-open');
    syncAria();
    /* 焦点移入面板：键盘用户可直接 Tab 浏览日期，Esc 关闭 */
    if(isMobile()){ try{toc.focus();}catch(err){} }
  }
  function closeNav(skipRestore){
    if(!toc)return;
    var wasOpen=toc.classList.contains('show');
    toc.classList.remove('show');
    if(tocMask)tocMask.classList.remove('show');
    document.body.classList.remove('nav-open');
    unlockScroll(skipRestore);
    setBackgroundInert(false);
    /* 先把焦点移出面板，再同步 aria-hidden，避免「焦点元素在 aria-hidden 子树内」 */
    if(wasOpen&&isMobile()){
      var back=canFocus(tocLastFocus)?tocLastFocus:tg;
      if(back&&back.focus){try{back.focus();}catch(err){}}
    }
    syncAria();
    tocLastFocus=null;
  }
  /* 不能用 addEventListener('click',closeNav)：监听器会把 MouseEvent 传进 skipRestore，
     被当成「不归位」，于是点遮罩关闭后页面直接跳到顶部 */
  if(tocMask)tocMask.addEventListener('click',function(){closeNav();});
  syncAria();
  /* 断点切换时清掉移动端抽屉状态，并重新同步 aria（避免桌面/手机状态互相污染） */
  function onBreakpoint(){
    if(toc&&toc.classList.contains('show')&&!isMobile())closeNav();
    syncAria();
  }
  var rzTimer=null;
  window.addEventListener('resize',function(){
    /* resize 回调里媒体查询可能还没更新，延后一拍再判定 */
    if(rzTimer)clearTimeout(rzTimer);
    rzTimer=setTimeout(onBreakpoint,60);
  });
  if(mqMobile){
    if(mqMobile.addEventListener)mqMobile.addEventListener('change',onBreakpoint);
    else if(mqMobile.addListener)mqMobile.addListener(onBreakpoint);
  }
  /* 首次布局前后各同步一次：脚本可能在最终宽度确定前就执行过 */
  syncAria();
  if(window.requestAnimationFrame)window.requestAnimationFrame(syncAria);
  window.addEventListener('load',syncAria);

  /* 目录高亮 + 回到顶部：共用 passive 滚动监听，rAF 节流避免主线程抖动 */
  var dayEls=all('.day'), tocLinks=all('.toc a'), toTop=document.getElementById('toTop'), ticking=false;
  function syncToc(){
    ticking=false;
    var cur=0;
    for(var i=0;i<dayEls.length;i++){if(dayEls[i].getBoundingClientRect().top<=140)cur=i;}
    /* 页底特判：最后一天往往无法滚到 140px 以上，否则它永远不会高亮 */
    var maxY=document.documentElement.scrollHeight-window.innerHeight;
    if(maxY>2&&(window.pageYOffset||document.documentElement.scrollTop||0)>=maxY-2)cur=dayEls.length-1;
    for(var i=0;i<tocLinks.length;i++){tocLinks[i].classList.toggle('on',i===cur);}
  }
  /* 滚动隐藏 / 停住显示：对齐官网 Headroom（滑动时按钮滑出，停住 180ms 后滑回） */
  var idle=null;
  function overlayOpen(){var m=document.getElementById('smodal'),p=document.getElementById('rpanel');
    return !!((m&&m.classList.contains('show'))||(p&&p.classList.contains('show')));}
  function onScroll(init){
    if(!init&&!overlayOpen()){document.body.classList.add('scrolling');
      if(idle)clearTimeout(idle);idle=setTimeout(function(){document.body.classList.remove('scrolling');},180);}
    if(toTop)toTop.classList.toggle('show',(window.pageYOffset||document.documentElement.scrollTop||0)>500);
    if(!ticking&&dayEls.length){ticking=true;window.requestAnimationFrame(syncToc);}
  }
  window.addEventListener('scroll',function(){onScroll(false);},{passive:true});
  onScroll(true);   /* 页面加载到中段刷新时也能正确初始化（不触发隐藏） */
  if(toTop)toTop.addEventListener('click',function(){
    var reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.scrollTo({top:0,behavior:reduce?'auto':'smooth'});
  });

  /* 搜索 */
  var modal=document.getElementById('smodal'), input=document.getElementById('sinput'), res=document.getElementById('sres'), btnSearch=document.getElementById('btnSearch'), idx=null, loading=false, lastFocus=null, timer=null;
  function esc(s){return (s||'').replace(/[&<>]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c];});}
  function loadIdx(cb){ if(window.SEARCH_INDEX){idx=window.SEARCH_INDEX;cb&&cb();return;} if(loading)return; loading=true;
    var sc=document.createElement('script'); sc.src='../data/index.js?v='+(window.ASSET_VER||'');
    sc.onload=function(){idx=window.SEARCH_INDEX||[];
      /* 一次性预计算小写检索串，避免每次输入都重复拼接 4563+ 条字符串 */
      for(var i=0;i<idx.length;i++){var it=idx[i];it.h=((it.name||'')+' '+(it.desc||'')+' '+(it.date||'')+' '+(it.ym||'')).toLowerCase();}
      loading=false;cb&&cb();};
    sc.onerror=function(){loading=false; res.innerHTML='<div class="serr">索引加载失败，请刷新重试</div>';};
    document.body.appendChild(sc); }
  function render(){ if(!idx){ if(input&&input.value) res.innerHTML='<div class="smsg">正在加载索引…</div>'; return; }
    var q=(input.value||'').trim().toLowerCase(); res.innerHTML=''; if(!q)return; var n=0;
    for(var i=0;i<idx.length&&n<50;i++){ var it=idx[i];
      var hay=it.h||(((it.name||'')+' '+(it.desc||'')+' '+(it.date||'')+' '+(it.ym||'')).toLowerCase());
      if(hay.indexOf(q)>=0){
        if(!/^\d{4}-\d{2}$/.test(it.ym)||!/^day-\d+$/.test(it.anchor))continue;
        n++; var a=document.createElement('a'); a.href='../month/'+it.ym+'.html#'+it.anchor;
        a.innerHTML='<span class="m">'+esc(it.ym)+' · '+esc(it.date)+'</span><br>'+esc(it.name)+(it.desc?' — '+esc(it.desc.slice(0,42)):''); res.appendChild(a);} }
    if(n===0) res.innerHTML='<div class="smsg">没有找到</div>';
    else if(n>=50){var more=document.createElement('div');more.className='smore';more.textContent='已显示前 50 条，输入更准确的关键词可缩小范围';res.appendChild(more);} }
  function openS(){ if(!modal)return; lastFocus=document.activeElement; modal.classList.add('show');
    if(btnSearch)btnSearch.setAttribute('aria-expanded','true');
    /* 与抽屉同一套「真实模态」处理：aria-modal 只是给读屏的声明，必须真的把背景关掉，
       否则手指在遮罩空白处上滑会滚动链到正文、读屏游标也还能读到背后的内容 */
    setBackgroundInert(true);
    var sbw=window.innerWidth-document.documentElement.clientWidth;
    if(sbw>0)document.documentElement.style.setProperty('--sbw',sbw+'px');
    document.body.classList.add('s-open');
    document.documentElement.style.overflow='hidden';
    input.value=''; res.innerHTML=''; input.focus(); loadIdx(function(){ if(input.value) render(); }); }
  function closeS(){ if(!modal)return; modal.classList.remove('show');
    if(btnSearch)btnSearch.setAttribute('aria-expanded','false');
    /* 先解除 inert 与滚动锁，再还焦点：inert 元素上的 focus() 是空操作 */
    setBackgroundInert(false);
    document.body.classList.remove('s-open');
    document.documentElement.style.overflow='';
    document.documentElement.style.removeProperty('--sbw');
    /* 关闭后归还焦点：触发元素不可聚焦时兜底回搜索按钮，避免焦点掉到 body 顶部 */
    var back=canFocus(lastFocus)?lastFocus:btnSearch;
    if(back){try{back.focus();}catch(e){}} }
  if(btnSearch)btnSearch.addEventListener('click',openS);
  if(modal)modal.addEventListener('click',function(e){if(e.target===modal)closeS();});
  /* 点搜索结果要先把弹层关掉：命中当月的条目只是同文档 hash 跳转，不关弹层
     用户会以为「点了没反应」（页面在弹层背后滚了，他看到还是那张结果列表）；
     跨页导航时提前关闭，也避免从月页后退回来时 DOM 被 bfcache 还原成
     「弹层开着 + html overflow:hidden」，整页不能滚。
     带 Ctrl/⌘/Shift 的是「新标签页打开」，用户还留在本页，保留弹层。 */
  if(res)res.addEventListener('click',function(e){
    if(e.ctrlKey||e.metaKey||e.shiftKey||e.button>0)return;
    var a=e.target&&e.target.closest?e.target.closest('a'):null;
    if(a)closeS();
  });
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape'&&modal&&modal.classList.contains('show')){closeS();return;}
    if(e.key==='Escape'&&toc&&toc.classList.contains('show')){closeNav();return;}
    if(e.key==='Tab'&&modal&&modal.classList.contains('show')){
      var links=res.querySelectorAll('a'), first=input, last=links.length?links[links.length-1]:input;
      if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
      else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
    }
  });
  if(input)input.addEventListener('input',function(){if(timer)clearTimeout(timer);timer=setTimeout(render,120);});
})();"""
    open(os.path.join(DOCS, "assets", "app.js"), "w", encoding="utf-8", newline="\n").write(js)


def build_indexjson(months):
    idx = []
    for m in months:
        ym = f"{m['year']}-{m['month']:02d}"
        anchors = day_anchors(m["days"])
        for i, d in enumerate(m["days"]):
            for it in d["items"]:
                idx.append({"ym": ym, "date": d["date"], "name": it["name"],
                            "desc": it["desc"], "anchor": anchors[i]})
    os.makedirs(os.path.join(DOCS, "data"), exist_ok=True)
    with open(os.path.join(DOCS, "data", "index.js"), "w", encoding="utf-8", newline="\n") as f:
        f.write("window.SEARCH_INDEX=")
        # U+2028 行分隔符 / U+2029 段分隔符在 JSON 字符串里合法，但作为 <script> 里的
        # JS 字符串字面量会被老引擎当成换行而截断语句。json.dump 的 ensure_ascii=False
        # 不会转义它们，这里显式替换成 \uXXXX 转义序列，保证任何引擎都能安全解析。
        body = json.dumps(idx, ensure_ascii=False, separators=(",", ":"))
        body = body.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        f.write(body)
        f.write(";")
    old = os.path.join(DOCS, "data", "index.json")
    if os.path.exists(old):
        os.remove(old)


# 探测失败的连续计数：网络抖动 / 临时 403 时 probe_unchanged 会当「没更新」跳过本轮，
# 单次无害，但若源站持续不可达，90 次/天的探测会全部 success —— 看门狗的「大面积失败」
# 永远不触发，形成最长 7 天（等内容新鲜度兜底）的静默盲区。这里累计连续失败次数，
# 达到阈值就主动 exit 1，让该 dispatch run 变 failure，看门狗与邮件告警即可看见。
PROBE_STATE = os.path.join(ROOT, ".state", "probe-fail.json")
PROBE_FAIL_LIMIT = 6     # 连续 6 次（每 10 分钟一次 ≈ 1 小时）探测失败即主动告警
PROBE_RESET_GAP = 7200   # 距上次失败超过 2 小时（跨天 / Worker 停调度）重新计数


def _probe_state_load():
    try:
        with open(PROBE_STATE, encoding="utf-8") as f:
            s = json.load(f)
        if isinstance(s, dict) and isinstance(s.get("count"), int):
            return s
    except (OSError, ValueError):
        pass
    return {"count": 0, "last": "", "last_error": ""}


def _probe_state_save(s):
    try:
        os.makedirs(os.path.dirname(PROBE_STATE), exist_ok=True)
        with open(PROBE_STATE, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
            f.write("\n")
    except OSError as e:
        print(f"探测失败状态写入失败（不影响本轮）：{e}")


def probe_fail_bump(msg):
    """探测网络失败：累计连续次数；达到阈值主动 exit 1，让看门狗/告警可见。"""
    s = _probe_state_load()
    try:
        last = datetime.fromisoformat(s["last"]) if s.get("last") else None
    except ValueError:
        last = None
    now = datetime.now()
    # 距上次失败太久视为新一轮（跨天 / Worker 停调度），不累积陈旧计数
    gap_ok = last is not None and (now - last).total_seconds() <= PROBE_RESET_GAP
    n = (s["count"] if gap_ok else 0) + 1
    s["count"] = n
    s["last"] = now.isoformat(timespec="seconds")
    s["last_error"] = str(msg)[:200]
    _probe_state_save(s)
    if n >= PROBE_FAIL_LIMIT:
        print(f"::error title=源站探测连续失败::连续 {n} 次（约 {n * 10} 分钟）无法访问源站："
              f"{s['last_error']}。主动让本轮失败，以触发看门狗统计与邮件告警。")
        sys.exit(1)
    print(f"探测失败（{msg}），本轮跳过；连续失败 {n}/{PROBE_FAIL_LIMIT} 次，达阈值将主动告警")


def probe_fail_clear():
    """探测通路正常：清零连续失败计数。"""
    s = _probe_state_load()
    if s.get("count"):
        s["count"] = 0
        s["last"] = ""
        s["last_error"] = ""
        _probe_state_save(s)


def probe_unchanged():
    """只请求最新一篇月度文章，判断源站有没有更新；返回 True 表示「没变，可跳过本轮」。

    完整抓取要按 ID 向下遍历约 90 个页面，一次约 1–2 分钟；高频轮询时先用这个方法做闸门：
    1 次请求即可覆盖绝大多数「当天内容还没发」的情况。判定依据取三项——
    modified 时间、日期块数、条目数，任一项变化都说明作者动过这篇。
    """
    path = os.path.join(ROOT, "data.json")
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        return False
    if not old:
        return False
    top = old[0]
    now = datetime.now()
    # 跨月：留档还停在上个月，源站可能已经新开了一篇（新 ID），只探旧文永远发现不了。
    # 但不能直接转全量：源站常常要等当月第一条内容才建新文章，跨月当天上午往往还没建。
    # 那样每 10 分钟就会跑一次 90 页全量抓取（90 次/天 ≈ 8000 个请求），既慢又容易被源站拦。
    # 这里先花 1 次请求看栏目页上的最新月度文章 ID 有没有变大，没变就跳过本轮。
    if (top.get("year"), top.get("month")) != (now.year, now.month):
        newest = discover_month_ids()
        if newest is None:
            # 跨月栏目页抓取失败也算探测不可达：累计，达阈值主动失败
            probe_fail_bump("跨月时栏目页抓取失败")
            return True
        if newest and top.get("id") and newest[0] <= int(top["id"]):
            probe_fail_clear()   # 源站可达，只是还没开新文章
            print(f"已跨月（{now.year}-{now.month:02d}），但源站还没开新的月度文章"
                  f"（栏目页最新 ID {newest[0]}，留档 {top['id']}），本轮跳过")
            return True
        probe_fail_clear()
        print(f"留档最新为 {top.get('year')}-{top.get('month'):02d}，今天是 {now.year}-{now.month:02d}，转完整抓取")
        return False
    pid = top.get("id")
    if not pid:
        return False
    try:
        fresh = parse_post(fetch(f"https://iui.su/{pid}/"), pid)
    except Exception as e:
        msg = str(e)
        # 404/410 是「这篇文章真的没了」（改 ID / 被删 / 改 slug），不是网络抖动：
        # 若也按「跳过本轮」处理，会一直探一个不存在的地址，站点静默停更
        if "HTTP 404" in msg or "HTTP 410" in msg:
            probe_fail_clear()   # 源站可达（拿到 404 响应），只是文章 ID 变了
            print(f"探测目标已失效（{msg}），转完整抓取重新发现文章 ID")
            return False
        # 网络抖动/临时 403 不该放大成 90 次请求，跳过本轮等下一次轮询；
        # 但累计连续失败，达阈值主动失败，避免源站长期不可达时看门狗全程看不见
        probe_fail_bump(msg)
        return True
    probe_fail_clear()   # 探测成功拿到解析结果，源站可达，清零连续失败计数
    if not fresh:
        return False
    # 必须走同一套广告过滤再比对：留档里的 item_count 是过滤后的，
    # 直接拿原始解析结果比会永远差几条 → 每次都误判「有更新」
    strip_ads([fresh])
    if top.get("source_hash"):
        # 内容指纹比对：作者只改 modified 时间、内容没动 → 判定为无更新，不触发抓取/提交
        same = (month_content_hash(fresh) == top.get("source_hash"))
    else:
        # 老数据没有指纹时退回旧口径（updated + 计数），下一次抓取会补上 source_hash
        same = (fresh.get("updated") == top.get("updated")
                and fresh.get("day_count") == top.get("source_day_count", top.get("day_count"))
                and fresh.get("item_count") == top.get("source_item_count", top.get("item_count")))
    if same:
        print(f"源站无更新（modified={top.get('updated')}，{top.get('source_day_count', top.get('day_count'))} 天 / {top.get('source_item_count', top.get('item_count'))} 条），跳过本轮")
        return True
    print(f"检测到更新：{top.get('source_day_count', top.get('day_count'))} 天 / {top.get('source_item_count', top.get('item_count'))} 条 "
          f"→ {fresh.get('day_count')} 天 / {fresh.get('item_count')} 条，"
          f"modified {top.get('updated')} → {fresh.get('updated')}，开始完整抓取")
    return False


def _github_event():
    """返回 (event_name, payload_mode)，本地运行时为空。"""
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    mode = ""
    path = os.environ.get("GITHUB_EVENT_PATH", "")
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                ev = json.load(f)
            mode = str(((ev.get("client_payload") or {}).get("mode") or ""))
        except (OSError, ValueError):
            pass
    return event, mode


def _full_sweep_due(days=7):
    """距上次全量巡检是否已满 days 天（标记存于 docs/source/_meta.json，随 docs 一起提交）。"""
    last = str(load_source_meta().get("_last_full_sweep", "") or "")
    if not last:
        return True
    try:
        return (datetime.now() - datetime.fromisoformat(last)).total_seconds() >= days * 86400
    except ValueError:
        return True


def _mark_full_sweep():
    meta = load_source_meta()
    meta["_last_full_sweep"] = datetime.now().isoformat(timespec="seconds")
    save_source_meta(meta)


def main():
    if "--optimize-covers" in sys.argv:
        optimize_all_covers()
        return
    offline = "--offline" in sys.argv
    full_sweep = "--full-sweep" in sys.argv
    recent_mode = False
    if offline:
        months = json.load(open(os.path.join(ROOT, "data.json"), encoding="utf-8"))
        print(f"离线模式：从 data.json 读取 {len(months)} 个月")
    else:
        # --if-changed：先探最新一篇，没变就直接退出，用于 10 分钟级轮询
        if "--if-changed" in sys.argv and probe_unchanged():
            return
        # 增量读取：--if-changed（探测到变化后）/ --recent 只抓最新 2 篇月度文章；
        # 全量巡检：--full-sweep、手动 workflow_dispatch、外部 mode=full；
        # 其余定时槽（每日 03:07 默认入口）按 7 天节流：未满 7 天只抓最新 2 个月。
        event, payload_mode = _github_event()
        manual_full = (event == "workflow_dispatch"
                       or (event == "repository_dispatch" and payload_mode == "full"))
        recent_requested = "--if-changed" in sys.argv or "--recent" in sys.argv
        if full_sweep or manual_full:
            recent_mode = False
        elif recent_requested:
            recent_mode = True
        elif _full_sweep_due(7):
            print("距上次全量巡检已满 7 天（或首次），本轮执行全量巡检（仍为 append-only 合并）")
            recent_mode = False
        else:
            print("距上次全量巡检未满 7 天，本轮只抓最新 2 篇月度文章")
            recent_mode = True

        if recent_mode:
            print("增量读取：只抓最新 2 篇月度文章，历史月份从 data.json 快照保留")
            months = crawl_recent(2)
        else:
            months = crawl_all()
        if not months and not recent_mode:
            print("自动发现失败，回退到栏目页文章 ID 逐个尝试")
            for p in fallback_ids():
                try:
                    html = fetch(f"https://iui.su/{p}/")
                except Exception:
                    continue
                if not _is_monthly_title(BeautifulSoup(html, "html.parser")):
                    continue
                m = parse_post(html, p)
                if m and m["month"]:
                    m["cover_local"] = m.get("cover_local", "")
                    months.append(m)

    # 按 (年,月) 去重：months 由新到旧遍历，先遇到的才是最新版本
    uniq = {}
    for m in months:
        key = (m["year"], m["month"])
        if key not in uniq:
            uniq[key] = m
    months = sorted(uniq.values(), key=lambda x: (x["year"], x["month"]), reverse=True)

    # 广告过滤：清除 @广告 推广条目与空日期块，让留档数据、搜索索引、月页全部不含广告
    n_ad, n_day = strip_ads(months)
    print(f"已过滤 {n_ad} 条 @广告 推广条目、{n_day} 个空日期块")

    # 存量快照：读取旧档，只追加不删除（append-only merge）。
    # 抓取失败 / 源站删除 / 只抓到最新几个月，都不会让旧月份、旧日期块、旧条目消失。
    if not months:
        print("错误：未抓取到任何月度数据，保留现有产物与留档数据，终止重建。")
        sys.exit(1)
    old_path = os.path.join(ROOT, "data.json")
    old_snapshot = None
    if os.path.exists(old_path):
        try:
            with open(old_path, encoding="utf-8") as f:
                old_snapshot = json.load(f)
        except (OSError, ValueError):
            old_snapshot = None
    if not offline:
        old_total = sum(m.get("item_count", 0) for m in (old_snapshot or []))
        fresh_total = sum(m.get("item_count", 0) for m in months)
        if not recent_mode and old_snapshot and fresh_total < old_total * 0.8:
            print(f"提示：本次只解析到 {fresh_total} 条（旧档 {old_total} 条），"
                  f"疑似源站结构变化或抓取不完整；旧档全部保留，仅追加新条目。")
        months, mstats = merge_months(old_snapshot or [], months)
        print(f"快照合并（快照∪最新）：新增 {mstats['new_months']} 个月份 / {mstats['new_days']} 个日期块 / "
              f"{mstats['new_items']} 条资源，覆盖更新 {mstats['updated_items']} 条，"
              f"保留源站已删 {mstats['kept_items']} 条 / {mstats['kept_days']} 个日期块；"
              f"合并后共 {len(months)} 个月、{sum(m.get('item_count', 0) for m in months)} 条资源")

    # 同站文章镜像联动：闸门通过后再抓，避免数据异常时白抓 139 篇。
    # 每次全量抓主内容都会抓同站文章正文比对指纹——原文变了才重建子页，没变则不动
    # （外链不在 pids 里，天然不碰子页）。--if-changed 探测模式不进这里，保持廉价。
    # --offline 不碰镜像；--refresh-source 强制重建全部（忽略指纹比对）。
    noop = False
    if not offline and old_snapshot is not None:
        noop = (_months_content_equal(months, old_snapshot)
                and _source_hashes_synced(months, old_snapshot))
        if noop:
            print("内容无实质变化（仅 updated 等元信息变动）：不写 data.json、不重建页面，避免无谓提交")

    if not offline:
        refresh = "--refresh-source" in sys.argv
        verify_source = "--verify-source" in sys.argv
        # 即使主内容 noop 也要进一次（内部按文件/模板状态判断，无缺失时不联网）：
        # 否则「上次新增子页抓取失败」「模板更新重套失败」会被 noop 永久挡在门外，再也补不回来
        crawl_source_pages(months, force=refresh, old_months=old_snapshot or [], verify=verify_source)

    if noop:
        if not recent_mode:
            _mark_full_sweep()
        print("本轮无内容变化，跳过页面重建。")
        return

    # 在线抓取写回留档；离线重建仅在清除了广告 / 空日期块时写回，实现存量数据一次性清理
    if not offline or n_ad > 0 or n_day > 0:
        # 原子写：先写同目录临时文件再 os.replace，避免进程被杀 / 磁盘写满时
        # 留下半截 JSON —— 半截 data.json 会让之后每次运行都读失败，需要人工修复
        dst = os.path.join(ROOT, "data.json")
        tmp = dst + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(months, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dst)

    total_days = sum(m["day_count"] for m in months)
    total_items = sum(m["item_count"] for m in months)
    years = sorted({m["year"] for m in months})
    print(f"\n保存 data.json：{len(months)} 个月（{years[0]}–{years[-1]}），{total_days} 个日期块，{total_items} 条资源")

    build_style()
    build_appjs()
    build_favicon()
    build_indexjson(months)
    n_url = build_sitemap(months)
    build_robots()
    print(f"已生成 sitemap.xml（{n_url} 条 URL）与 robots.txt")
    ver = asset_ver(
        os.path.join(DOCS, "assets", "style.css"),
        os.path.join(DOCS, "assets", "app.js"),
        os.path.join(DOCS, "data", "index.js"),
        os.path.join(DOCS, "assets", "favicon.png"),
    )
    build_headers(ver)
    build_index(months, ver)
    build_404(ver)
    # months 按时间倒序（最新在前）：i-1 是更新的一月，i+1 是更早的一月
    for i, m in enumerate(months):
        nb = {
            "newer": (months[i-1]["year"], months[i-1]["month"]) if i > 0 else None,
            "older": (months[i+1]["year"], months[i+1]["month"]) if i < len(months) - 1 else None,
        }
        build_month(m, ver, nb)
    print(f"网站已生成到 docs/（资源版本号 {ver}，含阅读设置 / 文章目录 / 搜索 / SEO / 上下月导航）")
    if not offline and not recent_mode:
        _mark_full_sweep()


if __name__ == "__main__":
    main()
