import { randomUUID } from "node:crypto"
import { spawn } from "node:child_process"
import { mkdir, readFile, rename, stat, unlink, writeFile } from "node:fs/promises"
import os from "node:os"
import path from "node:path"

export interface WindowQuota {
  readonly label: string
  readonly remainingPercent: number
  readonly usedPercent: number
  readonly resetsAtMs?: number
}

export interface CodexQuotaState {
  readonly status: "ok" | "error"
  readonly stale?: boolean
  readonly planType?: string
  readonly windows: ReadonlyArray<WindowQuota>
  readonly error?: string
  readonly updatedAtMs: number
}

export interface AgyQuotaBucket {
  readonly id: string
  readonly label: string
  readonly remainingPercent?: number
  readonly remainingAmount?: number
  readonly resetsAtMs?: number
  readonly disabled?: boolean
}

export interface AgyQuotaState {
  readonly status: "ok" | "missing" | "error"
  readonly planTier?: string
  readonly buckets: ReadonlyArray<AgyQuotaBucket>
  readonly stale?: boolean
  readonly error?: string
  readonly updatedAtMs?: number
}

export interface OpenRouterBalanceState {
  readonly status: "ok" | "missing" | "error"
  readonly remainingUSD?: number
  readonly error?: string
}

const CODEX_TIMEOUT_MS = 15_000
const AGY_TIMEOUT_MS = 15_000
export const REFRESH_INTERVAL_MS = 5 * 60_000
const AGY_STALE_MS = 30 * 60 * 1_000
const MAX_OUTPUT_BYTES = 1_000_000
const OPENROUTER_TIMEOUT_MS = 10_000

export function getAgyQuotaCachePath(): string {
  const xdgCache = process.env.XDG_CACHE_HOME?.trim()
  const base = xdgCache || path.join(os.homedir(), ".cache")
  return path.join(base, "opencode", "agy-quota.json")
}

function getAgyUsageCachePath(): string {
  return path.join(path.dirname(getAgyQuotaCachePath()), "agy-usage-quota.json")
}

export function formatDurationCompact(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return "now"
  const totalMins = Math.ceil(ms / 60_000)
  if (totalMins < 60) return `${totalMins}m`
  const totalHours = Math.floor(totalMins / 60)
  const mins = totalMins % 60
  if (totalHours < 24) return mins > 0 ? `${totalHours}h${mins}m` : `${totalHours}h`
  const days = Math.floor(totalHours / 24)
  const hours = totalHours % 24
  return hours > 0 ? `${days}d${hours}h` : `${days}d`
}

function formatWindowLabel(windowDurationMins: number | null | undefined, fallback: string): string {
  if (!windowDurationMins || windowDurationMins <= 0) return fallback
  if (windowDurationMins % (60 * 24) === 0) return `${windowDurationMins / (60 * 24)}d`
  if (windowDurationMins % 60 === 0) return `${windowDurationMins / 60}h`
  return `${windowDurationMins}m`
}

function resolveCodexBinary(): string {
  return process.env.CODEX_BIN?.trim() || "codex"
}

interface RawRateLimitWindow {
  readonly usedPercent?: number
  readonly windowDurationMins?: number | null
  readonly resetsAt?: number | null
}

interface RawRateLimitSnapshot {
  readonly planType?: string | null
  readonly primary?: RawRateLimitWindow | null
  readonly secondary?: RawRateLimitWindow | null
}

// Separate clocks keep an unavailable CLI from slowing the healthy one.
export function cachedQuota<T extends CodexQuotaState | AgyQuotaState>(
  load: () => Promise<T>,
) {
  let last: T | undefined
  let running: Promise<T> | undefined
  let next = 0
  let failures = 0
  return (force = false): Promise<T> => {
    if (running) return running
    if (!force && last && Date.now() < next) return Promise.resolve(last)
    running = load().then((value) => {
      failures = value.status === "ok" && !value.stale ? 0 : Math.min(3, failures + 1)
      next = Date.now() + REFRESH_INTERVAL_MS * Math.min(6, 2 ** failures)
      if (last?.status === "ok" && (value.status === "error" ||
          (value.stale && (last.updatedAtMs ?? 0) > (value.updatedAtMs ?? 0)))) {
        last = { ...last, stale: true, error: value.error }
      } else {
        last = value
      }
      return last
    }).finally(() => { running = undefined })
    return running
  }
}

