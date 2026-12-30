# agent-config

OpenCode 和 agy 共用 `skills/`；OpenCode 的本地插件及配置位于 `opencode/`。
仓库是链接目标，请放在长期保留的位置。更新后可重复执行安装脚本。

## 安装条件

安装需要 Git、Python 3.10+、Bun（`minimal` 可省略 Bun）；客户端使用 OpenCode 2。Windows 另需
PowerShell 7 和 `py -3` 或 `python.exe`。首次获取依赖需要联网。
两端的入口均使用 `scripts/install.py`，安装器只依赖 Python 标准库。

| 功能 | 额外条件 |
|---|---|
| 共享 Skill、Gemini 额度 | 安装并登录 Antigravity CLI (`agy`)，支持 `usage --json` |
| GPT 额度 | 已登录的 `codex`，支持 `app-server --stdio`；可用 `CODEX_BIN`、`AGY_BIN` 指定额度查询程序 |
| agy 状态栏备用缓存 | Bash、`jq`，需自行接入 `agy-statusline-wrapper.sh` |
| OpenCode Browse（默认） | PATH 中的 `browse`、已配对的浏览器扩展，见下文 |
| Playwright MCP（独立测试） | Node.js 20+（含 `npx`）、可用浏览器 |
| Blender MCP | uv（含 `uvx`）、运行中的 Blender 和已启用的 MCP 插件，默认 `127.0.0.1:9876` |
| EPUB 校对 | 校对所用的 Python 环境安装 `beautifulsoup4` |
| EDA | `lceda-pro` CLI 和桌面客户端 |
| Impeccable | 首次使用可能需下载对应平台的引擎 |

## Ubuntu

```bash
git clone https://github.com/Qingyin236/agent-config.git ~/agent-config
cd ~/agent-config
./install.sh --dry-run
./install.sh
./install.sh --check
opencode plugin list
```

如需自动安装 agy 插件，在 `agy/plugins.txt` 中每行写一个插件名或
`name@marketplace`，再运行脚本。未安装 agy 或只有注释时跳过此步骤。

## Windows

在仓库目录运行：

```powershell
pwsh -NoProfile -File .\install.ps1 -DryRun
pwsh -NoProfile -File .\install.ps1
pwsh -NoProfile -File .\install.ps1 -Check
```

目录使用 Junction。配置文件使用符号链接；没有创建权限时改用副本，
此时修改仓库后须重新运行脚本。Windows 的 agy 仅共享 Skill。

## OpenCode Browse

`browser-automation` 默认通过 `browse mcp` 使用已配对的真实浏览器。Playwright MCP
保留给明确指定的任务或经同意的独立测试，Browse 断开时不自动切换。

