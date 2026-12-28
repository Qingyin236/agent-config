---
name: lceda-pro
description: 使用嘉立创EDA专业版命令行客户端 (lceda-pro) 读取、检查、绘制原理图与 PCB，运行 DRC/ERC，或导出 BOM、网表、Gerber 与截图。
---

# 嘉立创EDA专业版 CLI 操作规范

优先使用用户指定的 `LCEDA_PRO_BIN`，否则查找 PATH 中的 `lceda-pro`。
详细命令与文件格式见同目录的 `cli-for-ai.md`，将示例中的 `easyeda-pro` 替换为已找到的程序。
程序不可用时报告缺失项，勿猜测安装盘符。以下两组命令按当前 Shell 选用。

```bash
eda="${LCEDA_PRO_BIN:-lceda-pro}"
command -v "$eda" && "$eda" doctor
# 仅在探活成功后：
"$eda" session list
```

```powershell
$eda = $env:LCEDA_PRO_BIN
if (!$eda) { $eda = (Get-Command lceda-pro -CommandType Application -ErrorAction Stop).Source }
& $eda doctor | Out-String
# 仅在探活成功后：
& $eda session list | Out-String
```

## 必循流程
1. **先探活**：先通过 `doctor` 确认 `"ok": true` 且 `"connected": true`，再用 `session list` 获取当前已打开的 `sessionId`。多个会话时核对工程名与目标文件。
2. **严禁盲猜 API**：调用 `eda.*` 前，先用 `lceda-pro doc api` -> `--class-name <类>` -> `--method-name <方法>` 查清签名与示例。
3. **执行 JS 规范**：
   - 始终附带 `--ext-uuid eda` 以获取完整权限；
   - 在 Windows PowerShell 中，多行 JS 一律先写入临时 `.js` 文件，再用 `--code (Get-Content -Raw .\tmp.js)` 传入，避免引号转义出错；
   - 文件路径统一使用正斜杠（如 `C:/Users/...`）。
4. **结果校验**：每步检查返回 JSON 的最外层 `ok` 字段；保存或修改后等待 5~10 秒再跑 DRC 或截图。
5. **安全边界**：
   - 默认只做只读检查（查连接、列器件、跑 DRC、导 BOM/网表/截图）；
   - 任何修改原理图/PCB、保存覆盖、删除文件或关闭用户已有窗口的操作，执行前必须先向用户确认；
   - 仅关闭本任务自己通过 `open` 新建的临时会话（`session close --session <id> --destroy`）。
