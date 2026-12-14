const { test } = require("node:test")
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const vm = require("node:vm")
const { stripTypeScriptTypes } = require("node:module")
const { normalizeUsage, countdown } = require("../usage.cjs")
const { BALANCE_URL, normalizeBalance } = require("../deepseek.cjs")
const root = path.resolve(__dirname, "..")
const now = 1_700_000_000_000
const payload = {
  plan_type: "plus",
  rate_limit: {
    primary_window: { used_percent: 38, limit_window_seconds: 18000, reset_at: now / 1000 + 3600 },
    secondary_window: { used_percent: 76, limit_window_seconds: 604800, reset_at: now / 1000 + 86400 },
  },
}

function loadContract() {
  const source = fs.readFileSync(path.join(root, "contract.ts"), "utf8")
    .replace(/^import[^\n]+\n/gm, "").replace("export const Quota =", "module.exports =")
  const context = { module: { exports: {} }, Rpc: { define: (x) => x } }
  vm.runInNewContext(source, context)
  return JSON.parse(JSON.stringify(context.module.exports))
}

async function server(options = {}) {
  let clock = now
  let calls = 0
  let active = { type: "credential", id: "test-account", method: "oauth" }
  let credential = { type: "oauth", methodID: "chatgpt-browser", access: "test-access-token", metadata: { accountId: "test-account-id" } }
  let quotaConnection, quotaCredential
  let deepseekConnection, deepseekCredential
  let handlers
  let handler
  const context = {
    module: { exports: {} },
    Plugin: { define: (x) => x }, Quota: loadContract(), usage: { normalizeUsage },
    deepseek: { BALANCE_URL, normalizeBalance },
    quotaAuth: {
      INTEGRATION_ID: "chatgpt-quota", METHOD_ID: "quota-browser",
      createAuth: () => ({ cancel() {}, authorize() {}, refresh() {} }),
    },
    Buffer, AbortController, AbortSignal, URL,
    Date: class extends Date { static now() { return clock } },
    fetch: async (...args) => {
      calls++
      if (options.fetch) return options.fetch(...args)
      return new Response(JSON.stringify(payload))
    },
  }
  const source = stripTypeScriptTypes(fs.readFileSync(path.join(root, "index.ts"), "utf8"))
    .replace(/^import[^\n]+\n/gm, "").replace("export default", "module.exports =")
  vm.runInNewContext(source, context)
  const dispose = await context.module.exports.setup({
    integration: {
      connection: {
        active: async (id) => id === "chatgpt-quota" ? quotaConnection
          : id === "deepseek" ? deepseekConnection : active,
        resolve: async (connection) => connection?.id === deepseekConnection?.id ? deepseekCredential
          : connection?.id === quotaConnection?.id ? quotaCredential : credential,
      },
      transform: async (callback) => callback({
        method: { update() {} }, update: (_id, edit) => edit({}),
      }),
      oauth: {
        connect: async ({ integrationID }) => {
          assert.equal(integrationID, "chatgpt-quota")
          return { attemptID: "test-attempt", url: "https://auth.openai.com/oauth/authorize", instructions: "test" }
        },
        status: async () => ({ status: "complete" }),
        cancel: async () => {},
      },
    },
    rpc: { register: async (_rpc, methods) => { handlers = methods; handler = methods.read } },
  })
  return {
    read: () => handler({}),
    calls: () => calls,
    advance: (ms) => { clock += ms },
    setAccount: (value) => { active = value },
    setCredential: (value) => { credential = value },
    setQuota: (value, connection = { type: "credential", method: "oauth", id: "quota-account" }) => {
      quotaCredential = value
      quotaConnection = connection
    },
    setDeepSeek: (value, connection = { type: "credential", method: "key", id: "deepseek-account" }) => {
      deepseekCredential = value
      deepseekConnection = connection
    },
    readDeepSeek: () => handlers.readDeepSeek({}),
    active: () => active,
    methods: () => handlers,
    dispose,
  }
}

