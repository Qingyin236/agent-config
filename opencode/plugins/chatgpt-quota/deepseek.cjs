const BALANCE_URL = "https://api.deepseek.com/user/balance"

function normalizeBalance(payload, updatedAt = Date.now()) {
  if (!payload || !Array.isArray(payload.balance_infos)) {
    return { status: "unavailable", message: "余额数据暂不可用", balances: [], updatedAt: 0 }
  }
  const balances = payload.balance_infos.flatMap((item) => {
    if (!item || !["CNY", "USD"].includes(item.currency)
      || typeof item.total_balance !== "string"
      || !/^\d+(?:\.\d+)?$/.test(item.total_balance)
      || !Number.isFinite(Number(item.total_balance))) return []
    return [{ currency: item.currency, total: item.total_balance }]
  })
  if (!balances.length) return { status: "unavailable", message: "余额数据暂不可用", balances: [], updatedAt: 0 }
  return { status: "ok", message: "", balances, updatedAt }
}

module.exports = { BALANCE_URL, normalizeBalance }
