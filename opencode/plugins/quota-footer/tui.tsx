import { createMemo, createSignal, Match, Show, Switch } from "solid-js"
import { useTerminalDimensions } from "@opentui/solid"
import { Database } from "bun:sqlite"
import { execFile, spawn, type ChildProcess } from "node:child_process"
import { accessSync, constants as fsConstants, existsSync, readFileSync, statSync } from "node:fs"
import { homedir } from "node:os"
import { delimiter, join } from "node:path"

interface QuotaFooterOptions {
  /** 定时轮询间隔（毫秒），默认 60000，最小 15000 */
  refreshMs?: number
  /** Gemini Pro (agy CLI) 后台空闲轮询间隔（毫秒），默认 180000，最小 60000 */
  geminiRefreshMs?: number
  /** 对话结束后自动刷新的最小防抖冷却（毫秒），默认 10000 */
  minRefreshGapMs?: number
  /** 自定义 Codex auth.json 路径，默认 ~/.codex/auth.json */
  codexAuthPath?: string
  /** 自定义 agy CLI 可执行文件路径，默认自动探测 AGY_BIN / PATH */
  agyBinPath?: string
  /** 显示标签 */
  plusLabel?: string
  geminiLabel?: string
  openrouterLabel?: string
  /** OpenRouter Management Key（用于 /api/v1/credits 获取精确账户总余额，也支持环境变量 OPENROUTER_MANAGEMENT_KEY） */
  openrouterManagementKey?: string
  /** OpenRouter 普通 API Key（留空时自动从 OpenCode 本地凭据或环境变量 OPENROUTER_API_KEY 读取） */
  openrouterApiKey?: string
  /** 自定义 OpenRouter API 根地址，默认 https://openrouter.ai/api/v1 */
  openrouterBaseUrl?: string
  /** 颜色阈值 */
  plusWarnPercent?: number
  plusDangerPercent?: number
  geminiWarnPercent?: number
  geminiDangerPercent?: number
  openrouterWarnBalance?: number
  openrouterDangerBalance?: number
  /** 模型高亮匹配规则（providerID 小写子串） */
  plusProviders?: string[]
  geminiProviders?: string[]
  openrouterProviders?: string[]
}

interface PlusQuotaState {
  primaryLeft?: number
  secondaryLeft?: number
  primaryResetAt?: number
  secondaryResetAt?: number
  updatedAt?: number
  error?: string
  stale?: boolean
}

interface GeminiQuotaState {
  primaryLeft?: number
  secondaryLeft?: number
  primaryWindow?: "5h" | "7d"
  primaryResetAt?: number
  secondaryResetAt?: number
  updatedAt?: number
  error?: string
  stale?: boolean
}

interface OpenRouterState {
  kind?: "balance" | "usage_only"
  balance?: number
  totalCredits?: number
  totalUsage?: number
  dailyUsage?: number
  updatedAt?: number
  error?: string
  stale?: boolean
}

interface OAuthCred {
  access: string
  accountId?: string
  source: "codex" | "opencode-db" | "opencode-json"
}

const PLACEHOLDER_VALUES = new Set([
  "",
  "YOUR_OPENROUTER_MANAGEMENT_KEY",
  "YOUR_OPENROUTER_API_KEY",
  "sk-or-v1-xxxxxxxxxxxxxxxx",
])

function cleanOpt(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined
  const trimmed = value.trim()
  if (!trimmed || PLACEHOLDER_VALUES.has(trimmed)) return undefined
  return trimmed
}

function decodeJwtAccountId(token: unknown): string | undefined {
  if (typeof token !== "string") return undefined
  const parts = token.split(".")
  if (parts.length < 2) return undefined
  try {
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/")
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4)
    const payload = JSON.parse(Buffer.from(padded, "base64").toString("utf8"))
    const nested = payload?.["https://api.openai.com/auth"]
    const id = nested?.chatgpt_account_id ?? payload?.chatgpt_account_id
    return typeof id === "string" && id.length > 0 ? id : undefined
  } catch {
    return undefined
  }
}

/** 只读查询 OpenCode v2.x SQLite 中的凭据表 */
function readOpencodeDbCredential(integrationId: string): any | null {
  const dbPath = join(homedir(), ".local", "share", "opencode", "opencode.db")
  if (!existsSync(dbPath)) return null

  let db: Database | undefined
  try {
    db = new Database(dbPath, { readonly: true })
    const row = db
      .query(
        "SELECT value FROM credential WHERE integration_id = ? ORDER BY time_updated DESC LIMIT 1"
      )
      .get(integrationId) as { value?: string } | null
    if (!row?.value) return null
    return JSON.parse(row.value)
  } catch {
    return null
  } finally {
    try {
      db?.close()
    } catch {}
  }
}

/** 只读读取旧版 ~/.local/share/opencode/auth.json */
function readOpencodeLegacyAuth(providerKey: string): any | null {
  const legacyPath = join(homedir(), ".local", "share", "opencode", "auth.json")
  if (!existsSync(legacyPath)) return null
  try {
    const json = JSON.parse(readFileSync(legacyPath, "utf8"))
    return json?.[providerKey] ?? null
  } catch {
    return null
  }
}

