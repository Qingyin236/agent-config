const { Plugin, Slot, Style, Command } = require("@opencode/plugin/gui")
const { Rpc } = require("@opencode/plugin/rpc")
const { createSignal, createEffect, onCleanup } = require("solid-js")

const Quota = Rpc.define({
  id: "chatgpt-quota",
  methods: { read: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: {
      type: "object",
      properties: {
        status: { type: "string" }, message: { type: "string" }, plan: { type: "string" },
        updatedAt: { type: "number" },
        account: { type: "string" }, source: { type: "string" },
        windows: { type: "array", items: {
          type: "object",
          properties: {
            label: { type: "string" }, remaining: { type: "number" },
            resetAt: { type: ["number", "null"] },
          },
          required: ["label", "remaining", "resetAt"], additionalProperties: false,
        } },
      },
      required: ["status", "message", "plan", "windows", "updatedAt"],
      additionalProperties: false,
    },
    errors: {},
  },
  readDeepSeek: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: { type: "object", properties: {
      status: { type: "string" }, message: { type: "string" }, updatedAt: { type: "number" },
      balances: { type: "array", items: {
        type: "object", properties: {
          currency: { type: "string" }, total: { type: "string" },
        }, required: ["currency", "total"], additionalProperties: false,
      } },
    }, required: ["status", "message", "balances", "updatedAt"], additionalProperties: false },
    errors: {},
  },
  begin: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: { type: "object", properties: {
      status: { type: "string" }, url: { type: "string" }, message: { type: "string" },
    }, required: ["status", "url", "message"], additionalProperties: false },
    errors: {},
  },
  authStatus: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: { type: "object", properties: {
      status: { type: "string" }, message: { type: "string" },
    }, required: ["status", "message"], additionalProperties: false },
    errors: {},
  },
  cancel: {
    input: { type: "object", properties: {}, additionalProperties: false },
    output: { type: "object", properties: {
      status: { type: "string" }, message: { type: "string" },
    }, required: ["status", "message"], additionalProperties: false },
    errors: {},
  } },
  events: {},
})

function countdown(resetAt, now) {
  if (!Number.isFinite(resetAt) || resetAt <= 0) return "重置时间未知"
  const seconds = Math.ceil((resetAt - now) / 1000)
  if (seconds <= 0) return "等待额度更新"
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor(seconds % 86400 / 3600)
  const minutes = Math.floor(seconds % 3600 / 60)
  const rest = seconds % 60
  return `${days ? `${days}天 ` : ""}${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")} 后重置`
}