1. 每台设备安装 [OpenCode Browse 扩展](https://opencode.ai/zh/product/browse)。
2. 使用 Node.js 22+ 执行 `npx --yes @opencode/browse@0.5.3 install --agent none`，
   按提示在浏览器中完成配对。`--agent none` 避免安装器另写客户端配置；
   本仓库负责注册 OpenCode 的 MCP，其他客户端需各自接入。配对信息仅保留在本机。
3. 确认 `browse` 在 OpenCode 的 PATH 中。运行 `browse status` 检查浏览器连接，
   `opencode mcp list` 检查 `browse` 服务。必要时用 `/reload` 重新加载配置。
   若扩展未配对，运行 `browse pair` 并在扩展设置中输入一次性码。

日常任务会新建后台标签页。如需操作已有页面，点击该页的 Browse 扩展按钮共享，
再次点击可收回。登录、2FA、支付等步骤交由本人操作，完成后点 Continue。
真实浏览器会复用登录状态，避免授权无关页面或把状态输出、截图、配对码提交到仓库。

## 选择安装方案

首次默认 `full`，之后根据 OpenCode 的 skills 链接识别已安装的方案。手动移走该链接后，
请明确指定方案。所有方案都安装 CLI 偏好、全局规则和 Provider 策略，两个客户端共享所选技能。

| 方案 | 技能 | 本地插件 | MCP |
|---|---|---|---|
| `full` | 仓库全部 | 全部 | 全部 |
| `minimal` | EPUB | 无 | 无 |
| `development` | EPUB、浏览器、Impeccable | 额度、宽屏 | Browse、Playwright |
| `hardware` | EPUB、EDA、PCB | 额度 | 无 |
| `creative` | EPUB、浏览器、Impeccable、Blender | 额度、宽屏 | Browse、Playwright、Blender |

```bash
./install.sh --profile development --dry-run
./install.sh --profile development
./install.sh --check
```

PowerShell 对应 `.\install.ps1 -Profile development -DryRun`，确认后去掉 `-DryRun`。
切回全部功能时显式指定 `full`。仅 Ubuntu 的 `full` 会处理 `agy/plugins.txt`；
切换方案不会卸载外部插件，其他层级的 OpenCode 配置仍可引入额外功能。

`full` 直接链接仓库；其余方案按 [`manifests/profiles.json`](manifests/profiles.json)
在 `~/.agent-config/views/` 生成目录链接集合和筛选后的配置副本。请修改仓库中的源文件，
变更清单或 MCP 配置后重新安装。保留旧方案目录供恢复使用。为兼容标准库解析，
`opencode/opencode.jsonc` 目前使用严格 JSON 语法（无注释和尾逗号）。

## 预览、诊断和恢复

`--dry-run` 仅显示计划，Windows 是否需要副本在安装时判定。`--check` 在本机
检查命令、配置链接和 Skill 入口；必要项异常退出 1，可选依赖缺失只警告。
含 Browse 的方案会通过 `browse status --json` 检查浏览器连接，仅显示状态。
诊断不检查网站登录状态，也不查询额度。

先安装本地插件依赖和可选 agy 插件，再切换
`~/.config/opencode/{skills,plugins,opencode.jsonc,cli.json,AGENTS.md}` 和
`~/.gemini/config/skills`。已有文件、目录和链接（含失效链接）按原相对路径保存在
`~/.agent-config-backups/<时间戳>-<随机标识>/`，操作清单为 `record.json`。
全局规则由 `opencode/AGENTS.md` 管理；预览会显示现有文件的文本差异，安装时整体替换，
请先合并要保留的规则。不要并发安装。配置切换出错会按相反顺序回滚；
依赖安装、外部插件及仓库内容不在回滚范围内。

| 操作 | Ubuntu | Windows（PowerShell 7） |
|---|---|---|
| 预览恢复 | `./install.sh --restore --dry-run` | `.\install.ps1 -Restore -DryRun` |
| 撤销最近一次有变更的安装 | `./install.sh --restore` | `.\install.ps1 -Restore` |

恢复前校验当前链接目标或副本摘要。变更过的目标会阻止恢复，先另存并核对。
原本不存在的目标将移出配置目录；连续恢复可逐次撤销。恢复链接不会撤销对仓库
文件的编辑。旧版备份没有 `record.json`，需手动移开现有链接或副本，再将原文件移回。
遭遇断电或 `incomplete` 时先保留整个备份目录，按清单核对原路径和 `stage/`、
`removed/` 下的内容，勿递归删除链接指向的目录。

登录凭据保留在本机。直接编辑已链接的配置会改变仓库内容，提交前请检查 `git diff --cached`。

## 额度插件

`quota-sidebar` 每分钟检查本进程缓存，两个来源分别至少间隔 5 分钟查询一次，
失败后按 10、20、30 分钟退避。保留的旧数据标记 `stale`，Gemini 可从本机缓存恢复。
输入 `/quota` 或点击刷新会跳过等待时间，展示可用的重置倒计时；并发请求合并。

## 来源清单

[`manifests/catalog.json`](manifests/catalog.json) 记录 Skill、内置插件入口和依赖。
`local` 表示随本仓库维护；外部 Skill 的来源和版本来自随附文档及元数据，
原始提交号未记录。`externalPlugins` 只记录已有环境中另外发现的插件，不自动安装或
猜测本机项目路径。`agy/plugins.txt` 单独管理 agy 的可选插件。

### 第三方 Skill 更新

运行 `python3 scripts/update_skills.py` 列出来源。自行从可信的发布版本提取单个技能目录，
核实版本、许可证及脚本内容。工具不联网，不执行候选代码。以下为示例（Windows 用 `py -3`）：

```bash
python3 scripts/update_skills.py impeccable --from-dir ../candidate --version 4.13.21
git diff --no-index -- skills/impeccable ../candidate
python3 scripts/update_skills.py impeccable --from-dir ../candidate --version 4.13.21 --apply "预览摘要"
```

将 `预览摘要` 换成第一步输出的完整 SHA-256。摘要用于确认本机候选文件和可执行标志没有
变化，不验证发布者身份。导入前要求目标和清单在 Git 中干净，包括被忽略的文件；
拒绝链接、嵌套仓库和名称不匹配的候选。导入会替换整个技能目录，立即影响已链接的客户端。
检查 `git status`、`git diff` 和新增文件，测试后再提交。安装器的 `--restore` 不回退源码。

## 回归测试

```bash
python3 -m pip install beautifulsoup4
python3 -m unittest discover -s tests -b
bun test tests
```

GitHub Actions 在 Ubuntu 和 Windows 检查安装流程、技能清单、EPUB 校验、额度逻辑及插件打包。
