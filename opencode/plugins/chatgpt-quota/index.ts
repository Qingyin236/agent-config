import { Plugin } from "@opencode/plugin"
import { Quota } from "./contract"
import usage from "./usage.cjs"
import quotaAuth from "./auth.cjs"
import deepseek from "./deepseek.cjs"

const USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
const INTERVAL = 60_000

export default Plugin.define({
  id: "chatgpt-quota",
  async setup(ctx) {
    let cached: any
    let cachedConnection = ""
    let nextFetch = 0
    let pending: { key: string; task: Promise<any> } | undefined
    const lifetime = new AbortController()
    const auth = quotaAuth.createAuth()
    let attemptID: string | undefined
    let deepseekCache: any
    let deepseekKey = ""
    let deepseekNextFetch = 0
    let deepseekPending: { key: string; task: Promise<any> } | undefined

    // A separate integration keeps quota OAuth completely independent of model OAuth.
    await ctx.integration.transform((editor) => {
      editor.method.update({
        integrationID: quotaAuth.INTEGRATION_ID,
        method: { id: quotaAuth.METHOD_ID, type: "oauth", label: "连接 ChatGPT 额度（不切换模型账号）" },
        authorize: async () => {
          const model = await ctx.integration.connection.active("openai")
          if (model?.type !== "credential" || model.method !== "oauth") throw Error("请先通过 ChatGPT 连接 OpenAI")
          return auth.authorize(model.id, lifetime.signal)
        },
        refresh: async (credential) => auth.refresh(credential, lifetime.signal),
        label: (credential) => typeof credential.metadata?.email === "string"
          ? `额度查询 · ${credential.metadata.email}` : "ChatGPT 独立额度查询",
      })
      editor.update(quotaAuth.INTEGRATION_ID, (entry) => { entry.name = "ChatGPT 额度查询（独立授权）" })
    })

    function failure(status: string, message: string) {
      return { status, message, plan: "", windows: [], updatedAt: 0 }
    }

    async function read() {
      // Use the active OpenCode connection; never copy credentials or refresh tokens independently.
      const connection = await ctx.integration.connection.active("openai")
      if (!connection || connection.type !== "credential" || connection.method !== "oauth") {
        cached = undefined
        cachedConnection = ""
        return failure("not-connected", "请在 OpenCode 中通过 ChatGPT 登录 OpenAI")
      }
      let source = connection
      let sourceIntegration = "openai"
      let credential = await ctx.integration.connection.resolve(connection)
      if (!credential || credential.type !== "oauth" || !credential.access) {
        return failure("auth-error", "无法读取当前 ChatGPT 授权，请检查 OpenAI 连接状态")
      }
      let independent = false
      if (credential.methodID !== "chatgpt-browser" && credential.methodID !== "chatgpt-headless") {
        const quotaConnection = await ctx.integration.connection.active(quotaAuth.INTEGRATION_ID)
        if (quotaConnection?.type !== "credential" || quotaConnection.method !== "oauth") {
          return failure("needs-auth", "请连接独立额度授权；当前模型登录保持不变")
        }
        credential = await ctx.integration.connection.resolve(quotaConnection)
        if (credential?.type !== "oauth" || credential.methodID !== quotaAuth.METHOD_ID) {
          return failure("needs-auth", "独立额度授权不可用，请重新连接额度")
        }
        if (credential.metadata?.modelCredentialID !== connection.id) {
          return failure("needs-auth", "模型账号已更换，请为当前账号重新连接额度（不会混用其他账号）")
        }
        source = quotaConnection
        sourceIntegration = quotaAuth.INTEGRATION_ID
        independent = true
      }
      const key = `${connection.id}:${source.id}`
      if (cachedConnection !== key) {
        cached = undefined
        nextFetch = 0
        cachedConnection = key
      }
      if (cached && Date.now() < nextFetch) return cached
      if (pending?.key === key) return pending.task

      const task = (async () => {
        let result
        let retryAfter = INTERVAL
        try {
          let accountID = credential.metadata?.accountID ?? credential.metadata?.accountId
          // Only decode the account-routing claim. Never return or log token contents.
          if (typeof accountID !== "string") {
            try {
              const claims = JSON.parse(Buffer.from(credential.access.split(".")[1], "base64url").toString("utf8"))
              accountID = claims.chatgpt_account_id
                ?? claims["https://api.openai.com/auth"]?.chatgpt_account_id
                ?? claims.organizations?.[0]?.id
            } catch { /* Some OAuth tokens are opaque; the routing header is optional. */ }
          }
          const headers: Record<string, string> = {
            Authorization: `Bearer ${credential.access}`,
            Accept: "application/json",
            "User-Agent": "OpenCode-ChatGPT-Quota/1.0",
          }
          if (typeof accountID === "string" && accountID) headers["ChatGPT-Account-Id"] = accountID
          const response = await fetch(USAGE_URL, {
            method: "GET",
            headers,
            redirect: "error", // Never forward a bearer token to a redirect target.
            signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(15_000)]),
          })
          if (response.ok) {
            result = usage.normalizeUsage(await response.json())
            if (independent) {
              const email = credential.metadata?.email
              result.account = typeof email === "string" ? email.replace(/^(.{1,2}).*(@.*)$/, "$1***$2") : "独立授权账号"
              result.source = "Codex账户额度（非每应用限额）"
            }
          } else {
            await response.body?.cancel()
            if (response.status === 429) retryAfter = 5 * INTERVAL
            result = failure("error", response.status === 401 ? "额度接口未接受当前授权（HTTP 401），请查看官方用量；不代表模型登录失效"
              : response.status === 403 ? "用量接口拒绝访问，请查看官方用量页"
              : response.status === 429 ? "查询过于频繁，5分钟后自动重试"
              : `额度查询失败（HTTP ${response.status}）`)
          }
        } catch {
          result = failure("error", "额度查询失败，请检查网络或稍后重试")
        }
        // Don't allow an old account's in-flight response to populate a new account's cache.
        const current = await ctx.integration.connection.active("openai")
        const currentSource = await ctx.integration.connection.active(sourceIntegration)
        if (current?.type !== "credential" || current.id !== connection.id
          || currentSource?.type !== "credential" || currentSource.id !== source.id) {
          return failure("account-changed", "账号已切换，请刷新额度")
        }
        if (cachedConnection === key) {
          cached = result
          nextFetch = Date.now() + retryAfter
        }
        return result
      })()
      pending = { key, task }
      try { return await task } finally { if (pending?.task === task) pending = undefined }
    }

    function deepseekFailure(status: string, message: string) {
      return { status, message, balances: [], updatedAt: 0 }
    }

    async function readDeepSeek() {
      const connection = await ctx.integration.connection.active("deepseek")
      if (!connection || connection.type !== "credential" || connection.method !== "key") {
        deepseekCache = undefined
        deepseekKey = ""
        return deepseekFailure("not-connected", "未连接 DeepSeek API")
      }
      const key = connection.id
      if (key !== deepseekKey) {
        deepseekCache = undefined
        deepseekNextFetch = 0
        deepseekKey = key
      }
      if (deepseekCache && Date.now() < deepseekNextFetch) return deepseekCache
      if (deepseekPending?.key === key) return deepseekPending.task
      const task = (async () => {
        let result
        let retryAfter = INTERVAL
        try {
          const credential = await ctx.integration.connection.resolve(connection)
          if (!credential || credential.type !== "key" || !credential.key) {
            result = deepseekFailure("not-connected", "DeepSeek API 密钥不可用")
          } else {
            const response = await fetch(deepseek.BALANCE_URL, {
              method: "GET",
              headers: { Authorization: `Bearer ${credential.key}`, Accept: "application/json" },
              redirect: "error",
              signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(15_000)]),
            })
            if (response.ok) result = deepseek.normalizeBalance(await response.json())
            else {
              await response.body?.cancel()
              if (response.status === 429) retryAfter = 5 * INTERVAL
              result = deepseekFailure("error", response.status === 401 || response.status === 403
                ? "DeepSeek 余额接口未接受当前密钥"
                : response.status === 429 ? "DeepSeek 查询过于频繁，稍后重试"
                : `DeepSeek 余额查询失败（HTTP ${response.status}）`)
            }
          }
        } catch {
          result = deepseekFailure("error", "DeepSeek 余额查询失败，请检查网络")
        }
        const current = await ctx.integration.connection.active("deepseek")
        if (current?.type !== "credential" || current.id !== key) {
          return deepseekFailure("account-changed", "DeepSeek 账号已切换，请刷新")
        }
        if (deepseekKey === key) {
          deepseekCache = result
          deepseekNextFetch = Date.now() + retryAfter
        }
        return result
      })()
      deepseekPending = { key, task }
      try { return await task } finally { if (deepseekPending?.task === task) deepseekPending = undefined }
    }

    await ctx.rpc.register(Quota, {
      read: async () => {
        try { return await read() }
        catch { return failure("error", "暂时无法读取 OpenCode 登录状态") }
      },
      readDeepSeek: async () => {
        try { return await readDeepSeek() }
        catch { return deepseekFailure("error", "暂时无法读取 DeepSeek 连接状态") }
      },
      begin: async () => {
        try {
          if (attemptID) {
            try { await ctx.integration.oauth.cancel({ integrationID: quotaAuth.INTEGRATION_ID, attemptID }) } catch {}
            auth.cancel()
          }
          const result = await ctx.integration.oauth.connect({
            integrationID: quotaAuth.INTEGRATION_ID, methodID: quotaAuth.METHOD_ID,
          })
          const attempt = result.data ?? result
          const url = new URL(attempt.url)
          if (url.origin !== "https://auth.openai.com") throw Error("Unexpected authorization origin")
          attemptID = attempt.attemptID
          return { status: "pending", url: url.href, message: attempt.instructions }
        } catch {
          auth.cancel()
          attemptID = undefined
          return { status: "failed", url: "", message: "无法启动独立额度授权，请检查1455/1457端口是否被占用" }
        }
      },
      authStatus: async () => {
        if (!attemptID) return { status: "idle", message: "" }
        try {
          const result = await ctx.integration.oauth.status({
            integrationID: quotaAuth.INTEGRATION_ID, attemptID,
          })
          const status = (result.data ?? result).status
          if (status === "complete") {
            cached = undefined
            nextFetch = 0
            attemptID = undefined
            return { status, message: "额度授权已完成，模型账号未切换" }
          }
          if (status === "failed" || status === "expired") {
            auth.cancel()
            attemptID = undefined
            return { status, message: "额度授权未完成或已超时，请重试" }
          }
          return { status: "pending", message: "请在官方页面完成授权" }
        } catch {
          return { status: "failed", message: "无法确认额度授权状态，请重试" }
        }
      },
      cancel: async () => {
        if (attemptID) {
          try { await ctx.integration.oauth.cancel({ integrationID: quotaAuth.INTEGRATION_ID, attemptID }) } catch {}
        }
        auth.cancel()
        attemptID = undefined
        return { status: "idle", message: "已取消额度授权，模型登录未改变" }
      },
    })
    return () => { lifetime.abort(); auth.cancel() }
  },
})
