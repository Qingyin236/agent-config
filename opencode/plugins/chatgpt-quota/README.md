# ChatGPT quota for OpenCode Desktop

Adds a bottom status bar with remaining subscription quota and reset countdowns.
The center of the bar shows the active DeepSeek API account's balance in its
original currency (CNY and/or USD). It uses OpenCode's existing DeepSeek key
connection to query the official `https://api.deepseek.com/user/balance`
endpoint; it never copies or returns the key. ChatGPT and DeepSeek refresh
independently and cache results for 60 seconds. A missing/invalid key or an
unavailable response displays a status instead of an invented zero balance.
This is an API account balance, not the DeepSeek website's chat quota.
Requires OpenCode V2's GUI plugin SDK. Supports both legacy Codex model sign-ins
and newer ChatGPT token-sharing model sign-ins.

## New ChatGPT sign-in (OpenCode 2.3.0+)

The new model token cannot read the Codex usage endpoint. Click **连接额度** in
the status bar to authorize a **separate quota connection** using the same
ChatGPT account. This does not activate, replace, or delete any OpenAI model credential.

- Uses the official Codex browser OAuth flow with PKCE and state validation.
- Listens only on localhost port 1455 or 1457 for up to ten minutes.
- Credentials are stored and refreshed by OpenCode under the plugin's separate
  `chatgpt-quota` integration, not in configuration, plugin storage, or token files.
- The quota credential is bound to the model credential ID present when authorization
  starts; switching model accounts requires a new quota authorization.
- The bar explicitly labels the masked source account and **Codex account allowance,
  not per-app limits**. The user must choose the same account when signing in.
- A fresh authorization is required; other existing OpenAI logins are never silently reused.
- Cancel an in-progress authorization with **取消授权**. Reauthorize with **重新授权**.

Legacy `chatgpt-browser` / `chatgpt-headless` model sign-ins can still query directly.
**Official usage** opens `https://chatgpt.com/settings/usage`.

- Automatically queries every 60 seconds while the window is visible; returning to the window also checks.
- Updates countdowns every second. A passed reset is shown as “waiting for quota update”, not an assumed 100%.
- ChatGPT OAuth and DeepSeek API key are read only through their respective
  active OpenCode connections; credentials stay in the server process.
- Sends a GET to `https://chatgpt.com/backend-api/wham/usage`, the usage endpoint used by Codex.
- RPC output contains only display data (plan, percentages, reset timestamps,
  currency and total balance) and safe status messages.
- No credential file copy, database editing, API key, or third-party service.
- In-memory cache, single-flight requests, 15-second fetch timeout, and five-minute backoff on HTTP 429.
- OpenAI's usage endpoint is not a stable public API; upstream changes may require an update.
- Data is account-wide, not the token count or billing estimate of the current OpenCode conversation.

## Install / disable

Configured globally in `~/.config/opencode/opencode.jsonc` via `./plugins/chatgpt-quota`.
Disable the GUI in **Settings > Extensions > Plugins**, or remove this plugin's config entry to disable the whole plugin.
No desktop installation files are modified. Keep the unrelated `timeline-full-width` plugin entry.

## Test

Requires Node 24 (only built-in modules; all HTTP responses and OAuth credentials in tests are fake):

```sh
node --test test/usage.test.cjs test/auth.test.cjs
```

The GUI is a self-contained CommonJS entry without JSX or build dependencies.
Its RPC schema and countdown helper intentionally mirror `contract.ts` and `usage.cjs`; tests check they stay in sync.
