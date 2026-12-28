# Contributing

Thanks for helping improve `blender-mcp-skill`. Issues and pull requests are welcome.

## Ground rules

1. **Keep `SKILL.md` small.** It is a router, not a textbook: details belong in `references/`. An agent pays for every token it loads.
2. **Verify Blender API claims on a live Blender** before adding them. Mark each line in `references/api-changes-5x.md` as *verified* (with the version) or *reported*, and include the introspection code that checks it.
3. **Never invent tool parameters.** Tool facts live in `references/tools.md` and must match the actual MCP server descriptions.
4. **Money is sacred.** Any change touching paid generation must keep the consent and job-handle rules intact.
5. **English is the primary language.** `README.md` is the source of truth; update the translations (`README.ru.md`, `README.es.md`, `README.zh-CN.md`, `README.de.md`) when the meaning changes.

## Practical checks before a PR

- Run `scripts/scene_audit.py` against a scene in Blender 5.3 - it must print valid JSON.
- Any new bpy snippet should actually run in Blender (ideally 5.3 and 4.x if claim is version-neutral).
- If you edit `docs/index.html`, keep the site dependency-free (no build step, no external JS).
- Keep paths machine-neutral (`tempfile.gettempdir()`, `os.path.abspath`) - no personal home directories.

## Reporting a bug

Open an issue with:

- Blender version (`bpy.app.version_string`), OS, MCP client (OpenCode / Hermes Agent);
- the tool call or snippet that failed;
- the full error text and what the scene looked like.
