# agent-config

OpenCode 和 agy 共用 `skills/`；OpenCode 的本地插件及配置位于 `opencode/`。
仓库是链接目标，请放在长期保留的位置。更新后可重复执行安装脚本。

## Ubuntu

预先安装 Git、OpenCode 2（`opencode`）、Bun、Antigravity CLI（`agy`）及
Node.js 20+（含 `npx`，用于 Playwright MCP）。首次安装依赖需要联网。

```bash
git clone <仓库地址> ~/agent-config
cd ~/agent-config
./install.sh
opencode plugin list
```

如需自动安装 agy 插件，在 `agy/plugins.txt` 中每行写一个插件名或
`name@marketplace`，再运行脚本。未安装 agy 或只有注释时跳过此步骤。

## Windows

安装相同工具和 PowerShell 7，在仓库目录运行：

```powershell
pwsh -NoProfile -File .\install.ps1
```

目录使用 Junction。配置文件使用符号链接；没有创建权限时改用副本，
此时修改仓库后须重新运行脚本。Windows 的 agy 仅共享 Skill。

## 备份与更新

脚本会先在带 `package.json` 的本地插件中运行 `bun install`，再挂载
`~/.config/opencode/{skills,plugins,opencode.jsonc,cli.json}` 和
`~/.gemini/config/skills`。已有普通文件或目录会按原相对路径移到
`~/.agent-config-backups/<时间戳>/`。恢复时只移除对应链接，再将备份移回。

登录凭据保留在本机。OpenRouter 管理密钥可通过 `OPENROUTER_MANAGEMENT_KEY`
提供。直接编辑已链接的配置会改变仓库内容，提交前请检查 `git diff --cached`。
