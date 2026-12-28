# Changelog

All notable changes to this project are documented here.
Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning [SemVer](https://semver.org/).

## [1.0.0] - 2026-12-06

### Added

- `SKILL.md` - universal Blender MCP skill for OpenCode and Hermes Agent: modes, 12-tool map, 19 golden rules, Blender 5.x API table, verification gate.
- `references/tools.md` - full reference of all 12 MCP tools.
- `references/workflows.md` - 13 recipes (inspect, model, assets, 3D/image/video/Gaussian generation, QA, GLB export, feedback).
- `references/bpy-cookbook.md` - verified bpy snippets (bmesh, temp_override, evaluated data, numpy, materials, animation, export, checkpoints, QA).
- `references/api-changes-5x.md` - 4.x → 5.x API table with verified/reported marks (verified on Blender 5.3.0).
- `references/troubleshooting.md` - 16 failure modes and fixes.
- `scripts/scene_audit.py` - read-only scene audit (topology, scale, materials, textures, grounding, orphans) printing compact JSON.
- Demo studio scene + three Cycles renders in `docs/screenshots/`.
- Mini site (`docs/index.html`) and `llms.txt` for AI search.

### Fixed

- Scene audit no longer counts open boundaries (planes, open shades) as non-manifold; boundary edges are reported separately.
