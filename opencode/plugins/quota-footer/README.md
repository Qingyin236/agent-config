# OpenCode Quota Footer Plugin (`local.quota-footer`)

在 OpenCode 原生主题下，于两个轻量位置展示 **GPT-Plus 剩余额度**、**Gemini Pro 剩余额度** 与 **OpenRouter 余额**：

1. **首页右下角底栏（`home.footer`）**
   - 左侧保留原生 `⊙ N MCP /mcps`；
   - 右侧紧挨版本号展示：`● Plus 5h 100% · 7d 87%  ● Gemini Pro 5h 84% · 7d 92% (4h25m)  ● OpenRouter $9.84  2.x.x`。
2. **对话页右侧边栏（`sidebar.content`）**
   - 紧凑双行展示（避免 42 列侧边栏截断）：
     ```text
     ● Plus 100%·87%  ● OR $9.84               ↻
     ● Gemini Pro 84%·92%
     ```
   - 点击该区域或输入 `/quota` 即可立即刷新三项额度。

## 交互与数据源

- **模型联动高亮**：使用 OpenAI/Codex 模型时高亮 `Plus`，使用 `Antigravity (ACP)` / Gemini 模型时高亮 `Gemini Pro`，切到 OpenRouter 模型时高亮 `OpenRouter`。
- **刷新机制**：HTTP 额度 60 秒轮询、Gemini Pro 后台空闲 180 秒轮询（不阻塞 HTTP 秒开）；每次 AI 回复结束后延迟 2.5 秒防抖刷新当前相关额度；点击底栏/侧边栏或输入 `/quota` 立即强制刷新全部。
- **凭据与合规查询**：
  - GPT-Plus：优先只读读取 `~/.codex/auth.json`，无凭据或过期时回退读取 `~/.local/share/opencode/opencode.db`。
  - Gemini Pro：直接调用 Google 官方 `agy --print /usage --output-format json`（0 Token 消耗、不提取任何私有 OAuth Token）。
  - OpenRouter：支持 `openrouterManagementKey`（或环境变量 `OPENROUTER_MANAGEMENT_KEY`）查全账号总余额，留空时自动复用 OpenCode 已保存的普通 Key。