test("normalizes used percent to remaining, reset seconds to milliseconds", () => {
  const result = normalizeUsage(payload, now)
  assert.equal(result.status, "ok")
  assert.deepEqual(result.windows, [
    { label: "5小时额度", remaining: 62, resetAt: now + 3600000 },
    { label: "周额度", remaining: 24, resetAt: now + 86400000 },
  ])
})

test("missing data is unavailable, not falsely 100% remaining", () => {
  for (const value of [null, {}, { rate_limit: { primary_window: { used_percent: "38" } } }]) {
    assert.equal(normalizeUsage(value, now).status, "unavailable")
    assert.deepEqual(normalizeUsage(value, now).windows, [])
  }
})

test("clamps percentages and supports relative and unknown reset times", () => {
  const result = normalizeUsage({ rate_limit: {
    primary_window: { used_percent: 120, reset_after_seconds: 90 },
    secondary_window: { used_percent: -10 },
  } }, now)
  assert.equal(result.windows[0].remaining, 0)
  assert.equal(result.windows[0].resetAt, now + 90000)
  assert.equal(result.windows[1].remaining, 100)
  assert.equal(result.windows[1].resetAt, null)
})

test("additional model limits are distinct from main subscription limits", () => {
  const result = normalizeUsage({ ...payload, additional_rate_limits: [{
    limit_name: "Model X", rate_limit: { primary_window: { used_percent: 50, limit_window_seconds: 18000 } },
  }] }, now)
  assert.equal(result.windows[2].label, "Model X · 5小时额度")
})

test("countdown handles boundaries without inventing reset allowance", () => {
  assert.equal(countdown(now + 90061000, now), "1天 01:01:01 后重置")
  assert.equal(countdown(now + 1, now), "00:00:01 后重置")
  assert.equal(countdown(now, now), "等待额度更新")
  assert.equal(countdown(now - 1000, now), "等待额度更新")
  assert.equal(countdown(null, now), "重置时间未知")
})

test("GUI/server RPC contracts and countdown implementations match", () => {
  let guiContract
  const context = {
    module: { exports: {} },
    require: (name) => name === "@opencode/plugin/gui" ? { Plugin: { define: (x) => x } }
      : name === "@opencode/plugin/rpc" ? { Rpc: { define: (x) => { guiContract = x; return x } } } : {},
  }
  vm.runInNewContext(fs.readFileSync(path.join(root, "gui-experimental.cjs"), "utf8"), context)
  assert.deepEqual(JSON.parse(JSON.stringify(guiContract)), loadContract())
  for (const value of [null, now - 1, now, now + 1, now + 90061000]) {
    assert.equal(context.countdown(value, now), countdown(value, now))
  }
})

test("server caches data for 60 seconds and deduplicates concurrent requests", async () => {
  const api = await server()
  const results = await Promise.all([api.read(), api.read(), api.read()])
  assert.equal(api.calls(), 1)
  assert.equal(results[0].status, "ok")
  await api.read()
  assert.equal(api.calls(), 1)
  api.advance(60001)
  await api.read()
  assert.equal(api.calls(), 2)
  api.dispose()
})

test("only queries the fixed HTTPS endpoint and never returns credentials", async () => {
  const api = await server({ fetch: async (url, init) => {
    assert.equal(url, "https://chatgpt.com/backend-api/wham/usage")
    assert.equal(init.method, "GET")
    assert.equal(init.redirect, "error")
    assert.equal(init.headers.Authorization, "Bearer test-access-token")
    assert.equal(init.headers["ChatGPT-Account-Id"], "test-account-id")
    return new Response(JSON.stringify({ ...payload, access_token: "NEVER-EXPOSE", account_id: "NEVER-EXPOSE" }))
  } })
  const result = await api.read()
  assert.equal(result.status, "ok")
  assert.doesNotMatch(JSON.stringify(result), /NEVER-EXPOSE|test-access-token|test-account-id|Authorization/)
  api.dispose()
})

test("logged-out and API-key accounts do not trigger quota requests", async () => {
  const api = await server()
  for (const account of [null, { type: "credential", id: "key", method: "key" }, { type: "env" }]) {
    api.setAccount(account)
    assert.equal((await api.read()).status, "not-connected")
  }
  assert.equal(api.calls(), 0)
  api.dispose()
})

