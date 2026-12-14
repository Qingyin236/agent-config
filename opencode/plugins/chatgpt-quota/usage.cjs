// Pure helpers. This module never handles login credentials.
function normalizeUsage(payload, now = Date.now()) {
  const windows = []
  function add(limit, prefix = "") {
    if (!limit || typeof limit !== "object") return
    for (const key of ["primary_window", "secondary_window"]) {
      const window = limit[key]
      if (!window || typeof window.used_percent !== "number" || !Number.isFinite(window.used_percent)) continue
      const seconds = window.limit_window_seconds
      const period = seconds === 604800 ? "周额度" : seconds === 18000 ? "5小时额度"
        : Number.isFinite(seconds) && seconds > 0 ? `${+(seconds / 3600).toFixed(1)}小时额度`
        : key === "primary_window" ? "主额度" : "次额度"
      const resetAt = Number.isFinite(window.reset_at) && window.reset_at > 0 ? window.reset_at * 1000
        : Number.isFinite(window.reset_after_seconds) && window.reset_after_seconds >= 0
          ? now + window.reset_after_seconds * 1000 : null
      windows.push({
        label: prefix ? `${prefix} · ${period}` : period,
        remaining: Math.max(0, Math.min(100, 100 - window.used_percent)),
        resetAt,
      })
    }
  }
  add(payload?.rate_limit)
  if (Array.isArray(payload?.additional_rate_limits)) {
    for (const item of payload.additional_rate_limits) {
      add(item.rate_limit, String(item.limit_name || item.metered_feature || "其他额度").slice(0, 80))
    }
  }
  return {
    status: windows.length ? "ok" : "unavailable",
    message: windows.length ? "" : "接口未返回可识别的额度，请查看官方用量页",
    plan: typeof payload?.plan_type === "string" ? payload.plan_type.slice(0, 40) : "",
    windows,
    updatedAt: now,
  }
}

function countdown(resetAt, now = Date.now()) {
  if (!Number.isFinite(resetAt) || resetAt <= 0) return "重置时间未知"
  const seconds = Math.ceil((resetAt - now) / 1000)
  if (seconds <= 0) return "等待额度更新"
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor(seconds % 86400 / 3600)
  const minutes = Math.floor(seconds % 3600 / 60)
  const rest = seconds % 60
  return `${days ? `${days}天 ` : ""}${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")} 后重置`
}

module.exports = { normalizeUsage, countdown }