/** 按优先级收集 GPT-Plus 凭据：优先 Codex CLI (~/.codex/auth.json)，回退 OpenCode 本地凭据 */
function readOpenAICredentials(customCodexPath?: string): OAuthCred[] {
  const creds: OAuthCred[] = []
  const seen = new Set<string>()
  const push = (cred: OAuthCred | null) => {
    if (!cred?.access || seen.has(cred.access)) return
    seen.add(cred.access)
    creds.push(cred)
  }

  const home = homedir()
  const codexPaths = [
    customCodexPath,
    process.env.CODEX_HOME ? join(process.env.CODEX_HOME, "auth.json") : undefined,
    join(home, ".codex", "auth.json"),
  ].filter((p): p is string => Boolean(p))

  for (const p of codexPaths) {
    if (!existsSync(p)) continue
    try {
      const json = JSON.parse(readFileSync(p, "utf8"))
      const tokens = json?.tokens ?? json
      const access = tokens?.access_token ?? tokens?.access
      if (typeof access === "string" && access.length > 0) {
        const accountId =
          tokens?.account_id ??
          tokens?.accountId ??
          decodeJwtAccountId(tokens?.id_token) ??
          decodeJwtAccountId(access)
        push({ access, accountId, source: "codex" })
      }
    } catch {}
  }

  const dbCred = readOpencodeDbCredential("openai")
  if (dbCred?.type === "oauth" && typeof dbCred.access === "string" && dbCred.access.length > 0) {
    const accountId =
      dbCred.metadata?.accountID ??
      dbCred.metadata?.accountId ??
      decodeJwtAccountId(dbCred.access)
    push({ access: dbCred.access, accountId, source: "opencode-db" })
  }

  const legacyCred = readOpencodeLegacyAuth("openai")
  const legacyAccess = legacyCred?.access ?? legacyCred?.access_token
  if (typeof legacyAccess === "string" && legacyAccess.length > 0) {
    const accountId =
      legacyCred?.accountId ?? legacyCred?.account_id ?? decodeJwtAccountId(legacyAccess)
    push({ access: legacyAccess, accountId, source: "opencode-json" })
  }

  return creds
}

/** 按优先级读取 OpenRouter API Key：cli.json -> 环境变量 -> OpenCode 本地已保存凭据 */
function readOpenRouterApiKey(opts: QuotaFooterOptions): string | undefined {
  const explicit = cleanOpt(opts.openrouterApiKey) ?? cleanOpt(process.env.OPENROUTER_API_KEY)
  if (explicit) return explicit

  const dbCred = readOpencodeDbCredential("openrouter")
  const dbKey = dbCred?.key ?? dbCred?.apiKey ?? dbCred?.token
  if (typeof dbKey === "string" && dbKey.trim().length > 0) return dbKey.trim()

  const legacyCred = readOpencodeLegacyAuth("openrouter")
  const legacyKey = legacyCred?.key ?? legacyCred?.apiKey ?? legacyCred?.token
  if (typeof legacyKey === "string" && legacyKey.trim().length > 0) return legacyKey.trim()

  return undefined
}

function resolveResetMs(win: any): number | undefined {
  if (!win || typeof win !== "object") return undefined
  if (typeof win.reset_at === "number" && Number.isFinite(win.reset_at)) {
    return win.reset_at > 1e12 ? win.reset_at : win.reset_at * 1000
  }
  if (typeof win.reset_after_seconds === "number" && Number.isFinite(win.reset_after_seconds)) {
    return Date.now() + win.reset_after_seconds * 1000
  }
  return undefined
}

function formatCountdown(resetAtMs?: number): string | undefined {
  if (!resetAtMs) return undefined
  const diffSec = Math.max(0, Math.floor((resetAtMs - Date.now()) / 1000))
  if (diffSec < 60) return "<1m"
  const days = Math.floor(diffSec / 86400)
  const hours = Math.floor((diffSec % 86400) / 3600)
  const mins = Math.floor((diffSec % 3600) / 60)
  if (days > 0) return hours > 0 ? `${days}d${hours}h` : `${days}d`
  if (hours > 0) return mins > 0 ? `${hours}h${mins}m` : `${hours}h`
  return `${mins}m`
}

function toRemainingPercent(usedPercent: unknown): number | undefined {
  if (typeof usedPercent !== "number" || !Number.isFinite(usedPercent)) return undefined
  return Math.max(0, Math.min(100, Math.round(100 - usedPercent)))
}

async function fetchPlusQuota(customCodexPath?: string): Promise<PlusQuotaState> {
  const creds = readOpenAICredentials(customCodexPath)
  if (creds.length === 0) return { error: "未登录" }

  let lastError = "失败"
  for (const cred of creds) {
    const headers: Record<string, string> = {
      Authorization: `Bearer ${cred.access}`,
      Accept: "application/json",
      "User-Agent": "opencode-quota-footer/1.1",
    }
    if (cred.accountId) headers["ChatGPT-Account-Id"] = cred.accountId

    try {
      const res = await fetch("https://chatgpt.com/backend-api/wham/usage", {
        headers,
        signal: AbortSignal.timeout(8000),
      })
      if (res.status === 401 || res.status === 403) {
        lastError = "已过期"
        continue
      }
      if (!res.ok) {
        lastError = `HTTP ${res.status}`
        break
      }
      const data: any = await res.json()
      const rl = data?.rate_limit ?? data
      const primary = rl?.primary_window
      const secondary = rl?.secondary_window
      return {
        primaryLeft: toRemainingPercent(primary?.used_percent),
        secondaryLeft: toRemainingPercent(secondary?.used_percent),
        primaryResetAt: resolveResetMs(primary),
        secondaryResetAt: resolveResetMs(secondary),
        updatedAt: Date.now(),
      }
    } catch (e: any) {
      lastError = e?.name === "TimeoutError" ? "超时" : "网络异常"
      break
    }
  }

  return { error: lastError }
}