test("a switched account does not reuse another account's cache", async () => {
  const api = await server()
  await api.read()
  api.setAccount({ type: "credential", id: "other-account", method: "oauth" })
  await api.read()
  assert.equal(api.calls(), 2)
  api.dispose()
})

test("an account switch during fetch suppresses the old account's result", async () => {
  let finish
  const api = await server({ fetch: () => new Promise((resolve) => { finish = resolve }) })
  const result = api.read()
  await new Promise(setImmediate)
  api.setAccount({ type: "credential", id: "other-account", method: "oauth" })
  finish(new Response(JSON.stringify(payload)))
  assert.equal((await result).status, "account-changed")
  api.dispose()
})

test("rate limiting backs off five minutes without returning the raw error body", async () => {
  const api = await server({ fetch: () => new Response("sensitive error body", { status: 429 }) })
  assert.equal((await api.read()).status, "error")
  api.advance(60001)
  const result = await api.read()
  assert.equal(api.calls(), 1)
  assert.doesNotMatch(JSON.stringify(result), /sensitive/)
  api.advance(240000)
  await api.read()
  assert.equal(api.calls(), 2)
  api.dispose()
})

test("network/invalid-JSON errors are sanitized", async () => {
  const api = await server({ fetch: () => { throw Error("secret-token") } })
  const result = await api.read()
  assert.equal(result.status, "error")
  assert.doesNotMatch(JSON.stringify(result), /secret-token/)
  api.dispose()
  const invalid = await server({ fetch: () => new Response("not-json") })
  assert.equal((await invalid.read()).status, "error")
  invalid.dispose()
})

test("unauthorized and forbidden responses are displayed as errors, not stale quota", async () => {
  for (const status of [401, 403]) {
    const api = await server({ fetch: () => new Response("not displayed", { status }) })
    const result = await api.read()
    assert.equal(result.status, "error")
    assert.equal(result.windows.length, 0)
    assert.doesNotMatch(result.message, /登录已失效|请重新登录/)
    api.dispose()
  }
})

test("new token-sharing login is not sent to the legacy endpoint or reported as expired", async () => {
  const api = await server()
  api.setCredential({
    type: "oauth", methodID: "chatgpt-token-sharing", access: "new-token",
    expires: now + 3600000, metadata: { clientID: "test-client" },
  })
  const result = await api.read()
  assert.equal(result.status, "needs-auth")
  assert.equal(result.windows.length, 0)
  assert.doesNotMatch(result.message, /登录已失效|请重新登录/)
  assert.equal(api.calls(), 0)
  api.dispose()
})

test("unknown OAuth methods are not assumed compatible with legacy quota", async () => {
  const api = await server()
  api.setCredential({ type: "oauth", methodID: "future-login", access: "future-token" })
  assert.equal((await api.read()).status, "needs-auth")
  assert.equal(api.calls(), 0)
  api.dispose()
})

test("independent quota OAuth restores usage without switching the model connection", async () => {
  const api = await server()
  api.setCredential({ type: "oauth", methodID: "chatgpt-token-sharing", access: "modern-model-token" })
  api.setQuota({
    type: "oauth", methodID: "quota-browser", access: "independent-quota-token",
    metadata: { modelCredentialID: "test-account", accountID: "quota-routing", email: "same@example.com" },
  })
  const before = api.active()
  const result = await api.read()
  assert.equal(result.status, "ok")
  assert.equal(result.windows[0].remaining, 62)
  assert.equal(result.account, "sa***@example.com")
  assert.match(result.source, /非每应用限额/)
  assert.equal(api.active(), before)
  assert.doesNotMatch(JSON.stringify(result), /modern-model-token|independent-quota-token|quota-routing/)
  api.dispose()
})

test("independent quota credentials are bound to the model login and not reused after an account switch", async () => {
  const api = await server()
  api.setCredential({ type: "oauth", methodID: "chatgpt-token-sharing", access: "modern" })
  api.setQuota({
    type: "oauth", methodID: "quota-browser", access: "quota-token",
    metadata: { modelCredentialID: "different-account" },
  })
  assert.equal((await api.read()).status, "needs-auth")
  assert.equal(api.calls(), 0)
  api.dispose()
})

