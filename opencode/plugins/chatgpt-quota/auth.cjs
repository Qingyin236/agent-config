const http = require("node:http")
const { randomBytes, createHash, timingSafeEqual } = require("node:crypto")

// Public Codex OAuth client, also used by OpenCode's built-in legacy Codex login.
const CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
const AUTH_ORIGIN = "https://auth.openai.com"
const INTEGRATION_ID = "chatgpt-quota"
const METHOD_ID = "quota-browser"

function claims(token) {
  try { return JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString("utf8")) }
  catch { return {} }
}

function metadata(tokens, previous = {}) {
  const id = claims(tokens.id_token || "")
  const access = claims(tokens.access_token || "")
  return {
    ...previous,
    ...(typeof id.email === "string" ? { email: id.email.slice(0, 254) } : {}),
    accountID: id.chatgpt_account_id || id["https://api.openai.com/auth"]?.chatgpt_account_id
      || access.chatgpt_account_id || access["https://api.openai.com/auth"]?.chatgpt_account_id
      || previous.accountID || "",
  }
}

function createAuth(options = {}) {
  const request = options.fetch || globalThis.fetch
  const ports = options.ports || [1455, 1457]
  const timeoutMs = options.timeoutMs || 600_000
  const now = options.now || Date.now
  let pending

  async function tokenRequest(form, signal) {
    const response = await request(`${AUTH_ORIGIN}/oauth/token`, {
      method: "POST",
      redirect: "error",
      signal: AbortSignal.any([signal || new AbortController().signal, AbortSignal.timeout(30_000)]),
      headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
      body: new URLSearchParams({ ...form, client_id: CLIENT_ID }).toString(),
    })
    if (!response.ok) {
      await response.body?.cancel()
      throw Error(`额度授权请求失败（HTTP ${response.status}），请重试独立额度授权`)
    }
    const result = await response.json()
    if (typeof result.access_token !== "string" || !result.access_token) {
      throw Error("额度授权返回的数据不完整")
    }
    return result
  }

  function asCredential(tokens, previous = {}) {
    const refresh = tokens.refresh_token || previous.refresh
    if (typeof refresh !== "string" || !refresh) throw Error("额度授权未返回续期凭据，请重新授权")
    return {
      type: "oauth", methodID: METHOD_ID, access: tokens.access_token, refresh,
      expires: now() + (Number.isFinite(tokens.expires_in) && tokens.expires_in > 0 ? tokens.expires_in : 3600) * 1000,
      metadata: metadata(tokens, previous.metadata),
    }
  }

  async function authorize(modelCredentialID, lifetime) {
    if (!modelCredentialID) throw Error("请先连接用于模型调用的 ChatGPT 账号")
    if (pending) pending.cancel()
    const controller = new AbortController()
    const verifier = randomBytes(32).toString("base64url")
    const challenge = createHash("sha256").update(verifier).digest("base64url")
    const state = randomBytes(32).toString("base64url")
    let resolve, reject, timer, finished = false, handling = false
    const completed = new Promise((yes, no) => { resolve = yes; reject = no })
    // The host may cancel before it starts awaiting the callback.
    void completed.catch(() => {})
    let server
    const record = { cancel: () => finish(Error("额度授权已取消")) }
    const onAbort = () => record.cancel()
    const finish = (error, value) => {
      if (finished) return
      finished = true
      clearTimeout(timer)
      lifetime?.removeEventListener("abort", onAbort)
      controller.abort()
      server?.close()
      server?.closeAllConnections?.()
      if (pending === record) pending = undefined
      if (error) reject(error)
      else resolve(value)
    }
    const send = (res, status, text) => {
      res.writeHead(status, {
        "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'none'",
        Connection: "close",
      })
      res.end(`<!doctype html><meta charset="utf-8"><title>OpenCode 额度授权</title><p>${text}</p>`)
    }
    let port
    for (const preferred of ports) {
      server = http.createServer(async (req, res) => {
        try {
          const url = new URL(req.url || "/", "http://localhost")
          if (req.method !== "GET" || url.pathname !== "/auth/callback") {
            send(res, 404, "Not found")
            return
          }
          const received = Buffer.from(url.searchParams.get("state") || "")
          const expected = Buffer.from(state)
          if (received.length !== expected.length || !timingSafeEqual(received, expected)) {
            send(res, 400, "授权状态不匹配。请返回 OpenCode 重新发起授权。")
            return
          }
          if (handling || finished) { send(res, 409, "此授权已处理，请返回 OpenCode。"); return }
          if (url.searchParams.has("error")) {
            send(res, 400, "授权未完成。当前模型登录没有改变。")
            setImmediate(() => finish(Error("额度授权未获批准")))
            return
          }
          const code = url.searchParams.get("code")
          if (!code) { send(res, 400, "缺少授权码，请返回 OpenCode 重试。"); return }
          handling = true
          const tokens = await tokenRequest({
            grant_type: "authorization_code", code,
            redirect_uri: `http://localhost:${port}/auth/callback`, code_verifier: verifier,
          }, controller.signal)
          const credential = asCredential(tokens, { metadata: { modelCredentialID } })
          // Close only after the browser receives its response.
          res.once("finish", () => finish(undefined, credential))
          send(res, 200, "额度查询授权成功。请返回 OpenCode；当前模型账号未切换。")
        } catch {
          if (!res.headersSent) send(res, 400, "额度授权失败，请返回 OpenCode 重试。")
          setImmediate(() => finish(Error("额度授权交换失败，请重新授权")))
        }
      })
      try {
        await new Promise((yes, no) => {
          server.once("error", no)
          server.listen(preferred, "localhost", () => { server.removeListener("error", no); yes() })
        })
        port = server.address().port
        break
      } catch (error) {
        server.close()
        if (error.code !== "EADDRINUSE") throw Error("无法启动本地额度授权回调")
      }
    }
    if (port === undefined) throw Error("授权需要本地端口1455或1457；端口被占用，请稍后重试")
    pending = record
    timer = setTimeout(() => finish(Error("额度授权已超时，请重新发起")), timeoutMs)
    timer.unref?.()
    lifetime?.addEventListener("abort", onAbort, { once: true })
    if (lifetime?.aborted) onAbort()
    const url = new URL(`${AUTH_ORIGIN}/oauth/authorize`)
    url.search = new URLSearchParams({
      response_type: "code", client_id: CLIENT_ID,
      redirect_uri: `http://localhost:${port}/auth/callback`,
      scope: "openid profile email offline_access",
      code_challenge: challenge, code_challenge_method: "S256", state,
      id_token_add_organizations: "true", codex_cli_simplified_flow: "true", originator: "opencode",
    }).toString()
    return {
      mode: "auto", url: url.href,
      instructions: "请用与当前模型相同的 ChatGPT 账号完成独立额度授权。不会切换模型账号。",
      // The Promise SDK expects the auto callback to BE a Promise, not a function.
      expiresAt: now() + timeoutMs, callback: completed,
    }
  }

  return {
    authorize,
    refresh: async (credential, signal) => asCredential(
      await tokenRequest({ grant_type: "refresh_token", refresh_token: credential.refresh }, signal), credential,
    ),
    cancel: () => pending?.cancel(),
  }
}

module.exports = { createAuth, INTEGRATION_ID, METHOD_ID }