/** 查询 OpenRouter 余额：优先 /api/v1/credits（全账号余额），普通 Key 自动回退 /api/v1/key */
async function fetchOpenRouterBalance(opts: QuotaFooterOptions): Promise<OpenRouterState> {
  const base = (cleanOpt(opts.openrouterBaseUrl) ?? "https://openrouter.ai/api/v1").replace(
    /\/+$/,
    ""
  )
  const mgmtKey =
    cleanOpt(opts.openrouterManagementKey) ?? cleanOpt(process.env.OPENROUTER_MANAGEMENT_KEY)
  const apiKey = readOpenRouterApiKey(opts)

  if (!mgmtKey && !apiKey) return { error: "未配置" }

  const tryCredits = async (
    token: string
  ): Promise<{ state?: OpenRouterState; status?: number; err?: string }> => {
    try {
      const res = await fetch(`${base}/credits`, {
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/json",
        },
        signal: AbortSignal.timeout(8000),
      })
      if (!res.ok) return { status: res.status }
      const json: any = await res.json()
      const data = json?.data ?? json
      if (typeof data?.total_credits === "number" && typeof data?.total_usage === "number") {
        return {
          state: {
            kind: "balance",
            balance: Math.max(0, data.total_credits - data.total_usage),
            totalCredits: data.total_credits,
            totalUsage: data.total_usage,
            updatedAt: Date.now(),
          },
        }
      }
      return { err: "格式异常" }
    } catch (e: any) {
      return { err: e?.name === "TimeoutError" ? "超时" : "网络异常" }
    }
  }

  const tryKeyInfo = async (token: string): Promise<OpenRouterState> => {
    try {
      const res = await fetch(`${base}/key`, {
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/json",
        },
        signal: AbortSignal.timeout(8000),
      })
      if (res.status === 401 || res.status === 403) return { error: "Key无效" }
      if (!res.ok) return { error: `HTTP ${res.status}` }

      const json: any = await res.json()
      const data = json?.data ?? json
      const dailyUsage = typeof data?.usage_daily === "number" ? data.usage_daily : undefined
      const totalUsage = typeof data?.usage === "number" ? data.usage : undefined

      if (typeof data?.limit_remaining === "number" && Number.isFinite(data.limit_remaining)) {
        return {
          kind: "balance",
          balance: Math.max(0, data.limit_remaining),
          totalUsage,
          dailyUsage,
          updatedAt: Date.now(),
        }
      }
      if (typeof totalUsage === "number" && Number.isFinite(totalUsage)) {
        return {
          kind: "usage_only",
          totalUsage,
          dailyUsage,
          updatedAt: Date.now(),
        }
      }
      return { error: "格式异常" }
    } catch (e: any) {
      return { error: e?.name === "TimeoutError" ? "超时" : "网络异常" }
    }
  }

  if (mgmtKey) {
    const r = await tryCredits(mgmtKey)
    if (r.state) return r.state
    if (!apiKey) {
      if (r.status === 401 || r.status === 403) return { error: "Key无效" }
      if (r.status) return { error: `HTTP ${r.status}` }
      return { error: r.err ?? "失败" }
    }
  }

  if (apiKey) {
    const r = await tryCredits(apiKey)
    if (r.state) return r.state
    if (r.status === 403 || r.status === 401 || r.status === 404) {
      return await tryKeyInfo(apiKey)
    }
    if (r.err) return { error: r.err }
    return await tryKeyInfo(apiKey)
  }

  return { error: "未配置" }
}

function isExecutableFile(filePath: string): boolean {
  try {
    const st = statSync(filePath)
    if (!st.isFile()) return false
    accessSync(filePath, process.platform === "win32" ? fsConstants.F_OK : fsConstants.X_OK)
    return true
  } catch {
    return false
  }
}

function resolveAgyBinary(customPath?: string): string {
  if (customPath) return customPath
  const override = process.env.AGY_BIN?.trim()
  if (override) return override

  const candidates = process.platform === "win32" ? ["agy.exe", "agy.cmd", "agy"] : ["agy"]
  const pathDirs = (process.env.PATH ?? "").split(delimiter).filter(Boolean)
  for (const dir of pathDirs) {
    for (const name of candidates) {
      const candidate = join(dir, name)
      if (isExecutableFile(candidate)) return candidate
    }
  }

  const home = process.env.HOME || process.env.USERPROFILE || homedir()
  const fallbacks =
    process.platform === "win32"
      ? [
          ...(process.env.LOCALAPPDATA
            ? [join(process.env.LOCALAPPDATA, "Programs", "Antigravity", "bin", "agy.exe")]
            : []),
          ...(home ? [join(home, ".local", "bin", "agy.exe")] : []),
        ]
      : [
          ...(home ? [join(home, ".local", "bin", "agy"), join(home, "bin", "agy")] : []),
          "/opt/homebrew/bin/agy",
          "/usr/local/bin/agy",
          "/opt/Antigravity/bin/agy",
          "/usr/bin/agy",
        ]

  for (const candidate of fallbacks) {
    if (isExecutableFile(candidate)) return candidate
  }
  return "agy"
}

const AGY_COLLIDING_ENV_KEYS = [
  "GEMINI_API_KEY",
  "GOOGLE_API_KEY",
  "GOOGLE_APPLICATION_CREDENTIALS",
] as const

function buildAgySpawnEnv(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...process.env }
  const authMethod = env.ANTIGRAVITY_ACP_AUTH_METHOD?.trim()
  if (authMethod !== "gemini-api-key" && authMethod !== "agent-platform") {
    if (process.platform === "win32") {
      const doomed = new Set(AGY_COLLIDING_ENV_KEYS.map((k) => k.toLowerCase()))
      for (const k of Object.keys(env)) {
        if (doomed.has(k.toLowerCase())) delete env[k]
      }
    } else {
      for (const k of AGY_COLLIDING_ENV_KEYS) {
        delete env[k]
      }
    }
  }
  return env
}

function fractionToPercent(fraction: unknown): number | undefined {
  if (typeof fraction !== "number" || !Number.isFinite(fraction)) return undefined
  return Math.max(0, Math.min(100, Math.round(fraction * 100)))
}

function parseIsoResetMs(iso: unknown): number | undefined {
  if (typeof iso !== "string" || !iso.trim()) return undefined
  const ms = Date.parse(iso)
  // 未使用过的桶 reset_time 为 1970-01-01T00:00:00Z 或过去时间，需忽略
  if (!Number.isFinite(ms) || ms <= Date.now()) return undefined
  return ms
}

function killChildTree(proc: ChildProcess): void {
  const pid = proc.pid
  if (pid !== undefined && process.platform === "win32") {
    try {
      execFile("taskkill", ["/PID", String(pid), "/T", "/F"], { windowsHide: true }, () => {})
      return
    } catch {}
  }
  try {
    proc.kill("SIGKILL")
  } catch {}
}

