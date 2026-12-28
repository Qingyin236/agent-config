# blender-mcp-skill

**Skill universal de Blender MCP para OpenCode y Hermes Agent** — un paquete `SKILL.md` que enseña a un agente de IA a trabajar con una sesión de Blender en vivo a través del servidor MCP de Blender (`mcp-for-blender`, antes `blender-mcp`): scripting bpy, inspección de escena, bibliotecas de assets, generación de 3D / imágenes / vídeo, QA y flujos que no malgastan dinero.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Blender](https://img.shields.io/badge/Blender-5.3-EA7600)](https://www.blender.org/)
[![MCP](https://img.shields.io/badge/MCP-mcp--for--blender-8A2BE2)](https://github.com/ahujasid/blender-mcp)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-SKILL.md-2496ED)](https://agentskills.io/)

**Idiomas:** [English](README.md) | [Русский](README.ru.md) | **Español** | [中文](README.zh-CN.md) | [Deutsch](README.de.md)

![Render principal de una escena de estudio creada con las recetas bpy del skill](docs/screenshots/01_hero.png)

## Descripción

[Blender MCP](https://github.com/ahujasid/blender-mcp) conecta cualquier LLM con un Blender en ejecución: un add-on dentro de Blender ejecuta Python (`bpy`, `bmesh`, `mathutils`) y el servidor MCP expone 12 herramientas para inspeccionar la escena, renderizar vistas previas, buscar assets y generar contenido con IA.

Este repositorio empaqueta esa capacidad como un **Agent Skill** portátil (formato `SKILL.md` de [agentskills.io](https://agentskills.io/)) que funciona sin cambios en **OpenCode** y **Hermes Agent**. Incluye el conocimiento operativo que un agente necesita para usar el servidor MCP *bien*: recetas bpy verificadas, notas del API de Blender 5.x, reglas de coste y job handles, y un script de auditoría de escena de solo lectura.

## Características

- **Cobertura de las 12 herramientas** del servidor MCP de Blender.
- **Recetario bpy probado**: `bmesh`, `temp_override`, mallas evaluadas, numpy `foreach_get`, acciones con slots, trampas de GLTF, checkpoints.
- **Notas del API de Blender 5.x** con cada entrada marcada como *verificada* (introspección en Blender 5.3.0) o *reportada*, más el código exacto para re-verificar.
- **Auditoría QA de solo lectura** (`scripts/scene_audit.py`): aristas non-manifold frente a bordes abiertos, escala sin aplicar, slots de material vacíos, texturas ausentes, objetos bajo el suelo, datos huérfanos.
- **Seguridad de coste**: generación de pago solo con consentimiento; los job handles se reanudan en vez de facturarse dos veces.
- **Divulgación progresiva**: un `SKILL.md` compacto como router y referencias profundas que se cargan solo cuando hacen falta.
- **Funciona en ambos ecosistemas**: OpenCode (`~/.config/opencode/skills`) y Hermes Agent (`~/.hermes/skills`), global o por proyecto.

## Capturas

Renderizado en **Blender 5.3** (Cycles) con código de `references/bpy-cookbook.md` — una escena de estudio de 24 objetos con materiales procedurales, cámara e iluminación. Archivo: [`docs/demo_scene.blend`](docs/demo_scene.blend).

| Vista principal | Primer plano | Vista superior |
|---|---|---|
| ![Principal](docs/screenshots/01_hero.png) | ![Primer plano](docs/screenshots/02_closeup.png) | ![Superior](docs/screenshots/03_top.png) |

Mini sitio: **https://ildargiv.github.io/blender-mcp-skill/**

## Inicio rápido

**Requisitos:** Blender 4.x+ (verificado en 5.3), add-on de Blender MCP y un cliente MCP (OpenCode o Hermes Agent).

```powershell
git clone https://github.com/ildargiv/blender-mcp-skill
```

### OpenCode

```powershell
# global
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.config\opencode\skills\blender-mcp"
# o por proyecto
Copy-Item -Recurse blender-mcp-skill "<project>\.opencode\skills\blender-mcp"
```

### Hermes Agent

```powershell
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.hermes\skills\blender-mcp"
# o por proyecto: <project>\.hermes\skills\blender-mcp
# convención cruzada: <project>\.agents\skills\blender-mcp
```

### Add-on de Blender MCP

```powershell
uvx mcp-for-blender install-addon
```

Abre Blender, activa el add-on si hace falta y empieza a chatear con tu agente.

## Contenido

```
blender-mcp/
├── SKILL.md                     # router: modos, mapa de 12 herramientas, 19 reglas, tabla API
├── references/
│   ├── tools.md                 # cada herramienta: parámetros, defaults, límites, precios
│   ├── workflows.md             # 13 recetas: inspección, modelado, assets, generación, vídeo, QA, exportación
│   ├── bpy-cookbook.md          # snippets verificados para execute_blender_code
│   ├── api-changes-5x.md        # tabla API 4.x → 5.x: verificada / reportada
│   └── troubleshooting.md       # 16 fallos y sus soluciones
├── scripts/
│   └── scene_audit.py           # auditoría de escena de solo lectura → JSON compacto
└── docs/                        # escena demo, renders, salida de auditoría, mini sitio
```

## Cómo funciona

| Petición | Qué carga el agente |
|---|---|
| «Hazme una lámpara en Blender» | `SKILL.md` → `references/workflows.md` (modelado) → `bpy-cookbook.md` |
| «Importa un HDRI de atardecer» | `SKILL.md` → `tools.md` (assets) → receta 3 |
| «Genera un cofre 3D» | `SKILL.md` → `tools.md` (`generate_3d`) → reglas de coste |
| «¿La escena está lista para exportar?» | `SKILL.md` → `scripts/scene_audit.py` → `workflows.md` (QA) |
| Un script antiguo falla con AttributeError | `SKILL.md` → `api-changes-5x.md` |
| El MCP no conecta | `SKILL.md` → `troubleshooting.md` |

La descripción del frontmatter de `SKILL.md` es lo que hace que el agente elija el skill automáticamente.

## Verificado en Blender 5.3.0

Ejemplos de hechos comprobados por introspección, no de memoria:

- `action.fcurves` ya no existe → `action.layers[0].strips[0].channelbag(action.slots[0]).fcurves`
- `scene.node_tree` → `scene.compositing_node_group`
- Sockets de Principled renombrados: `Subsurface Weight`, `Transmission Weight`, `Coat Weight`, `Emission Color`, `Specular IOR Level`
- Solvers de Boolean: `FLOAT`, `EXACT`, `MANIFOLD` (sin `FAST`)
- `transform_apply()` aplica location/rotation/scale por defecto
- `mesh.use_auto_smooth` eliminado
- El enum de motores no muestra todos (`BLENDER_EEVEE`) → asignar dentro de `try/except`

## Ejemplo de QA

`scripts/scene_audit.py` sobre la escena demo (salida completa: [`docs/audit_output.txt`](docs/audit_output.txt)):

| Objetos | Triángulos | Materiales | Problemas | Resultado |
|---|---|---|---|---|
| 24 (20 mallas, 2 luces, cámara, empty) | 1 130 | 6 | 0 | ✅ |

## Prompts de ejemplo

- «Construye un rincón de lectura acogedor en Blender y muéstrame un render.»
- «Importa una textura de suelo de madera de Poly Haven y un HDRI de estudio.»
- «Genera un cofre 3D, escálalo a 1 m y ponlo en el suelo.»
- «Ejecuta la auditoría de escena y corrige todo antes de exportar GLB.»
- «Anima la cámara y conviértelo en un vídeo corto.» (el skill exige el protocolo de aprobación de 4 pasos)

## FAQ

### ¿Qué es Blender MCP?
Un servidor MCP más un add-on de Blender que permiten a un agente de IA ejecutar Python en una sesión de Blender en vivo y usar herramientas de escena, vistas previas, assets y generación con IA.

### ¿Funciona fuera de OpenCode y Hermes Agent?
Sí. Es un paquete `SKILL.md` plano en el formato agentskills.io; cualquier cliente compatible puede cargarlo.

### ¿Qué versiones de Blender se soportan?
Blender 4.x y posteriores. Todas las notas del API se verificaron en Blender 5.3.0; la generación de mundos Gaussian requiere Blender 5.3+.

### ¿Es gratis?
El skill y Blender son gratis (MIT / GPL). Solo se paga por los generadores de IA opcionales dentro de Blender MCP, y el skill los llama únicamente con tu consentimiento.

## Contribuir

Issues y pull requests son bienvenidos. Ver [CONTRIBUTING.md](CONTRIBUTING.md).

## Licencia

[MIT](LICENSE) © ildargiv
