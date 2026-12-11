/**
 * iui-每日分享 · 外部定时器
 *
 * 作用：每 10 分钟调一次 GitHub 的 repository_dispatch，触发仓库里的
 * Daily Crawl workflow。GitHub 原生 cron 是 best-effort（会延迟/丢槽），
 * 只有外部定时器能给出稳定的触发节奏。
 *
 * ── 凭据（两种模式，自动选择）────────────────────────────────
 *
 * 1) GitHub App（推荐，永不到期）
 *      GH_APP_ID   App ID，纯数字
 *      GH_APP_KEY  App 的 private key（.pem 全文；换行写成字面 \n 也认）
 *    私钥签出 10 分钟有效期的 JWT → 换 1 小时有效期的 installation token
 *    → 用它 dispatch。token 到期前自动续，不需要任何人工干预。
 *
 * 2) 细粒度 PAT（回退模式，会过期）
 *      GH_TOKEN    权限：Contents = Read and write
 *    细粒度 PAT 没有管理 API，到期只能人工在网页上换，所以仅作兼容保留。
 *
 * 两个都配了就优先用 App；App 调用失败不会自动降级到 PAT（避免掩盖配置错误）。
 *
 * 可选 Secret：TRIGGER_KEY —— 配置后，手动自测入口要求 ?key=<同一个值>
 */

const OWNER = "businiao-pixel";
const REPO = "iui-daily-share";

const API = "https://api.github.com";
const UA = "iui-daily-cron";
const TIMEOUT_MS = 15000;

/* installation token 在 isolate 内复用，省掉每 10 分钟一次的换票请求。
   expires_at 提前 60 秒失效，避免边界上用到刚过期的票。 */
let cache = { token: null, exp: 0, installationId: null };

function b64url(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 1) s += String.fromCharCode(bytes[i]);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function b64urlText(str) {
  return b64url(new TextEncoder().encode(str));
}

/* PEM → DER。兼容两种粘贴方式：完整多行 PEM，以及换行被转义成字面 \n 的单行 */
function pemToDer(pem) {
  const body = String(pem)
    .replace(/\\n/g, "\n")
    .replace(/-----(BEGIN|END)[^-]*-----/g, "")
    .replace(/\s+/g, "");
  if (!body) throw new Error("GH_APP_KEY 内容为空或格式不对");
  const bin = atob(body);
  const der = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) der[i] = bin.charCodeAt(i);
  return der;
}

function ghFetch(url, init) {
  return fetch(url, { ...init, signal: AbortSignal.timeout(TIMEOUT_MS) });
}

/* 用私钥签一个 RS256 JWT（GitHub 要求 iat 回拨、exp 不超过 10 分钟） */
async function makeJwt(appId, pem) {
  const now = Math.floor(Date.now() / 1000);
  const data =
    b64urlText(JSON.stringify({ alg: "RS256", typ: "JWT" })) +
    "." +
    b64urlText(JSON.stringify({ iat: now - 60, exp: now + 540, iss: Number(appId) }));

  const key = await crypto.subtle.importKey(
    "pkcs8",
    pemToDer(pem),
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(data));
  return `${data}.${b64url(new Uint8Array(sig))}`;
}

async function getInstallationId(jwt) {
  if (cache.installationId) return cache.installationId;
  const res = await ghFetch(`${API}/repos/${OWNER}/${REPO}/installation`, {
    headers: { Authorization: `Bearer ${jwt}`, Accept: "application/vnd.github+json", "User-Agent": UA },
  });
  if (!res.ok) {
    const body = (await res.text()).slice(0, 200);
    if (res.status === 401) {
      throw new Error(`App 凭据被拒 401: ${body}（GH_APP_ID 与 GH_APP_KEY 不匹配，或私钥被重新生成过）`);
    }
    if (res.status === 404) {
      throw new Error(`App 未安装 404: ${body}（去 App 设置页 Install 到 ${OWNER}/${REPO}）`);
    }
    throw new Error(`查询 installation 失败 ${res.status}: ${body}`);
  }
  const { id } = await res.json();
  cache.installationId = id;
  return id;
}

async function getInstallToken(env) {
  if (cache.token && Date.now() < cache.exp) return cache.token;

  const jwt = await makeJwt(env.GH_APP_ID, env.GH_APP_KEY);
  const id = await getInstallationId(jwt);
  const res = await ghFetch(`${API}/app/installations/${id}/access_tokens`, {
    method: "POST",
    headers: { Authorization: `Bearer ${jwt}`, Accept: "application/vnd.github+json", "User-Agent": UA },
  });
  if (!res.ok) {
    throw new Error(`换取 installation token 失败 ${res.status}: ${(await res.text()).slice(0, 200)}`);
  }
  const data = await res.json();
  cache.token = data.token;
  cache.exp = new Date(data.expires_at).getTime() - 60000;
  console.log(`installation token 已刷新，${data.expires_at} 到期`);
  return data.token;
}

async function resolveAuth(env) {
  if (env.GH_APP_ID && env.GH_APP_KEY) {
    try {
      return { token: await getInstallToken(env), kind: "app" };
    } catch (e) {
      /* 换票阶段的失败要带上是 App 凭据出的问题，日志里才看得出该改哪个 Secret */
      throw new Error(`[凭据 app] ${e.message}`);
    }
  }
  if (env.GH_TOKEN) return { token: env.GH_TOKEN, kind: "pat" };
  throw new Error("缺少凭据：配置 GH_APP_ID + GH_APP_KEY（推荐），或 GH_TOKEN");
}

async function dispatch(env, mode) {
  const { token, kind } = await resolveAuth(env);
  const res = await ghFetch(`${API}/repos/${OWNER}/${REPO}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "Content-Type": "application/json",
      "User-Agent": UA,
    },
    body: JSON.stringify({
      event_type: "crawl",
      client_payload: mode ? { mode } : {},
    }),
  });
  if (!res.ok) {
    throw new Error(`dispatch ${res.status}（凭据类型 ${kind}）: ${(await res.text()).slice(0, 200)}`);
  }
  return { status: res.status, kind };
}

export default {
  /* Cron 触发：只看结果日志，不阻塞下一次调度 */
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(
      dispatch(env)
        .then((r) => console.log(`dispatched ${r.status} via ${r.kind} @ ${new Date().toISOString()}`))
        .catch((e) => console.error(`dispatch failed: ${e.message}`))
    );
  },

  /* 手动自测：浏览器打开 Worker 地址触发一次；?mode=full 走全量抓取。
     配置了 TRIGGER_KEY 后必须带 ?key=<同一个值>，否则任何人都能刷你的 Actions。 */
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
      const r = await dispatch(env, mode);
      return new Response(`dispatched ${r.status}${mode ? ` (${mode})` : ""} via ${r.kind}\n`, { status: 200 });
    } catch (e) {
      return new Response(`${e.message}\n`, { status: 500 });
    }
  },
};