function parseAgyUsageOutput(rawStdout: string, rawStderr: string): GeminiQuotaState {
  let payload: any = null
  const trimmed = rawStdout.trim()
  if (trimmed) {
    try {
      payload = JSON.parse(trimmed)
    } catch {
      const lines = trimmed.split(/\r?\n/)
      for (let i = lines.length - 1; i >= 0; i--) {
        const line = lines[i].trim()
        if (!line.startsWith("{")) continue
        try {
          payload = JSON.parse(line)
          break
        } catch {}
      }
    }
  }

  if (!payload || typeof payload !== "object") {
    const combined = `${rawStdout}\n${rawStderr}`
    if (/authentication required|not (logged|signed) in|unauthenticated/i.test(combined)) {
      return { error: "未登录" }
    }
    return { error: "格式异常" }
  }

  if (payload.status && payload.status !== "SUCCESS") {
    const errMsg = `${payload.error ?? ""}\n${rawStderr}`
    if (/authentication required|not (logged|signed) in|unauthenticated/i.test(errMsg)) {
      return { error: "未登录" }
    }
    return { error: "失败" }
  }

  const groups: any[] | undefined = payload?.command?.data?.groups
  if (Array.isArray(groups)) {
    const geminiGroup =
      groups.find((g) => typeof g?.name === "string" && /gemini/i.test(g.name)) ??
      groups.find(
        (g) =>
          Array.isArray(g?.buckets) &&
          g.buckets.some((b: any) => typeof b?.id === "string" && b.id.startsWith("gemini"))
      )

    const buckets: any[] | undefined = geminiGroup?.buckets
    if (Array.isArray(buckets) && buckets.length > 0) {
      const b5h = buckets.find(
        (b) =>
          b?.id === "gemini-5h" ||
          b?.window === "5h" ||
          /five hour|5-hour|\b5h\b/i.test(String(b?.name ?? ""))
      )
      const bWeekly = buckets.find(
        (b) =>
          b?.id === "gemini-weekly" ||
          b?.window === "weekly" ||
          /weekly|7d|week/i.test(String(b?.name ?? ""))
      )

      const pct5h = fractionToPercent(b5h?.remaining_fraction)
      const pctWeekly = fractionToPercent(bWeekly?.remaining_fraction)
      if (pct5h !== undefined) {
        return {
          primaryLeft: pct5h,
          secondaryLeft: pctWeekly,
          primaryWindow: "5h",
          primaryResetAt: parseIsoResetMs(b5h?.reset_time),
          secondaryResetAt: parseIsoResetMs(bWeekly?.reset_time),
          updatedAt: Date.now(),
        }
      }
      if (pctWeekly !== undefined) {
        return {
          primaryLeft: pctWeekly,
          primaryWindow: "7d",
          primaryResetAt: parseIsoResetMs(bWeekly?.reset_time),
          updatedAt: Date.now(),
        }
      }
    }
  }

  // 回退解析 response TSV（例如 "Gemini Models\tFive Hour Limit Remaining\t84%\t2026-..."）
  if (typeof payload.response === "string" && payload.response.trim()) {
    let pct5h: number | undefined
    let pctWeekly: number | undefined
    let reset5h: number | undefined
    let resetWeekly: number | undefined
    for (const line of payload.response.split(/\r?\n/)) {
      const cols = line.split("\t")
      if (cols.length < 3 || !/gemini/i.test(cols[0])) continue
      const m = cols[2].match(/(\d+(?:\.\d+)?)\s*%/)
      if (!m) continue
      const pct = Math.max(0, Math.min(100, Math.round(Number(m[1]))))
      const resetMs = parseIsoResetMs(cols[3])
      if (/five hour|5-hour|\b5h\b/i.test(cols[1])) {
        pct5h = pct
        reset5h = resetMs
      } else if (/weekly|7d|week/i.test(cols[1])) {
        pctWeekly = pct
        resetWeekly = resetMs
      }
    }
    if (pct5h !== undefined) {
      return {
        primaryLeft: pct5h,
        secondaryLeft: pctWeekly,
        primaryWindow: "5h",
        primaryResetAt: reset5h,
        secondaryResetAt: resetWeekly,
        updatedAt: Date.now(),
      }
    }
    if (pctWeekly !== undefined) {
      return {
        primaryLeft: pctWeekly,
        primaryWindow: "7d",
        primaryResetAt: resetWeekly,
        updatedAt: Date.now(),
      }
    }
  }

  return { error: "无数据" }
}

/** 通过官方 agy CLI (`agy --print /usage --output-format json`) 查询 Gemini Pro 额度（0 token 消耗） */
function fetchGeminiProQuota(
  customBinPath?: string,
  onProc?: (proc: ChildProcess | undefined) => void
): Promise<GeminiQuotaState> {
  const binary = resolveAgyBinary(customBinPath)
  const useShell = process.platform === "win32" && /\.(cmd|bat)$/i.test(binary)

  return new Promise<GeminiQuotaState>((resolve) => {
    let settled = false
    let timedOut = false
    let stdout = ""
    let stderr = ""

    let proc: ChildProcess
    try {
      proc = spawn(binary, ["--print", "/usage", "--output-format", "json"], {
        stdio: ["ignore", "pipe", "pipe"],
        env: buildAgySpawnEnv(),
        windowsHide: true,
        shell: useShell,
      })
    } catch (err: any) {
      if (err?.code === "ENOENT") {
        resolve({ error: "未安装" })
      } else {
        resolve({ error: "启动失败" })
      }
      return
    }

    onProc?.(proc)

    const finish = (state: GeminiQuotaState) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      onProc?.(undefined)
      resolve(state)
    }

    const timer = setTimeout(() => {
      timedOut = true
      killChildTree(proc)
      finish({ error: "超时" })
    }, 15_000)
    timer.unref?.()

    proc.stdout?.on("data", (chunk: Buffer) => {
      if (stdout.length < 512 * 1024) stdout += chunk.toString("utf8")
    })

    proc.stderr?.on("data", (chunk: Buffer) => {
      if (stderr.length < 128 * 1024) stderr += chunk.toString("utf8")
    })

    proc.on("error", (err: any) => {
      if (err?.code === "ENOENT") {
        finish({ error: "未安装" })
      } else {
        finish({ error: "启动失败" })
      }
    })

    proc.on("close", (code) => {
      if (timedOut) return
      if (stdout.trim()) {
        const parsed = parseAgyUsageOutput(stdout, stderr)
        if (!parsed.error || code === 0) {
          finish(parsed)
          return
        }
      }
      const combined = `${stdout}\n${stderr}`
      if (/authentication required|not (logged|signed) in|unauthenticated/i.test(combined)) {
        finish({ error: "未登录" })
        return
      }
      finish({ error: code === 0 ? "无数据" : "失败" })
    })
  })
}

