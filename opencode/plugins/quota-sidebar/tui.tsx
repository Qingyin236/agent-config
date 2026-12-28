import { Plugin } from "@opencode/plugin/tui"
import { For, Show, createSignal } from "solid-js"
import {
  fetchCodexQuota,
  fetchAgyQuota,
  type AgyQuotaState,
  type CodexQuotaState,
} from "./quota-fetch.js"

const REFRESH_INTERVAL_MS = 60_000

function percentColor(
  remaining: number | undefined,
  theme: {
    text: {
      muted: unknown
      feedback: {
        error: { base: unknown }
        warning: { base: unknown }
        success: { base: unknown }
      }
    }
  },
) {
  if (remaining === undefined) return theme.text.muted
  if (remaining <= 10) return theme.text.feedback.error.base
  if (remaining <= 25) return theme.text.feedback.warning.base
  return theme.text.muted
}

function formatPlanLabel(planType: string | undefined): string {
  if (!planType) return "ChatGPT"
  const normalized = planType.trim().toLowerCase()
  if (normalized === "plus") return "ChatGPT Plus"
  if (normalized === "pro") return "ChatGPT Pro"
  if (normalized === "team") return "ChatGPT Team"
  return `ChatGPT (${planType})`
}

function isGeminiWindow(id: string): boolean {
  return id === "gemini-5h" || id === "gemini-weekly"
}

export default Plugin.define({
  id: "opencode.sidebar.quota",
  setup(ctx) {
    const [codex, setCodex] = createSignal<CodexQuotaState | null>(null)
    const [agy, setAgy] = createSignal<AgyQuotaState | null>(null)
    const [refreshing, setRefreshing] = createSignal(false)

    let disposed = false
    let inFlight: Promise<void> | null = null

    const refresh = async (notify = false) => {
      if (disposed) return
      if (inFlight) {
        if (notify) {
          await inFlight
          return refresh(true)
        }
        return inFlight
      }

      setRefreshing(true)
      const job = (async () => {
        try {
          const [nextCodex, nextAgy] = await Promise.all([
            fetchCodexQuota(),
            fetchAgyQuota(notify),
          ])
          if (disposed) return
          setCodex(nextCodex)
          setAgy(nextAgy)
          if (notify) {
            const codexOk = nextCodex.status === "ok"
            const agyOk = nextAgy.status === "ok" && !nextAgy.stale
            ctx.ui.toast.show({
              title: "Quota refreshed",
              message: [
                codexOk
                  ? `${formatPlanLabel(nextCodex.planType)} updated`
                  : `GPT: ${nextCodex.error ?? "unavailable"}`,
                agyOk
                  ? "Gemini Pro updated"
                  : `Gemini Pro: ${nextAgy.error ?? "stale quota"}`,
              ].join(" · "),
              variant: codexOk && agyOk ? "success" : "warning",
            })
          }
        } finally {
          inFlight = null
          if (!disposed) setRefreshing(false)
        }
      })()

      inFlight = job
      return job
    }

    void refresh(false)

    const pollTimer = setInterval(() => {
      void refresh(false)
    }, REFRESH_INTERVAL_MS)

    try {
      ctx.keymap.layer(() => ({
        mode: "global",
        commands: [
          {
            id: "quota.refresh",
            title: "Refresh quota sidebar",
            group: "System",
            slash: { name: "quota" },
            palette: true,
            run() {
              void refresh(true)
            },
          },
        ],
      }))
    } catch {
      // ignore if keymap layer is unavailable
    }

    function QuotaSidebar() {
      const theme = ctx.theme

      return (
        <box>
          <box
            position="absolute"
            top={0}
            right={0}
            width={3}
            height={1}
            onMouseUp={() => {
              if (!refreshing()) void refresh(true)
            }}
          >
            <text fg={refreshing() ? theme.text.muted : "#89B4FA"}>
              {refreshing() ? "[…]" : "[↻]"}
            </text>
          </box>
          <Show
            when={codex()}
            fallback={<text fg={theme.text.muted}>GPT Plus  loading...</text>}
          >
            {(c) => (
              <box flexDirection="row" gap={1} marginRight={4}>
                <text fg={theme.text.muted}>
                  {formatPlanLabel(c().planType).replace(/^ChatGPT/, "GPT")}
                </text>
                <Show
                  when={c().status === "ok" && c().windows.length > 0}
                  fallback={
                    <text fg={theme.text.feedback.warning.base}>
                      {`unavailable: ${c().error ?? "no data"}`}
                    </text>
                  }
                >
                  <For each={c().windows}>
                    {(w, index) => (
                      <text fg={percentColor(w.remainingPercent, theme)}>
                        {`${index() ? "· " : ""}${w.label} ${w.remainingPercent}%`}
                      </text>
                    )}
                  </For>
                </Show>
              </box>
            )}
          </Show>

          <Show when={agy()} fallback={<text fg={theme.text.muted}>Gemini Pro  loading...</text>}>
            {(a) => (
              <box flexDirection="row" gap={1}>
                <text fg={theme.text.muted}>
                  Gemini Pro
                  {a().stale ? ` · stale${a().error ? ` (${a().error})` : ""}` : ""}
                </text>
                <Show
                  when={a().status === "ok" && a().buckets.some((b) => isGeminiWindow(b.id))}
                  fallback={
                    <text fg={theme.text.muted}>
                      {a().status === "missing"
                        ? "no quota (agy usage)"
                        : `error: ${a().error ?? "no Gemini quota"}`}
                    </text>
                  }
                >
                  <For each={a().buckets.filter((b) => isGeminiWindow(b.id))}>
                    {(b, index) => (
                      <text fg={percentColor(b.remainingPercent, theme)}>
                        {`${index() ? "· " : ""}${b.label.replace(/^Gemini /, "")} ${
                          b.remainingPercent !== undefined
                            ? `${b.remainingPercent}%`
                            : b.remainingAmount !== undefined
                              ? b.remainingAmount
                              : b.disabled
                                ? "disabled"
                                : "n/a"
                        }`}
                      </text>
                    )}
                  </For>
                </Show>
              </box>
            )}
          </Show>

        </box>
      )
    }

    ctx.ui.slot({
      append: "sidebar.content",
      render: () => <QuotaSidebar />,
    })

    return () => {
      disposed = true
      clearInterval(pollTimer)
    }
  },
})
