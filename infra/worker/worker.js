/**
 * iui-每日分享 · 外部定时器
 *
 * 作用：每 10 分钟调一次 GitHub 的 repository_dispatch，触发仓库里的
 * Daily Crawl workflow。GitHub 原生 cron 是 best-effort（会延迟/丢槽），
 * 只有外部定时器能给出稳定的触发节奏。
 *
 * 必需 Secret：GH_TOKEN —— 细粒度 PAT，权限只需要
 *   Repository access: businiao-pixel/iui-daily-share
 *   Permissions: Contents = Read and write
 */

const OWNER = "businiao-pixel";
const REPO = "iui-daily-share";

async function dispatch(env, mode) {
  const token = env.GH_TOKEN;
  if (!token) throw new Error("缺少 GH_TOKEN secret");

  const res = await fetch(`https://api.github.com/repos/${OWNER}/${REPO}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "Content-Type": "application/json",
      "User-Agent": "iui-daily-cron",
    },
    body: JSON.stringify({
      event_type: "crawl",
      client_payload: mode ? { mode } : {},
    }),
  });

  if (!res.ok) {
    throw new Error(`dispatch ${res.status}: ${(await res.text()).slice(0, 200)}`);
  }
  return res.status;
}

export default {
  /* Cron 触发：只看结果日志，不阻塞下一次调度 */
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(
      dispatch(env)
        .then((s) => console.log(`dispatched ${s} @ ${new Date().toISOString()}`))
        .catch((e) => console.error(`dispatch failed: ${e.message}`))
    );
  },

  /* 手动自测：浏览器打开这个 Worker 的地址即可触发一次；
     ?mode=full 走全量抓取，不带参数走增量探测。
     可选 Secret：TRIGGER_KEY —— 一旦配置，自测入口就要求 ?key=<同一个值>，
     否则任何人拿到 Worker 域名都能刷 GitHub Actions（每分钟打一次就是一天 1440 次运行）。 */
  async fetch(request, env) {
    const url = new URL(request.url);
    if (env.TRIGGER_KEY && url.searchParams.get("key") !== env.TRIGGER_KEY) {
      return new Response("forbidden\n", { status: 403 });
    }
    const mode = url.searchParams.get("mode");
    if (mode && mode !== "full") {
      return new Response("mode 只支持 full（增量不需要带参数）\n", { status: 400 });
    }
    try {
      const s = await dispatch(env, mode);
      return new Response(`dispatched ${s}${mode ? ` (${mode})` : ""}\n`, { status: 200 });
    } catch (e) {
      return new Response(`${e.message}\n`, { status: 500 });
    }
  },
};