export default {
  id: "local.quota-footer",
  setup(ctx: any) {
    const opts: QuotaFooterOptions = (ctx.options ?? {}) as QuotaFooterOptions
    const refreshMs = Math.max(15_000, Number(opts.refreshMs) || 60_000)
    const geminiRefreshMs = Math.max(60_000, Number(opts.geminiRefreshMs) || 180_000)
    const minRefreshGapMs = Math.max(3_000, Number(opts.minRefreshGapMs) || 10_000)
    const plusLabel = cleanOpt(opts.plusLabel) ?? "Plus"
    const geminiLabel = cleanOpt(opts.geminiLabel) ?? "Gemini Pro"
    const geminiShortLabel = geminiLabel.length > 6 ? "GPro" : geminiLabel
    const orLabel = cleanOpt(opts.openrouterLabel) ?? "OpenRouter"
    const orShortLabel = orLabel.length > 4 ? "OR" : orLabel
    const plusWarn = opts.plusWarnPercent ?? 30
    const plusDanger = opts.plusDangerPercent ?? 10
    const geminiWarn = opts.geminiWarnPercent ?? 30
    const geminiDanger = opts.geminiDangerPercent ?? 10
    const orWarn = opts.openrouterWarnBalance ?? 5
    const orDanger = opts.openrouterDangerBalance ?? 1
    const plusProviders = (opts.plusProviders ?? ["openai", "chatgpt", "codex"]).map((s) =>
      s.toLowerCase()
    )
    const geminiProviders = (
      opts.geminiProviders ?? ["antigravity-acp", "antigravity", "google", "gemini"]
    ).map((s) => s.toLowerCase())
    const orProviders = (opts.openrouterProviders ?? ["openrouter"]).map((s) => s.toLowerCase())

    const [plus, setPlus] = createSignal<PlusQuotaState | null>(null)
    const [gemini, setGemini] = createSignal<GeminiQuotaState | null>(null)
    const [orState, setOrState] = createSignal<OpenRouterState | null>(null)
    const [plusRefreshing, setPlusRefreshing] = createSignal(false)
    const [geminiRefreshing, setGeminiRefreshing] = createSignal(false)
    const [orRefreshing, setOrRefreshing] = createSignal(false)
    const [hovered, setHovered] = createSignal(false)

    const anyRefreshing = () => plusRefreshing() || geminiRefreshing() || orRefreshing()

    let disposed = false
    let httpInflight = false
    let geminiInflight = false
    let activeGeminiProc: ChildProcess | undefined
    let lastHttpFetchAt = 0
    let lastGeminiFetchAt = 0
    let debounceTimer: ReturnType<typeof setTimeout> | undefined

    // 根据当前选中模型动态高亮对应账号
    const activeTarget = createMemo<"plus" | "gemini" | "openrouter" | "all">(() => {
      const current = ctx.ui?.model?.current?.()
      const pid = current?.providerID?.toLowerCase()
      if (!pid) return "all"

      if (orProviders.some((p) => pid === p || pid.includes(p))) return "openrouter"
      if (geminiProviders.some((p) => pid === p || pid.includes(p))) return "gemini"
      if (plusProviders.some((p) => pid === p || pid.includes(p))) return "plus"
      return "all"
    })

    const plusFocused = () => activeTarget() === "plus" || activeTarget() === "all"
    const geminiFocused = () => activeTarget() === "gemini" || activeTarget() === "all"
    const orFocused = () => activeTarget() === "openrouter" || activeTarget() === "all"

    const refreshHttp = async (force: boolean) => {
      if (disposed || httpInflight) return
      if (!force && Date.now() - lastHttpFetchAt < minRefreshGapMs) return

      httpInflight = true
      lastHttpFetchAt = Date.now()
      setPlusRefreshing(true)
      setOrRefreshing(true)

      const pTask = fetchPlusQuota(cleanOpt(opts.codexAuthPath))
        .then((nextPlus) => {
          if (disposed) return
          setPlus((prev) => {
            if (
              nextPlus.error &&
              nextPlus.error !== "已过期" &&
              nextPlus.error !== "未登录" &&
              prev?.updatedAt
            ) {
              return { ...prev, stale: true }
            }
            return nextPlus
          })
        })
        .finally(() => {
          if (!disposed) setPlusRefreshing(false)
        })

      const orTask = fetchOpenRouterBalance(opts)
        .then((nextOr) => {
          if (disposed) return
          setOrState((prev) => {
            if (
              nextOr.error &&
              nextOr.error !== "Key无效" &&
              nextOr.error !== "未配置" &&
              prev?.updatedAt
            ) {
              return { ...prev, stale: true }
            }
            return nextOr
          })
        })
        .finally(() => {
          if (!disposed) setOrRefreshing(false)
        })

      try {
        await Promise.allSettled([pTask, orTask])
      } finally {
        httpInflight = false
      }
    }

    const refreshGemini = async (arg?: { force?: boolean; manual?: boolean; afterTurn?: boolean }) => {
      if (disposed || geminiInflight) return
      const now = Date.now()
      const isInitial = gemini() === null
      const manual = Boolean(arg?.manual)
      const afterTurn = Boolean(arg?.afterTurn)

      if (!isInitial && !manual) {
        if (afterTurn) {
          const target = activeTarget()
          const relevant = target === "gemini" || target === "all"
          if (!relevant && now - lastGeminiFetchAt < geminiRefreshMs) return
          if (now - lastGeminiFetchAt < minRefreshGapMs) return
        } else if (now - lastGeminiFetchAt < geminiRefreshMs) {
          return
        }
      }

      geminiInflight = true
      lastGeminiFetchAt = now
      setGeminiRefreshing(true)
      try {
        const nextGemini = await fetchGeminiProQuota(cleanOpt(opts.agyBinPath), (p) => {
          activeGeminiProc = p
        })
        if (disposed) return
        setGemini((prev) => {
          if (
            nextGemini.error &&
            nextGemini.error !== "未登录" &&
            nextGemini.error !== "未安装" &&
            prev?.updatedAt
          ) {
            return { ...prev, stale: true }
          }
          return nextGemini
        })
      } finally {
        geminiInflight = false
        if (!disposed) setGeminiRefreshing(false)
      }
    }

    const refresh = async (optsArg?: {
      force?: boolean
      manual?: boolean
      afterTurn?: boolean
      notify?: boolean
    }) => {
      if (disposed) return
      const force = Boolean(optsArg?.force)
      await Promise.allSettled([
        refreshHttp(force),
        refreshGemini({
          force,
          manual: optsArg?.manual,
          afterTurn: optsArg?.afterTurn,
        }),
      ])
      if (!disposed && optsArg?.notify) {
        ctx.ui.toast.show({
          message: `${plusLabel}、${geminiLabel} 额度与 ${orLabel} 余额已刷新`,
          variant: "info",
        })
      }
    }

    const scheduleAfterTurn = () => {
      if (disposed) return
      if (debounceTimer) clearTimeout(debounceTimer)
      debounceTimer = setTimeout(() => {
        debounceTimer = undefined
        void refresh({ force: false, afterTurn: true, notify: false })
      }, 2500)
    }

    void refresh({ force: true })
    const interval = setInterval(() => void refresh({ force: true }), refreshMs)

    const unsubs: Array<() => void> = []
    for (const evt of ["session.execution.succeeded", "session.execution.interrupted", "session.idle"]) {
      try {
        const unsub = ctx.data?.on?.(evt, scheduleAfterTurn)
        if (typeof unsub === "function") unsubs.push(unsub)
      } catch {}
    }

    try {
      ctx.keymap.layer(() => ({
        mode: "global",
        commands: [
          {
            id: "quota.refresh",
            title: "Refresh Plus, Gemini Pro & OpenRouter quotas",
            description: "Force refresh ChatGPT Plus, Gemini Pro limits and OpenRouter balance",
            group: "Quota",
            palette: true,
            slash: { name: "quota" },
            run: () => void refresh({ force: true, manual: true, notify: true }),
          },
        ],
      }))
    } catch {}

    const pctSeverity = (
      pct: number | undefined,
      warn: number,
      danger: number
    ): "ok" | "warn" | "danger" | "muted" => {
      if (pct === undefined) return "muted"
      if (pct <= danger) return "danger"
      if (pct <= warn) return "warn"
      return "ok"
    }

    const plusSeverity = (p: PlusQuotaState | null): "ok" | "warn" | "danger" | "muted" => {
      if (!p) return "muted"
      if (p.error) return p.error === "未登录" ? "muted" : "danger"
      const vals = [p.primaryLeft, p.secondaryLeft].filter((v): v is number => v !== undefined)
      if (vals.length === 0) return "muted"
      return pctSeverity(Math.min(...vals), plusWarn, plusDanger)
    }

    const geminiSeverity = (g: GeminiQuotaState | null): "ok" | "warn" | "danger" | "muted" => {
      if (!g) return "muted"
      if (g.error) return g.error === "未登录" || g.error === "未安装" ? "muted" : "danger"
      const vals = [g.primaryLeft, g.secondaryLeft].filter((v): v is number => v !== undefined)
      if (vals.length === 0) return "muted"
      return pctSeverity(Math.min(...vals), geminiWarn, geminiDanger)
    }

    const orSeverity = (r: OpenRouterState | null): "ok" | "warn" | "danger" | "muted" => {
      if (!r) return "muted"
      if (r.error) return r.error === "未配置" ? "muted" : "danger"
      if (r.kind === "usage_only") return "ok"
      if (r.balance === undefined) return "muted"
      if (r.balance <= orDanger) return "danger"
      if (r.balance <= orWarn) return "warn"
      return "ok"
    }

    const severityColor = (sev: "ok" | "warn" | "danger" | "muted", focused: boolean) => {
      if (sev === "danger") return ctx.theme.text.feedback.error.base
      if (sev === "warn") return ctx.theme.text.feedback.warning.base
      if (!focused) return ctx.theme.text.muted
      if (sev === "ok") return ctx.theme.text.feedback.success.base
      return ctx.theme.text.muted
    }

    const valueColor = (sev: "ok" | "warn" | "danger" | "muted", focused: boolean) => {
      if (sev === "danger") return ctx.theme.text.feedback.error.base
      if (sev === "warn") return ctx.theme.text.feedback.warning.base
      if (hovered() || focused) return ctx.theme.text.base
      return ctx.theme.text.muted
    }

    /** 1. 首页右下角：方案 A 原生圆点极简状态条 */
    const QuotaStatus = () => {
      const dim = useTerminalDimensions()
      const tier = createMemo<"full" | "medium" | "narrow">(() => {
        const w = dim().width
        if (w >= 132) return "full"
        if (w >= 88) return "medium"
        return "narrow"
      })

      const plusText = createMemo(() => {
        const p = plus()
        if (!p) return "..."
        if (p.error) return p.error

        const p5 = p.primaryLeft !== undefined ? `${p.primaryLeft}%` : "-"
        const p7 = p.secondaryLeft !== undefined ? `${p.secondaryLeft}%` : undefined
        const cd = formatCountdown(p.primaryResetAt)
        const stale = p.stale ? "!" : ""

        if (tier() === "full") {
          const parts = [`5h ${p5}`]
          if (p7 !== undefined) parts.push(`7d ${p7}`)
          return `${parts.join(" · ")}${cd ? ` (${cd})` : ""}${stale}`
        }
        if (tier() === "medium") {
          return `${p7 !== undefined ? `${p5}·${p7}` : p5}${stale}`
        }
        return `${p5}${stale}`
      })

      const geminiText = createMemo(() => {
        const g = gemini()
        if (!g) return "..."
        if (g.error) return g.error

        const gPrimary = g.primaryLeft !== undefined ? `${g.primaryLeft}%` : "-"
        const gSecondary = g.secondaryLeft !== undefined ? `${g.secondaryLeft}%` : undefined
        const cd = formatCountdown(g.primaryResetAt)
        const stale = g.stale ? "!" : ""
        const primaryTag = g.primaryWindow === "7d" ? "7d" : "5h"

        if (tier() === "full") {
          const parts = [`${primaryTag} ${gPrimary}`]
          if (gSecondary !== undefined) parts.push(`7d ${gSecondary}`)
          return `${parts.join(" · ")}${cd ? ` (${cd})` : ""}${stale}`
        }
        if (tier() === "medium") {
          return `${gSecondary !== undefined ? `${gPrimary}·${gSecondary}` : gPrimary}${stale}`
        }
        return `${gPrimary}${stale}`
      })

      const orText = createMemo(() => {
        const r = orState()
        if (!r) return "..."
        if (r.error) return r.error
        const stale = r.stale ? "!" : ""

        if (r.kind === "usage_only") {
          const used = r.totalUsage ?? 0
          if (tier() === "full" && typeof r.dailyUsage === "number" && r.dailyUsage > 0) {
            return `used $${used.toFixed(2)} (d:$${r.dailyUsage.toFixed(2)})${stale}`
          }
          if (tier() === "narrow") return `-$${used.toFixed(1)}${stale}`
          return `used $${used.toFixed(2)}${stale}`
        }

        const val = r.balance ?? 0
        const formatted = tier() === "narrow" ? val.toFixed(1) : val.toFixed(2)
        return `$${formatted}${stale}`
      })

      const pSev = () => plusSeverity(plus())
      const gSev = () => geminiSeverity(gemini())
      const rSev = () => orSeverity(orState())

      return (
        <box
          flexDirection="row"
          gap={tier() === "narrow" ? 1 : 2}
          flexShrink={0}
          onMouseOver={() => setHovered(true)}
          onMouseOut={() => setHovered(false)}
          onMouseUp={() => void refresh({ force: true, manual: true, notify: true })}
        >
          <text fg={ctx.theme.text.muted} wrapMode="none">
            <span style={{ fg: severityColor(pSev(), plusFocused()) }}>
              {plusRefreshing() ? "◌ " : "● "}
            </span>
            <Show when={tier() !== "narrow"}>
              <span
                style={{
                  fg: plusFocused() || hovered() ? ctx.theme.text.base : ctx.theme.text.muted,
                }}
              >
                {plusLabel}{" "}
              </span>
            </Show>
            <Show when={tier() === "narrow"}>
              <span style={{ fg: ctx.theme.text.muted }}>P:</span>
            </Show>
            <span style={{ fg: valueColor(pSev(), plusFocused()) }}>{plusText()}</span>
          </text>

          <text fg={ctx.theme.text.muted} wrapMode="none">
            <span style={{ fg: severityColor(gSev(), geminiFocused()) }}>
              {geminiRefreshing() ? "◌ " : "● "}
            </span>
            <Show when={tier() === "full"}>
              <span
                style={{
                  fg: geminiFocused() || hovered() ? ctx.theme.text.base : ctx.theme.text.muted,
                }}
              >
                {geminiLabel}{" "}
              </span>
            </Show>
            <Show when={tier() === "medium"}>
              <span
                style={{
                  fg: geminiFocused() || hovered() ? ctx.theme.text.base : ctx.theme.text.muted,
                }}
              >
                {geminiShortLabel}{" "}
              </span>
            </Show>
            <Show when={tier() === "narrow"}>
              <span style={{ fg: ctx.theme.text.muted }}>G:</span>
            </Show>
            <span style={{ fg: valueColor(gSev(), geminiFocused()) }}>{geminiText()}</span>
          </text>

          <text fg={ctx.theme.text.muted} wrapMode="none">
            <span style={{ fg: severityColor(rSev(), orFocused()) }}>
              {orRefreshing() ? "◌ " : "● "}
            </span>
            <Show when={tier() === "full"}>
              <span
                style={{
                  fg: orFocused() || hovered() ? ctx.theme.text.base : ctx.theme.text.muted,
                }}
              >
                {orLabel}{" "}
              </span>
            </Show>
            <Show when={tier() === "medium"}>
              <span
                style={{
                  fg: orFocused() || hovered() ? ctx.theme.text.base : ctx.theme.text.muted,
                }}
              >
                {orShortLabel}{" "}
              </span>
            </Show>
            <span style={{ fg: valueColor(rSev(), orFocused()) }}>{orText()}</span>
          </text>
        </box>
      )
    }

    /** 原生 MCP 指示器（保持左下角 ⊙ N MCP /mcps 原始样式与点击交互） */
    const HomeLeft = () => {
      const dim = useTerminalDimensions()
      const servers = createMemo(() => ctx.data?.location?.mcp?.server?.list?.(ctx.location) ?? [])
      const failed = createMemo(
        () => servers().filter((s: any) => s?.status?.status === "failed").length
      )
      const connected = createMemo(
        () => servers().filter((s: any) => s?.status?.status === "connected").length
      )

      return (
        <Show when={servers().length > 0}>
          <box
            gap={1}
            flexDirection="row"
            flexShrink={0}
            onMouseUp={() => ctx.keymap.dispatch("mcp.list")}
          >
            <text fg={ctx.theme.text.base} wrapMode="none">
              <Switch>
                <Match when={failed() > 0}>
                  <span style={{ fg: ctx.theme.text.feedback.error.base }}>{"\u2299 "}</span>
                  {failed()} MCP failed
                </Match>
                <Match when={true}>
                  <span
                    style={{
                      fg:
                        connected() > 0
                          ? ctx.theme.text.feedback.success.base
                          : ctx.theme.text.muted,
                    }}
                  >
                    {"\u2299 "}
                  </span>
                  {connected()} MCP
                </Match>
              </Switch>
            </text>
            <Show when={dim().width >= 64}>
              <text fg={ctx.theme.text.muted} wrapMode="none">
                /mcps
              </text>
            </Show>
          </box>
        </Show>
      )
    }

    /** 接管首页底栏：左 MCP，右 [方案A 额度余额] + 版本号 */
    const HomeFooter = () => {
      const dim = useTerminalDimensions()
      return (
        <Show when={dim().height >= 14 && dim().width >= 44}>
          <box
            width="100%"
            paddingLeft={2}
            paddingRight={2}
            paddingTop={dim().height < 16 ? 0 : 1}
            paddingBottom={dim().height < 16 ? 0 : 1}
            flexDirection="row"
            flexShrink={0}
            gap={2}
          >
            <HomeLeft />
            <box flexGrow={1} />
            <QuotaStatus />
            <Show when={dim().width >= 64}>
              <box flexShrink={0}>
                <text fg={ctx.theme.text.muted} wrapMode="none">
                  {ctx.app.version}
                </text>
              </box>
            </Show>
          </box>
        </Show>
      )
    }

    /** 2. 对话页侧边栏：紧凑双行展示 Plus、OpenRouter 与 Gemini Pro 额度 */
    const SidebarQuotaCard = () => {
      const plusCompact = createMemo(() => {
        const p = plus()
        if (!p) return "..."
        if (p.error) return p.error
        const p5 = p.primaryLeft !== undefined ? `${p.primaryLeft}%` : "-"
        const p7 = p.secondaryLeft !== undefined ? `${p.secondaryLeft}%` : undefined
        return `${p7 !== undefined ? `${p5}·${p7}` : p5}${p.stale ? "!" : ""}`
      })

      const geminiCompact = createMemo(() => {
        const g = gemini()
        if (!g) return "..."
        if (g.error) return g.error
        const gPrimary = g.primaryLeft !== undefined ? `${g.primaryLeft}%` : "-"
        const gSecondary = g.secondaryLeft !== undefined ? `${g.secondaryLeft}%` : undefined
        return `${gSecondary !== undefined ? `${gPrimary}·${gSecondary}` : gPrimary}${g.stale ? "!" : ""}`
      })

      const orCompact = createMemo(() => {
        const r = orState()
        if (!r) return "..."
        if (r.error) return r.error
        const stale = r.stale ? "!" : ""
        if (r.kind === "usage_only") return `-$${(r.totalUsage ?? 0).toFixed(2)}${stale}`
        return `$${(r.balance ?? 0).toFixed(2)}${stale}`
      })

      const pSev = () => plusSeverity(plus())
      const gSev = () => geminiSeverity(gemini())
      const rSev = () => orSeverity(orState())

      return (
        <box
          flexDirection="column"
          width="100%"
          onMouseUp={() => void refresh({ force: true, manual: true, notify: true })}
        >
          <box flexDirection="row" justifyContent="space-between" width="100%">
            <text fg={ctx.theme.text.muted} wrapMode="none" truncate={true}>
              <span style={{ fg: severityColor(pSev(), plusFocused()) }}>
                {plusRefreshing() ? "◌ " : "● "}
              </span>
              <span style={{ fg: plusFocused() ? ctx.theme.text.base : ctx.theme.text.muted }}>
                {plusLabel}{" "}
              </span>
              <span style={{ fg: valueColor(pSev(), plusFocused()) }}>{plusCompact()}</span>
              <span>{"  "}</span>
              <span style={{ fg: severityColor(rSev(), orFocused()) }}>
                {orRefreshing() ? "◌ " : "● "}
              </span>
              <span style={{ fg: orFocused() ? ctx.theme.text.base : ctx.theme.text.muted }}>
                {orShortLabel}{" "}
              </span>
              <span style={{ fg: valueColor(rSev(), orFocused()) }}>{orCompact()}</span>
            </text>
            <text fg={ctx.theme.text.muted} wrapMode="none">
              {anyRefreshing() ? "◌" : "↻"}
            </text>
          </box>
          <text fg={ctx.theme.text.muted} wrapMode="none" truncate={true}>
            <span style={{ fg: severityColor(gSev(), geminiFocused()) }}>
              {geminiRefreshing() ? "◌ " : "● "}
            </span>
            <span style={{ fg: geminiFocused() ? ctx.theme.text.base : ctx.theme.text.muted }}>
              {geminiLabel}{" "}
            </span>
            <span style={{ fg: valueColor(gSev(), geminiFocused()) }}>{geminiCompact()}</span>
          </text>
        </box>
      )
    }

    // 1. 首页底栏：左保留原生 MCP，右下角紧挨版本号展示额度与余额
    ctx.ui.slot({
      replace: "home.footer",
      render: () => <HomeFooter />,
    })

    // 2. 对话页右侧边栏：紧凑展示额度与余额
    ctx.ui.slot({
      append: "sidebar.content",
      render: () => <SidebarQuotaCard />,
    })

    // 热重载 / 卸载清理
    return () => {
      disposed = true
      clearInterval(interval)
      if (debounceTimer) clearTimeout(debounceTimer)
      if (activeGeminiProc) {
        killChildTree(activeGeminiProc)
        activeGeminiProc = undefined
      }
      for (const unsub of unsubs) {
        try {
          unsub()
        } catch {}
      }
    }
  },
}
