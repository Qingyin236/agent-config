---
name: lceda-pro
description: 使用嘉立创EDA专业版命令行客户端 (lceda-pro) 读取、检查、绘制原理图与 PCB，运行 DRC/ERC，或导出 BOM、网表、Gerber 与截图。
---

# 嘉立创EDA专业版 CLI 操作规范

可执行文件路径：`D:\software\lceda-pro\lceda-pro.exe`（已在 PATH 中，直接调用 `lceda-pro`）。
详细命令与文件格式见同目录的 `cli-for-ai.md`（注意文档里的 `easyeda-pro` 在本机统一替换为 `lceda-pro`）。

## 必循流程
1. **先探活**：每次任务开始先执行 `lceda-pro doctor | Out-String` 确认 `"ok": true` 且 `"connected": true`，再用 `lceda-pro session list | Out-String` 获取当前已打开的 `sessionId`。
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