test("authorization RPC targets only the dedicated integration", async () => {
  const api = await server()
  const before = api.active()
  const started = await api.methods().begin({})
  assert.equal(started.status, "pending")
  assert.equal(new URL(started.url).origin, "https://auth.openai.com")
  assert.equal((await api.methods().authStatus({})).status, "complete")
  assert.equal(api.active(), before)
  api.dispose()
})

test("legacy metadata accountID spelling supplies the account routing header", async () => {
  const api = await server({ fetch: async (_url, init) => {
    assert.equal(init.headers["ChatGPT-Account-Id"], "legacy-routing-id")
    return new Response(JSON.stringify(payload))
  } })
  api.setCredential({
    type: "oauth", methodID: "chatgpt-headless", access: "legacy-token",
    metadata: { accountID: "legacy-routing-id" },
  })
  assert.equal((await api.read()).status, "ok")
  api.dispose()
})

test("normalizes DeepSeek balances without converting currencies or exposing extra fields", () => {
  const result = normalizeBalance({ balance_infos: [
    { currency: "CNY", total_balance: "12.50", key: "secret" },
    { currency: "USD", total_balance: "0.30" },
    { currency: "EUR", total_balance: "90" },
  ] }, now)
  assert.equal(result.status, "ok")
  assert.deepEqual(result.balances, [
    { currency: "CNY", total: "12.50" }, { currency: "USD", total: "0.30" },
  ])
  assert.doesNotMatch(JSON.stringify(result), /secret|EUR/)
  for (const data of [null, {}, { balance_infos: [{ currency: "CNY", total_balance: "NaN" }] }]) {
    assert.equal(normalizeBalance(data).status, "unavailable")
  }
})

test("DeepSeek reads only its active key, caches requests, and does not affect ChatGPT credentials", async () => {
  const api = await server({ fetch: async (url, init) => {
    assert.equal(url, "https://api.deepseek.com/user/balance")
    assert.equal(init.method, "GET")
    assert.equal(init.redirect, "error")
    assert.equal(init.headers.Authorization, "Bearer fake-deepseek-key")
    return new Response(JSON.stringify({ is_available: true,
      balance_infos: [{ currency: "CNY", total_balance: "18.00", topped_up_balance: "5.00" }] }))
  } })
  const model = api.active()
  api.setDeepSeek({ type: "key", key: "fake-deepseek-key" })
  const [first, second] = await Promise.all([api.readDeepSeek(), api.readDeepSeek()])
  assert.equal(api.calls(), 1)
  assert.equal(first.status, "ok")
  assert.equal(first.balances[0].total, "18.00")
  assert.deepEqual(first, second)
  assert.equal(api.active(), model)
  assert.doesNotMatch(JSON.stringify(first), /fake-deepseek-key|topped_up_balance/)
  await api.readDeepSeek()
  assert.equal(api.calls(), 1)
  api.advance(60001)
  await api.readDeepSeek()
  assert.equal(api.calls(), 2)
  api.dispose()
})

test("DeepSeek missing key and authorization failures never show a fabricated zero balance", async () => {
  const api = await server({ fetch: () => new Response("do not leak", { status: 401 }) })
  assert.equal((await api.readDeepSeek()).status, "not-connected")
  api.setDeepSeek({ type: "key", key: "secret" })
  const result = await api.readDeepSeek()
  assert.equal(result.status, "error")
  assert.equal(result.balances.length, 0)
  assert.doesNotMatch(JSON.stringify(result), /secret|do not leak/)
  api.dispose()
})

test("DeepSeek account switch suppresses stale in-flight balance", async () => {
  let finish
  const api = await server({ fetch: () => new Promise((resolve) => { finish = resolve }) })
  api.setDeepSeek({ type: "key", key: "old" })
  const old = api.readDeepSeek()
  await new Promise(setImmediate)
  api.setDeepSeek({ type: "key", key: "new" }, { type: "credential", method: "key", id: "new-account" })
  finish(new Response(JSON.stringify({ balance_infos: [{ currency: "CNY", total_balance: "99" }] })))
  assert.equal((await old).status, "account-changed")
  api.dispose()
})