export const fetchCodexQuota = cachedQuota(readCodexQuota)

async function readCodexQuota(): Promise<CodexQuotaState> {
  const now = Date.now()
  const bin = resolveCodexBinary()

  return new Promise<CodexQuotaState>((resolve) => {
    let settled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const finish = (result: CodexQuotaState) => {
      if (settled) return
      settled = true
      if (timer) clearTimeout(timer)
      try {
        proc.kill("SIGTERM")
      } catch {
        // ignore
      }
      resolve(result)
    }

    let proc: ReturnType<typeof spawn>
    try {
      proc = spawn(bin, ["app-server", "--stdio"], {
        stdio: ["pipe", "pipe", "pipe"],
        env: process.env,
      })
    } catch (err) {
      finish({
        status: "error",
        windows: [],
        error: err instanceof Error ? err.message : String(err),
        updatedAtMs: now,
      })
      return
    }

    timer = setTimeout(() => {
      finish({
        status: "error",
        windows: [],
        error: "codex timeout",
        updatedAtMs: now,
      })
    }, CODEX_TIMEOUT_MS)

    let buf = ""
    let bytes = 0
    let initialized = false

    proc.stderr?.resume()
    proc.stdin?.on("error", () => {
      finish({ status: "error", windows: [], error: "codex pipe closed", updatedAtMs: now })
    })

    proc.on("error", (err) => {
      finish({
        status: "error",
        windows: [],
        error: err.message,
        updatedAtMs: now,
      })
    })

    proc.on("close", (code) => {
      if (!settled) {
        finish({
          status: "error",
          windows: [],
          error: `codex exited (${code ?? "unknown"})`,
          updatedAtMs: now,
        })
      }
    })

    const send = (payload: unknown) => {
      try {
        proc.stdin?.write(`${JSON.stringify(payload)}\n`)
      } catch (err) {
        finish({
          status: "error",
          windows: [],
          error: err instanceof Error ? err.message : String(err),
          updatedAtMs: now,
        })
      }
    }

    proc.stdout?.setEncoding("utf8")
    proc.stdout?.on("data", (chunk: string) => {
      if (settled) return
      bytes += Buffer.byteLength(chunk)
      if (bytes > MAX_OUTPUT_BYTES) {
        finish({ status: "error", windows: [], error: "codex output too large", updatedAtMs: now })
        return
      }
      buf += String(chunk)
      for (;;) {
        const nl = buf.indexOf("\n")
        if (nl === -1) break
        const line = buf.slice(0, nl).trim()
        buf = buf.slice(nl + 1)
        if (!line) continue

        let msg: Record<string, unknown>
        try {
          msg = JSON.parse(line) as Record<string, unknown>
        } catch {
          continue
        }

        if (!msg || typeof msg !== "object") continue
        if (msg.id === 1 && !initialized) {
          initialized = true
          if (msg.error) {
            finish({
              status: "error",
              windows: [],
              error: "codex initialization failed",
              updatedAtMs: now,
            })
            return
          }
          send({ jsonrpc: "2.0", method: "initialized" })
          send({ jsonrpc: "2.0", id: 2, method: "account/rateLimits/read", params: {} })
          continue
        }

        if (msg.id === 2) {
          if (msg.error) {
            finish({
              status: "error",
              windows: [],
              error: "codex quota request failed",
              updatedAtMs: now,
            })
            return
          }
          const result = (msg.result ?? {}) as {
            rateLimits?: RawRateLimitSnapshot
            rateLimitsByLimitId?: Record<string, RawRateLimitSnapshot>
          }
          const snap = result.rateLimits ?? result.rateLimitsByLimitId?.codex
          const windows: WindowQuota[] = []

          if (snap?.primary && typeof snap.primary.usedPercent === "number" && Number.isFinite(snap.primary.usedPercent)) {
            const used = Math.max(0, Math.min(100, snap.primary.usedPercent))
            windows.push({
              label: formatWindowLabel(snap.primary.windowDurationMins, "5h"),
              usedPercent: used,
              remainingPercent: Math.max(0, 100 - used),
              resetsAtMs:
                typeof snap.primary.resetsAt === "number"
                  ? snap.primary.resetsAt * 1000
                  : undefined,
            })
          }

          if (snap?.secondary && typeof snap.secondary.usedPercent === "number" && Number.isFinite(snap.secondary.usedPercent)) {
            const used = Math.max(0, Math.min(100, snap.secondary.usedPercent))
            windows.push({
              label: formatWindowLabel(snap.secondary.windowDurationMins, "7d"),
              usedPercent: used,
              remainingPercent: Math.max(0, 100 - used),
              resetsAtMs:
                typeof snap.secondary.resetsAt === "number"
                  ? snap.secondary.resetsAt * 1000
                  : undefined,
            })
          }

          finish({
            status: windows.length ? "ok" : "error",
            error: windows.length ? undefined : "no quota windows",
            planType: typeof snap?.planType === "string" ? snap.planType : undefined,
            windows,
            updatedAtMs: Date.now(),
          })
          return
        }
      }
    })

    send({
      jsonrpc: "2.0",
      id: 1,
      method: "initialize",
      params: {
        clientInfo: {
          name: "opencode-quota-sidebar",
          title: "OpenCode Quota Sidebar",
          version: "0.1.0",
        },
      },
    })
  })
}