module.exports = Plugin.define({
  setup(ctx) {
    const [data, setData] = createSignal(null)
    const [deepseekData, setDeepseekData] = createSignal(null)
    const [loading, setLoading] = createSignal(false)
    const [signingIn, setSigningIn] = createSignal(false)
    const [authMessage, setAuthMessage] = createSignal("")
    let disposed = false
    let pending
    let deepseekPending
    let checkingAuth = false

    function refresh() {
      if (disposed || pending) return pending
      setLoading(true)
      const task = (async () => {
        try {
          const result = await ctx.client.rpc(Quota).read({})
          if (!disposed) setData(result)
        } catch {
          if (!disposed) setData({ status: "error", message: "额度服务暂不可用", windows: [] })
        } finally {
          if (!disposed) setLoading(false)
        }
      })()
      pending = task
      void task.finally(() => { if (pending === task) pending = undefined })
      return task
    }
    function refreshDeepSeek() {
      if (disposed || deepseekPending) return deepseekPending
      const task = (async () => {
        try {
          const result = await ctx.client.rpc(Quota).readDeepSeek({})
          if (!disposed) setDeepseekData(result)
        } catch {
          if (!disposed) setDeepseekData({ status: "error", message: "余额服务暂不可用", balances: [] })
        }
      })()
      deepseekPending = task
      void task.finally(() => { if (deepseekPending === task) deepseekPending = undefined })
      return task
    }
    const refreshAll = () => { void refresh(); void refreshDeepSeek() }

    const openDashboard = () => ctx.system.openExternal("https://chatgpt.com/settings/usage")
    async function connectQuota() {
      if (disposed || signingIn()) return
      setSigningIn(true)
      setAuthMessage("正在启动独立额度授权…")
      try {
        const attempt = await ctx.client.rpc(Quota).begin({})
        if (disposed) return
        if (attempt.status !== "pending") throw Error("Authorization not started")
        const url = new URL(attempt.url)
        if (url.origin !== "https://auth.openai.com") throw Error("Unexpected authorization origin")
        setAuthMessage("请在官方页面用同一个 ChatGPT 账号授权；模型登录不会改变")
        await ctx.system.openExternal(url.href)
      } catch {
        if (!disposed) {
          setSigningIn(false)
          setAuthMessage("无法打开额度授权，请重试或检查本地1455/1457端口")
        }
      }
    }
    async function checkAuth() {
      if (disposed || !signingIn() || checkingAuth) return
      checkingAuth = true
      try {
        const result = await ctx.client.rpc(Quota).authStatus({})
        if (disposed) return
        if (result.status === "complete") {
          setSigningIn(false)
          setAuthMessage("")
          void refresh()
        } else if (["failed", "expired", "idle"].includes(result.status)) {
          setSigningIn(false)
          setAuthMessage(result.message || "额度授权已结束，请重试")
        }
      } catch { /* A transient server disconnect is retried by the next tick. */ }
      finally { checkingAuth = false }
    }
    async function cancelAuth() {
      try { await ctx.client.rpc(Quota).cancel({}) } catch {}
      if (!disposed) {
        setSigningIn(false)
        setAuthMessage("")
        void refresh()
      }
    }
    const onFocus = () => { if (!document.hidden) refreshAll() }
    const poll = setInterval(onFocus, 60_000)
    const authPoll = setInterval(() => void checkAuth(), 3_000)
    document.addEventListener("visibilitychange", onFocus)
    window.addEventListener("focus", onFocus)

    ctx.add(Style, `
      [data-component=chatgpt-quota] {
        display:grid; grid-template-columns:minmax(0, 1fr) auto minmax(0, 1fr);
        align-items:center; gap:8px 14px;
        padding:6px 14px; border-top:1px solid var(--v2-border-border-muted);
        background:var(--v2-background-bg-base); color:var(--v2-text-text-muted);
        font-size:12px; line-height:20px; font-family:var(--font-family-sans);
      }
      [data-component=chatgpt-quota] .cq-label { color:var(--v2-text-text-base); font-weight:530; }
      [data-component=chatgpt-quota] .cq-chatgpt { display:flex; align-items:center; flex-wrap:wrap; gap:6px 14px; min-width:0; }
      [data-component=chatgpt-quota] .cq-deepseek { display:inline-flex; align-items:center; gap:6px; white-space:nowrap; font-variant-numeric:tabular-nums; }
      [data-component=chatgpt-quota] .cq-deepseek .cq-label { color:var(--v2-text-text-base); }
      [data-component=chatgpt-quota] .cq-windows { display:flex; align-items:center; flex-wrap:wrap; gap:6px 16px; }
      [data-component=chatgpt-quota] .cq-window { display:inline-flex; align-items:center; gap:6px; font-variant-numeric:tabular-nums; }
      [data-component=chatgpt-quota] .cq-percent { color:var(--v2-text-text-base); font-weight:530; }
      [data-component=chatgpt-quota] .cq-low { color:var(--v2-state-fg-danger); }
      [data-component=chatgpt-quota] .cq-actions { display:flex; align-items:center; gap:10px; justify-self:end; }
      @media (max-width: 1050px) {
        [data-component=chatgpt-quota] { grid-template-columns:minmax(0,1fr) auto; }
        [data-component=chatgpt-quota] .cq-deepseek { grid-column:1; grid-row:2; }
        [data-component=chatgpt-quota] .cq-actions { grid-column:2; grid-row:1 / span 2; flex-wrap:wrap; justify-content:flex-end; }
      }
      [data-component=chatgpt-quota] button { border:0; background:transparent; color:inherit; cursor:pointer; padding:0 4px; border-radius:4px; }
      [data-component=chatgpt-quota] button:hover { background:var(--v2-overlay-simple-overlay-hover); color:var(--v2-text-text-base); }
      [data-component=chatgpt-quota] button:focus-visible { outline:2px solid var(--v2-border-border-focus); outline-offset:2px; }
      [data-component=chatgpt-quota] button:disabled { opacity:.5; cursor:default; }
    `)

    ctx.add(Command, {
      id: "refresh", title: "刷新 ChatGPT 额度与 DeepSeek 余额", group: "ChatGPT 额度",
      run: refreshAll,
    })
    ctx.add(Command, {
      id: "connect-quota", title: "连接独立 ChatGPT 额度授权", group: "ChatGPT 额度",
      run: connectQuota,
    })

    ctx.add(Slot, {
      at: "window.bottom",
      order: 20,
      render() {
        const root = document.createElement("div")
        root.dataset.component = "chatgpt-quota"
        root.setAttribute("aria-label", "ChatGPT 额度与 DeepSeek API 余额")
        const chatgpt = document.createElement("div")
        chatgpt.className = "cq-chatgpt"
        const label = document.createElement("span")
        label.className = "cq-label"
        const windows = document.createElement("div")
        windows.className = "cq-windows"
        const deepseek = document.createElement("div")
        deepseek.className = "cq-deepseek"
        deepseek.title = "DeepSeek 开放平台 API 账户余额；非聊天网页版额度"
        const actions = document.createElement("div")
        actions.className = "cq-actions"
        const updated = document.createElement("span")
        const sourceLabel = document.createElement("span")
        const connectButton = document.createElement("button")
        connectButton.type = "button"
        connectButton.onclick = connectQuota
        connectButton.title = "独立连接额度查询，不切换当前模型账号；请使用同一个ChatGPT账号"
        const cancelButton = document.createElement("button")
        cancelButton.type = "button"
        cancelButton.textContent = "取消授权"
        cancelButton.onclick = cancelAuth
        const refreshButton = document.createElement("button")
        refreshButton.type = "button"
        refreshButton.textContent = "刷新"
        refreshButton.title = "查询 ChatGPT 额度与 DeepSeek API 余额（服务端最多每60秒请求一次）"
        refreshButton.onclick = refreshAll
        const dashboardButton = document.createElement("button")
        dashboardButton.type = "button"
        dashboardButton.textContent = "官方用量 ↗"
        dashboardButton.onclick = openDashboard
        actions.append(sourceLabel, updated, connectButton, cancelButton, refreshButton, dashboardButton)
        chatgpt.append(label, windows)
        root.append(chatgpt, deepseek, actions)

        const [now, setNow] = createSignal(Date.now())
        const clock = setInterval(() => setNow(Date.now()), 1_000)
        onCleanup(() => clearInterval(clock))
        createEffect(() => {
          const info = data()
          const time = now()
          const busy = loading()
          const signing = signingIn()
          const authorizationMessage = authMessage()
          connectButton.textContent = signing ? "等待授权…" : info?.source ? "重新授权" : "连接额度"
          connectButton.disabled = signing
          cancelButton.hidden = !signing
          sourceLabel.textContent = info?.source ? `${info.account} · ${info.source}` : ""
          sourceLabel.title = "这是独立Codex授权读取的账户额度，不是新版ChatGPT登录的每应用限额；请核对账号"
          label.textContent = info?.plan ? `ChatGPT ${info.plan.toUpperCase()}` : "ChatGPT 额度"
          refreshButton.disabled = busy
          refreshButton.textContent = busy ? "刷新中…" : "刷新"
          const age = info?.updatedAt ? Math.max(0, Math.floor((time - info.updatedAt) / 1000)) : null
          const stale = age !== null && age >= 120
          updated.textContent = stale ? "数据可能已过期" : ""
          updated.title = age === null ? "" : `最后查询：${new Date(info.updatedAt).toLocaleString()}；每60秒自动查询`
          const items = []
          if (authorizationMessage) {
            const message = document.createElement("span")
            message.textContent = authorizationMessage
            items.push(message)
          } else if (info?.status === "ok" && Array.isArray(info.windows) && info.windows.length) {
            for (const window of info.windows) {
              const chip = document.createElement("span")
              chip.className = "cq-window"
              const name = document.createElement("span")
              name.textContent = window.label
              const percent = document.createElement("span")
              percent.className = `cq-percent${window.remaining <= 20 ? " cq-low" : ""}`
              percent.textContent = `剩余 ${+window.remaining.toFixed(1)}%`
              const timer = document.createElement("span")
              timer.textContent = countdown(window.resetAt, time)
              if (window.resetAt) chip.title = `重置时间：${new Date(window.resetAt).toLocaleString()}${stale ? "（旧数据）" : ""}`
              chip.append(name, percent, timer)
              items.push(chip)
            }
          } else {
            const message = document.createElement("span")
            message.textContent = info?.message || "正在查询订阅额度…"
            items.push(message)
          }
          windows.replaceChildren(...items)
          const balance = deepseekData()
          const name = document.createElement("span")
          name.className = "cq-label"
          name.textContent = "DeepSeek 余额"
          const amount = document.createElement("span")
          if (balance?.status === "ok" && balance.balances?.length) {
            amount.textContent = balance.balances.map((item) =>
              `${item.currency === "CNY" ? "¥" : "$"}${item.total}${balance.balances.length > 1 ? ` ${item.currency}` : ""}`
            ).join(" · ")
          } else {
            amount.textContent = balance?.message || "正在查询…"
          }
          deepseek.replaceChildren(name, amount)
        })
        return root
      },
    })

    refreshAll()
    return () => {
      disposed = true
      clearInterval(poll)
      clearInterval(authPoll)
      document.removeEventListener("visibilitychange", onFocus)
      window.removeEventListener("focus", onFocus)
    }
  },
})
