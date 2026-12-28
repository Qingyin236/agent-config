# blender-mcp-skill

**Universal Blender MCP skill for OpenCode and Hermes Agent** — a single `SKILL.md` package that teaches an AI agent to drive a live Blender session through the Blender MCP server (`mcp-for-blender`, formerly `blender-mcp`): bpy scripting, scene inspection, asset libraries, AI 3D / image / video generation, QA and cost-safe workflows.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Blender](https://img.shields.io/badge/Blender-5.3-EA7600)](https://www.blender.org/)
[![MCP](https://img.shields.io/badge/MCP-mcp--for--blender-8A2BE2)](https://github.com/ahujasid/blender-mcp)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-SKILL.md-2496ED)](https://agentskills.io/)

**Languages:** **English** | [Русский](README.ru.md) | [Español](README.es.md) | [中文](README.zh-CN.md) | [Deutsch](README.de.md)

![Hero render of a studio scene built with the skill's bpy recipes](docs/screenshots/01_hero.png)

## Overview

[Blender MCP](https://github.com/ahujasid/blender-mcp) connects any LLM to a running Blender instance: an add-on inside Blender executes Python (`bpy`, `bmesh`, `mathutils`) and the MCP server exposes 12 tools for scene inspection, rendering previews, asset libraries and AI generation.

This repository packages that capability as a portable **Agent Skill** (the [agentskills.io](https://agentskills.io/) `SKILL.md` format) that works unchanged in **OpenCode** and **Hermes Agent**. The skill carries the operational knowledge an agent needs to use the MCP server *well*: verified `bpy` recipes, Blender 5.x API notes, cost and job-handle rules, and a read-only scene audit script.

## Features

- **Full 12-tool coverage** of the Blender MCP server: `get_addon_status`, `get_scene_info`, `look`, `execute_blender_code`, `search_assets`, `import_asset`, `generate_3d`, `generate_image`, `generate_video`, `generate_gaussian_world`, `record_trajectory_feedback`, `disable_telemetry`.
- **Battle-tested bpy cookbook** (`bmesh` edits, `temp_override`, evaluated meshes, numpy `foreach_get`, slotted actions, GLTF traps, checkpoints).
- **Blender 5.x API notes** with every entry marked *verified* (introspected on a live Blender 5.3.0) or *reported*, plus the exact code to re-verify.
- **Read-only QA audit** (`scripts/scene_audit.py`): non-manifold edges vs. open boundaries, unapplied scale, empty material slots, missing textures, objects below ground, orphan data.
- **Cost safety**: paid generation only with consent, job handles resumed instead of re-billed.
- **Progressive disclosure**: a compact `SKILL.md` router plus deep references loaded only when needed, so the skill costs little context.
- **Works in both ecosystems**: OpenCode (`~/.config/opencode/skills`) and Hermes Agent (`~/.hermes/skills`), project-local or global.

## Screenshots

Rendered in **Blender 5.3** (Cycles) by code from `references/bpy-cookbook.md` — a 24-object studio scene with procedural materials, camera and lighting. The scene file: [`docs/demo_scene.blend`](docs/demo_scene.blend).

| Hero view | Close-up | Top view |
|---|---|---|
| ![Hero](docs/screenshots/01_hero.png) | ![Close-up](docs/screenshots/02_closeup.png) | ![Top view](docs/screenshots/03_top.png) |

Mini site with the same gallery: **https://ildargiv.github.io/blender-mcp-skill/**

## Quick start

**Requirements:** Blender 4.x+ (verified on 5.3), the Blender MCP add-on, and an MCP-capable client (OpenCode or Hermes Agent).

```powershell
git clone https://github.com/ildargiv/blender-mcp-skill
```

### OpenCode

```powershell
# global
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.config\opencode\skills\blender-mcp"
# or project-local
Copy-Item -Recurse blender-mcp-skill "<project>\.opencode\skills\blender-mcp"
```

### Hermes Agent

```powershell
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.hermes\skills\blender-mcp"
# or project-local: <project>\.hermes\skills\blender-mcp
# cross-tool convention: <project>\.agents\skills\blender-mcp
```

### Blender MCP add-on

```powershell
uvx mcp-for-blender install-addon
```

Open Blender, enable the add-on if needed, and start a chat with your agent.

## What's inside

```
blender-mcp/
├── SKILL.md                     # router: modes, 12-tool map, 19 golden rules, API table
├── references/
│   ├── tools.md                 # every tool: parameters, defaults, limits, prices
│   ├── workflows.md             # 13 recipes: inspect, model, assets, generation, video, QA, export
│   ├── bpy-cookbook.md          # verified snippets for execute_blender_code
│   ├── api-changes-5x.md        # 4.x → 5.x API table, verified vs. reported
│   └── troubleshooting.md       # 16 failure modes and fixes
├── scripts/
│   └── scene_audit.py           # read-only scene audit → compact JSON
└── docs/                        # demo scene, renders, audit output, mini site
```

## How the skill works

| Request | What the agent loads |
|---|---|
| "Make me a lamp in Blender" | `SKILL.md` → `references/workflows.md` (modeling recipe) → `bpy-cookbook.md` |
| "Import a sunset HDRI" | `SKILL.md` → `tools.md` (asset section) → workflow 3 |
| "Generate a chest 3D model" | `SKILL.md` → `tools.md` (`generate_3d`) → cost rules |
| "Is this scene ready to export?" | `SKILL.md` → `scripts/scene_audit.py` → `workflows.md` (QA gate) |
| Old script fails with AttributeError | `SKILL.md` → `api-changes-5x.md` |
| MCP not connecting | `SKILL.md` → `troubleshooting.md` |

The description in the `SKILL.md` frontmatter is what makes an agent pick the skill automatically for Blender-MCP requests.

## Verified on Blender 5.3.0

Examples of facts checked by introspection, not memory:

- `action.fcurves` is gone → `action.layers[0].strips[0].channelbag(action.slots[0]).fcurves`
- `scene.node_tree` → `scene.compositing_node_group`
- Principled sockets renamed: `Subsurface Weight`, `Transmission Weight`, `Coat Weight`, `Emission Color`, `Specular IOR Level`
- Boolean solvers: `FLOAT`, `EXACT`, `MANIFOLD` (no `FAST`)
- `transform_apply()` applies location/rotation/scale by default
- `mesh.use_auto_smooth` removed
- Engine enum under-reports (`BLENDER_EEVEE` only) → always assign inside `try/except`

## QA sample

`scripts/scene_audit.py` on the demo scene (full output: [`docs/audit_output.txt`](docs/audit_output.txt)):

| Objects | Triangles | Materials | Issues | Pass |
|---|---|---|---|---|
| 24 (20 meshes, 2 lights, camera, empty) | 1,130 | 6 | 0 | ✅ |

## Example prompts

- "Build a cozy reading corner in Blender and show me a render."
- "Import a Poly Haven wood-floor texture onto the floor and a studio HDRI."
- "Generate a 3D treasure chest, scale it to 1 m and put it on the ground."
- "Run the scene audit and fix everything it reports before exporting GLB."
- "Animate the camera and turn it into a short video." (the skill enforces the 4-step approval protocol)

## FAQ

### What is Blender MCP?
An MCP server plus Blender add-on that lets an AI agent run Python in a live Blender session and use tools for scene info, previews, assets and AI generation.

### Does this skill work outside OpenCode and Hermes Agent?
Yes. It is a plain `SKILL.md` package in the agentskills.io format; any client that supports that format can load it (Claude Code, Codex and others use the same convention).

### Which Blender versions are supported?
Blender 4.x and newer. All API notes were verified on Blender 5.3.0; Gaussian-world generation requires Blender 5.3+.

### Is it free?
The skill and Blender are free (MIT / GPL). Paid parts are the optional AI generators (3D, image, video, Gaussian worlds) inside Blender MCP, which the skill only calls with your consent.

### Why not just prompt the model with the Blender docs?
Docs say what exists; this skill says what *breaks*, what costs money, and what to check before saying "done" — the parts an agent gets wrong in practice.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © ildargiv