function formatAgyBucketLabel(id: string): string {
  const lower = id.toLowerCase()
  const windowTag =
    lower.includes("weekly") || lower.includes("7d")
      ? "7d"
      : lower.includes("5h")
        ? "5h"
        : lower.includes("daily") || lower.includes("24h")
          ? "24h"
          : ""

  if (lower.includes("gemini")) {
    const tier = lower.includes("pro")
      ? "Gemini Pro"
      : lower.includes("flash")
        ? "Gemini Flash"
        : "Gemini"
    return windowTag ? `${tier} ${windowTag}` : tier
  }
  if (lower.includes("claude")) {
    return windowTag ? `Claude ${windowTag}` : "Claude"
  }
  if (lower.includes("argon")) {
    return windowTag ? `Argon ${windowTag}` : "Argon"
  }
  return id
}

interface RawAgyBucket {
  remaining_fraction?: number
  remaining_amount?: number
  reset_time?: string
  reset_in_seconds?: number
  disabled?: boolean
}

interface RawAgyQuota {
  plan_tier?: string
  updated_at?: number
  quota?: Record<string, RawAgyBucket>
}

function parseAgyQuota(parsed: RawAgyQuota, updatedAtMs: number): AgyQuotaState {
  const entries = Object.entries(parsed.quota ?? {})
  const geminiFirst = entries.sort(([a], [b]) => {
    const aGem = a.toLowerCase().includes("gemini") ? 0 : 1
    const bGem = b.toLowerCase().includes("gemini") ? 0 : 1
    return aGem - bGem || a.localeCompare(b)
  })

  const buckets: AgyQuotaBucket[] = geminiFirst.map(([id, item]) => {
    let resetsAtMs: number | undefined
    if (typeof item.reset_time === "string") {
      const ts = Date.parse(item.reset_time)
      if (Number.isFinite(ts)) resetsAtMs = ts
    } else if (typeof item.reset_in_seconds === "number") {
      resetsAtMs = updatedAtMs + item.reset_in_seconds * 1000
    }

    const remainingPercent =
      typeof item.remaining_fraction === "number" && Number.isFinite(item.remaining_fraction)
        ? Math.max(0, Math.min(100, Math.round(item.remaining_fraction * 100)))
        : undefined

    return {
      id,
      label: formatAgyBucketLabel(id),
      remainingPercent,
      remainingAmount:
        typeof item.remaining_amount === "number" ? item.remaining_amount : undefined,
      resetsAtMs,
      disabled: item.disabled === true,
    }
  })

  if (!buckets.some((item) => ["gemini-5h", "gemini-weekly"].includes(item.id)
      && (item.remainingPercent !== undefined || item.remainingAmount !== undefined || item.disabled))) {
    return { status: "error", buckets: [], error: "no Gemini quota" }
  }
  return {
    status: "ok",
    planTier: parsed.plan_tier,
    buckets,
    stale: Date.now() - updatedAtMs > AGY_STALE_MS,
    updatedAtMs,
  }
}

