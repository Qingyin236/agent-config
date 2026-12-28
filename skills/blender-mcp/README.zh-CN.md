# blender-mcp-skill

**适用于 OpenCode 和 Hermes Agent 的通用 Blender MCP 技能** —— 一个 `SKILL.md` 技能包，教会 AI 智能体通过 Blender MCP 服务器（`mcp-for-blender`，原名 `blender-mcp`）操作正在运行的 Blender：bpy 脚本、场景检查、资产库、AI 3D / 图像 / 视频生成、质量检查与成本安全流程。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Blender](https://img.shields.io/badge/Blender-5.3-EA7600)](https://www.blender.org/)
[![MCP](https://img.shields.io/badge/MCP-mcp--for--blender-8A2BE2)](https://github.com/ahujasid/blender-mcp)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-SKILL.md-2496ED)](https://agentskills.io/)

**语言：** [English](README.md) | [Русский](README.ru.md) | [Español](README.es.md) | **中文** | [Deutsch](README.de.md)

![使用技能中的 bpy 配方搭建的影棚场景主视图渲染](docs/screenshots/01_hero.png)

## 简介

[Blender MCP](https://github.com/ahujasid/blender-mcp) 把任意 LLM 连接到正在运行的 Blender：Blender 内的插件执行 Python（`bpy`、`bmesh`、`mathutils`），MCP 服务器提供 12 个工具，用于场景检查、预览渲染、资产库和 AI 生成。

本仓库把这项能力打包为可移植的 **Agent Skill**（[agentskills.io](https://agentskills.io/) 的 `SKILL.md` 格式），在 **OpenCode** 和 **Hermes Agent** 中无需修改即可使用。技能包含智能体用好 MCP 服务器所需的操作知识：经过验证的 bpy 配方、Blender 5.x API 说明、费用与任务句柄规则，以及只读的场景审计脚本。

## 功能

- **覆盖全部 12 个工具**：`get_addon_status`、`get_scene_info`、`look`、`execute_blender_code`、`search_assets`、`import_asset`、`generate_3d`、`generate_image`、`generate_video`、`generate_gaussian_world`、`record_trajectory_feedback`、`disable_telemetry`。
- **实战检验过的 bpy 手册**：`bmesh` 编辑、`temp_override`、求值网格、numpy `foreach_get`、槽位动画、GLTF 陷阱、检查点。
- **Blender 5.x API 说明**：每条都标注为“已验证”（在 Blender 5.3.0 上实机自省）或“据报告”，并附有重新验证的代码。
- **只读 QA 审计**（`scripts/scene_audit.py`）：非流形边与开放边界边分开统计、未应用的缩放、空材质槽、丢失的贴图、地面以下的对象、孤立数据。
- **成本安全**：付费生成必须经用户同意；任务句柄续等而不是重复计费。
- **渐进式加载**：精简的 `SKILL.md` 路由 + 按需加载的详细参考资料，占用上下文很少。
- **双生态可用**：OpenCode（`~/.config/opencode/skills`）和 Hermes Agent（`~/.hermes/skills`），全局或项目级。

## 截图

使用 **Blender 5.3**（Cycles）由 `references/bpy-cookbook.md` 中的代码渲染：24 个对象的影棚场景，含程序化材质、相机和灯光。场景文件：[`docs/demo_scene.blend`](docs/demo_scene.blend)。

| 主视图 | 特写 | 俯视图 |
|---|---|---|
| ![主视图](docs/screenshots/01_hero.png) | ![特写](docs/screenshots/02_closeup.png) | ![俯视图](docs/screenshots/03_top.png) |

迷你站点：**https://ildargiv.github.io/blender-mcp-skill/**

## 快速开始

**要求：** Blender 4.x+（已在 5.3 验证）、Blender MCP 插件和支持 MCP 的客户端（OpenCode 或 Hermes Agent）。

```powershell
git clone https://github.com/ildargiv/blender-mcp-skill
```

### OpenCode

```powershell
# 全局
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.config\opencode\skills\blender-mcp"
# 或项目内
Copy-Item -Recurse blender-mcp-skill "<project>\.opencode\skills\blender-mcp"
```

### Hermes Agent

```powershell
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.hermes\skills\blender-mcp"
# 或项目内: <project>\.hermes\skills\blender-mcp
# 跨工具约定: <project>\.agents\skills\blender-mcp
```

### Blender MCP 插件

```powershell
uvx mcp-for-blender install-addon
```

打开 Blender，必要时启用插件，然后与智能体开始对话。

## 内容结构

```
blender-mcp/
├── SKILL.md                     # 路由：模式、12 工具地图、19 条规则、API 表
├── references/
│   ├── tools.md                 # 每个工具：参数、默认值、限制、价格
│   ├── workflows.md             # 13 个配方：检查、建模、资产、生成、视频、QA、导出
│   ├── bpy-cookbook.md          # execute_blender_code 的已验证代码片段
│   ├── api-changes-5x.md        # 4.x → 5.x API 表：已验证 / 据报告
│   └── troubleshooting.md       # 16 种故障与修复
├── scripts/
│   └── scene_audit.py           # 只读场景审计 → 紧凑 JSON
└── docs/                        # 演示场景、渲染图、审计输出、迷你站点
```

## 工作原理

| 请求 | 智能体加载什么 |
|---|---|
| “在 Blender 里做个台灯” | `SKILL.md` → `references/workflows.md`（建模）→ `bpy-cookbook.md` |
| “导入日落 HDRI” | `SKILL.md` → `tools.md`（资产）→ 配方 3 |
| “生成一个 3D 宝箱” | `SKILL.md` → `tools.md`（`generate_3d`）→ 费用规则 |
| “场景可以导出了吗？” | `SKILL.md` → `scripts/scene_audit.py` → `workflows.md`（QA 关卡） |
| 旧脚本报 AttributeError | `SKILL.md` → `api-changes-5x.md` |
| MCP 无法连接 | `SKILL.md` → `troubleshooting.md` |

`SKILL.md` frontmatter 中的描述决定智能体何时自动选择该技能。

## 已在 Blender 5.3.0 验证

以下是通过自省而不是凭记忆得到的事实示例：

- `action.fcurves` 已不存在 → `action.layers[0].strips[0].channelbag(action.slots[0]).fcurves`
- `scene.node_tree` → `scene.compositing_node_group`
- Principled 输入改名：`Subsurface Weight`、`Transmission Weight`、`Coat Weight`、`Emission Color`、`Specular IOR Level`
- Boolean 求解器：`FLOAT`、`EXACT`、`MANIFOLD`（没有 `FAST`）
- `transform_apply()` 默认应用位置/旋转/缩放
- `mesh.use_auto_smooth` 已移除
- 引擎枚举显示不全（只有 `BLENDER_EEVEE`）→ 一定要在 `try/except` 中赋值

## QA 示例

`scripts/scene_audit.py` 在演示场景上的结果（完整输出：[`docs/audit_output.txt`](docs/audit_output.txt)）：

| 对象 | 三角形 | 材质 | 问题 | 结果 |
|---|---|---|---|---|
| 24（20 网格、2 灯光、相机、空物体） | 1,130 | 6 | 0 | ✅ |

## 示例提示词

- “在 Blender 里搭一个温馨的阅读角并给我看渲染图。”
- “从 Poly Haven 导入木地板贴图和影棚 HDRI。”
- “生成一个 3D 宝箱，缩放到 1 米并放到地面上。”
- “运行场景审计，修复所有问题后再导出 GLB。”
- “给相机做动画并做成短视频。”（技能会强制 4 步确认流程）

## 常见问题

### 什么是 Blender MCP？
一个 MCP 服务器加 Blender 插件，让 AI 智能体能在正在运行的 Blender 中执行 Python，并使用场景信息、预览、资产和 AI 生成工具。

### 技能能在 OpenCode 和 Hermes Agent 之外使用吗？
可以。它是 agentskills.io 格式的普通 `SKILL.md` 包，任何支持该格式的客户端都能加载。

### 支持哪些 Blender 版本？
Blender 4.x 及以上。所有 API 说明都在 Blender 5.3.0 上验证过；高斯世界生成需要 Blender 5.3+。

### 免费吗？
技能和 Blender 免费（MIT / GPL）。只有 Blender MCP 内可选的 AI 生成器需要付费，技能只会在用户同意后调用它们。

## 贡献

欢迎提交 Issue 和 Pull Request。见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

[MIT](LICENSE) © ildargiv
