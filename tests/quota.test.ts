import { test, expect } from "bun:test"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { cachedQuota, fetchAgyQuota, fetchCodexQuota, formatDurationCompact,
  REFRESH_INTERVAL_MS, type CodexQuotaState } from "../opencode/plugins/quota-sidebar/quota-fetch"

test("cache merges requests, backs off and preserves stale data", async () => {
  const now = Date.now
  let time = now()
  Date.now = () => time
  try {
    let calls = 0
    const run = cachedQuota(async (): Promise<CodexQuotaState> => ({
      status: ++calls === 1 ? "ok" : "error", windows: [], updatedAtMs: time,
    }))
    await Promise.all([run(), run(true)])
    await run()
    expect(calls).toBe(1)
    expect((await run(true)).stale).toBe(true)
    time += REFRESH_INTERVAL_MS
    await run()
    expect(calls).toBe(2)
    time += REFRESH_INTERVAL_MS
    await run()
    expect(calls).toBe(3)
  } finally { Date.now = now }
})

test("compact reset time", () => {
  expect(formatDurationCompact(-1)).toBe("now")
  expect(formatDurationCompact(75 * 60_000)).toBe("1h15m")
})

test.skipIf(process.platform === "win32")("partial Gemini, cached fallback and empty GPT", async () => {
  const dir = mkdtempSync(join(tmpdir(), "quota-"))
  const env = { AGY_BIN: join(dir, "agy"), CODEX_BIN: join(dir, "codex"), XDG_CACHE_HOME: dir }
  const original = { ...process.env }
  Object.assign(process.env, env)
  try {
    writeFileSync(env.AGY_BIN, `#!/bin/sh
echo '{"status":"SUCCESS","command":{"name":"usage","data":{"groups":[{"buckets":[{"id":"gemini-5h","remaining_fraction":0.65}]}]}}}'
`, { mode: 0o700 })
    writeFileSync(env.CODEX_BIN, `#!/bin/sh
read -r init
echo '{"id":1,"result":{}}'
read -r ready
read -r request
echo '{"id":2,"result":{"rateLimits":{}}}'
`, { mode: 0o700 })
    expect((await fetchAgyQuota(true)).buckets[0].remainingPercent).toBe(65)
    rmSync(env.AGY_BIN)
    expect((await fetchAgyQuota(true)).stale).toBe(true)
    expect((await fetchCodexQuota(true)).error).toBe("no quota windows")
  } finally {
    for (const key of Object.keys(env)) {
      if (original[key] === undefined) delete process.env[key]
      else process.env[key] = original[key]
    }
    rmSync(dir, { recursive: true, force: true })
  }
})