async function readAgyQuotaFile(cachePath: string): Promise<AgyQuotaState> {
  try {
    const [raw, fileStat] = await Promise.all([readFile(cachePath, "utf8"), stat(cachePath)])
    const parsed = JSON.parse(raw) as RawAgyQuota
    const updatedAtMs =
      typeof parsed.updated_at === "number" ? parsed.updated_at : fileStat.mtimeMs
    return parseAgyQuota(parsed, updatedAtMs)
  } catch (err) {
    const code = (err as NodeJS.ErrnoException | undefined)?.code
    if (code === "ENOENT") {
      return { status: "missing", buckets: [] }
    }
    return {
      status: "error",
      buckets: [],
      error: err instanceof Error ? err.message : String(err),
    }
  }
}

export async function readAgyQuota(): Promise<AgyQuotaState> {
  return readAgyQuotaFile(getAgyQuotaCachePath())
}

function readAgyUsage(): Promise<RawAgyQuota> {
  return new Promise((resolve, reject) => {
    const bin = process.env.AGY_BIN?.trim() || "agy"
    const proc = spawn(bin, ["usage", "--json"], {
      stdio: ["ignore", "pipe", "ignore"],
      env: process.env,
    })
    let finished = false
    let output = ""
    let bytes = 0
    const finish = (err?: Error, quota?: RawAgyQuota) => {
      if (finished) return
      finished = true
      clearTimeout(timer)
      if (err) reject(err)
      else resolve(quota!)
    }
    const timer = setTimeout(() => {
      proc.kill("SIGKILL")
      finish(new Error("agy usage timed out"))
    }, AGY_TIMEOUT_MS)

    proc.stdout.on("data", (chunk: Buffer) => {
      bytes += chunk.length
      if (bytes > MAX_OUTPUT_BYTES) {
        proc.kill("SIGKILL")
        finish(new Error("agy usage output too large"))
        return
      }
      output += chunk.toString("utf8")
    })
    proc.on("error", () => finish(new Error("agy usage unavailable")))
    proc.on("close", (code) => {
      if (finished) return
      if (code !== 0) {
        finish(new Error(`agy usage exited (${code ?? "unknown"})`))
        return
      }
      try {
        const result = JSON.parse(output) as {
          status?: string
          command?: {
            name?: string
            data?: { groups?: Array<{ buckets?: Array<RawAgyBucket & { id?: string }> }> }
          }
        }
        if (result.status !== "SUCCESS" || result.command?.name !== "usage") {
          throw new Error("agy usage failed")
        }
        const groups = result.command.data?.groups
        if (!Array.isArray(groups)) throw new Error("agy usage returned no quota")
        const buckets = groups.flatMap((group) =>
          Array.isArray(group.buckets) ? group.buckets : [],
        )
        const quota: Record<string, RawAgyBucket> = {}
        for (const id of ["gemini-5h", "gemini-weekly"]) {
          const bucket = buckets.find((item) => item.id === id)
          if (
            !bucket ||
            typeof bucket.remaining_fraction !== "number" ||
            !Number.isFinite(bucket.remaining_fraction)
          ) {
            continue
          }
          quota[id] = {
            remaining_fraction: bucket.remaining_fraction,
            reset_time: bucket.reset_time,
            reset_in_seconds: bucket.reset_in_seconds,
          }
        }
        if (!Object.keys(quota).length) throw new Error("agy usage missing Gemini quota")
        finish(undefined, { quota, updated_at: Date.now() })
      } catch (err) {
        finish(
          new Error(
            err instanceof SyntaxError ? "agy usage returned invalid JSON" : (err as Error).message,
          ),
        )
      }
    })
  })
}

async function saveAgyQuota(parsed: RawAgyQuota): Promise<void> {
  const cachePath = getAgyUsageCachePath()
  const tempPath = `${cachePath}.tmp.${process.pid}.${randomUUID()}`
  await mkdir(path.dirname(cachePath), { recursive: true, mode: 0o700 })
  try {
    await writeFile(tempPath, JSON.stringify(parsed), { flag: "wx", mode: 0o600 })
    await rename(tempPath, cachePath)
  } finally {
    await unlink(tempPath).catch(() => {})
  }
}

export const fetchAgyQuota = cachedQuota(async (): Promise<AgyQuotaState> => {
  try {
    const parsed = await readAgyUsage()
    // Cache only the Gemini windows. Keep the independent statusLine cache intact.
    await saveAgyQuota(parsed).catch(() => {})
    return parseAgyQuota(parsed, parsed.updated_at!)
  } catch (err) {
    const [usage, statusLine] = await Promise.all([
      readAgyQuotaFile(getAgyUsageCachePath()), readAgyQuota(),
    ])
    const cached = (usage.updatedAtMs ?? 0) > (statusLine.updatedAtMs ?? 0) ? usage : statusLine
    const error = err instanceof Error ? err.message : "agy usage failed"
    return cached.status === "ok"
      ? { ...cached, stale: true, error }
      : { status: "error", buckets: [], error }
  }
})

async function readOpenRouterManagementKey(): Promise<string | undefined> {
  const fromEnv = process.env.OPENROUTER_MANAGEMENT_KEY?.trim()
  if (fromEnv) return fromEnv

  const configDir = process.env.XDG_CONFIG_HOME?.trim() || path.join(os.homedir(), ".config")
  const keyPath = path.join(configDir, "opencode", "openrouter-management-key")
  try {
    const fileStat = await stat(keyPath)
    if (!fileStat.isFile() || (fileStat.mode & 0o077) !== 0) {
      throw new Error("管理密钥文件权限须为 600")
    }
    return (await readFile(keyPath, "utf8")).trim() || undefined
  } catch (err) {
    if ((err as NodeJS.ErrnoException).code === "ENOENT") return undefined
    throw err
  }
}

export async function fetchOpenRouterBalance(): Promise<OpenRouterBalanceState> {
  let key: string | undefined
  try {
    key = await readOpenRouterManagementKey()
  } catch {
    return { status: "error", error: "管理密钥文件不可读或权限不安全" }
  }
  if (!key) return { status: "missing" }

  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), OPENROUTER_TIMEOUT_MS)
  try {
    const response = await fetch("https://openrouter.ai/api/v1/credits", {
      headers: { Authorization: `Bearer ${key}` },
      signal: controller.signal,
    })
    if (!response.ok) {
      return {
        status: "error",
        error:
          response.status === 401
            ? "管理密钥无效或已过期"
            : response.status === 403
              ? "需要账户级只读管理密钥"
              : `HTTP ${response.status}`,
      }
    }

    const result = (await response.json()) as {
      data?: { total_credits?: unknown; total_usage?: unknown }
    }
    const credits = result?.data?.total_credits
    const usage = result?.data?.total_usage
    if (
      typeof credits !== "number" ||
      !Number.isFinite(credits) ||
      typeof usage !== "number" ||
      !Number.isFinite(usage)
    ) {
      return { status: "error", error: "余额数据无效" }
    }
    return { status: "ok", remainingUSD: credits - usage }
  } catch (err) {
    return {
      status: "error",
      error: (err as Error).name === "AbortError" ? "请求超时" : "余额获取失败",
    }
  } finally {
    clearTimeout(timer)
  }
}
