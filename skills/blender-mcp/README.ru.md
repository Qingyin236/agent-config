# blender-mcp-skill

**Универсальный навык Blender MCP для OpenCode и Hermes Agent** — единый пакет `SKILL.md`, который учит ИИ-агента работать с живой сессией Blender через MCP-сервер Blender (`mcp-for-blender`, ранее `blender-mcp`): bpy-скрипты, осмотр сцены, библиотеки ассетов, генерация 3D / изображений / видео, QA и безопасные по деньгам сценарии.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Blender](https://img.shields.io/badge/Blender-5.3-EA7600)](https://www.blender.org/)
[![MCP](https://img.shields.io/badge/MCP-mcp--for--blender-8A2BE2)](https://github.com/ahujasid/blender-mcp)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-SKILL.md-2496ED)](https://agentskills.io/)

**Языки:** [English](README.md) | **Русский** | [Español](README.es.md) | [中文](README.zh-CN.md) | [Deutsch](README.de.md)

![Герой-рендер студийной сцены, собранной по bpy-рецептам скилла](docs/screenshots/01_hero.png)

## Обзор

[Blender MCP](https://github.com/ahujasid/blender-mcp) подключает любую LLM к запущенному Blender: аддон внутри Blender исполняет Python (`bpy`, `bmesh`, `mathutils`), а MCP-сервер даёт 12 инструментов для осмотра сцены, превью-рендера, библиотек ассетов и ИИ-генерации.

Этот репозиторий упаковывает эту возможность в переносимый **Agent Skill** (формат `SKILL.md` от [agentskills.io](https://agentskills.io/)), который одинаково работает в **OpenCode** и **Hermes Agent**. Внутри — операционные знания, нужные агенту для *качественной* работы с MCP: проверенные bpy-рецепты, заметки об API Blender 5.x, правила про деньги и job-хэндлы, read-only скрипт аудита сцены.

## Возможности

- **Все 12 инструментов** Blender MCP: `get_addon_status`, `get_scene_info`, `look`, `execute_blender_code`, `search_assets`, `import_asset`, `generate_3d`, `generate_image`, `generate_video`, `generate_gaussian_world`, `record_trajectory_feedback`, `disable_telemetry`.
- **Проверенная bpy-книга рецептов**: правки через `bmesh`, `temp_override`, evaluated-меши, numpy `foreach_get`, slotted actions, грабли GLTF, чекпоинты.
- **Заметки об API Blender 5.x**: каждая строка помечена «проверено» (интроспекция на живом Blender 5.3.0) или «по отчётам», плюс код для перепроверки.
- **Read-only QA-аудит** (`scripts/scene_audit.py`): non-manifold рёбра отдельно от открытых границ, не применённый масштаб, пустые слоты материалов, битые текстуры, объекты под землёй, осиротевшие данные.
- **Безопасность денег**: платная генерация только с согласия, job-хэндлы продолжаются, а не оплачиваются заново.
- **Прогрессивная загрузка**: компактный роутер `SKILL.md` и подробные справочники, которые подгружаются при необходимости — скилл стоит мало контекста.
- **Работает в двух экосистемах**: OpenCode (`~/.config/opencode/skills`) и Hermes Agent (`~/.hermes/skills`), глобально или в проекте.

## Скриншоты

Отрендерено в **Blender 5.3** (Cycles) кодом из `references/bpy-cookbook.md` — студийная сцена из 24 объектов с процедурными материалами, камерой и светом. Файл сцены: [`docs/demo_scene.blend`](docs/demo_scene.blend).

| Герой-ракурс | Крупный план | Вид сверху |
|---|---|---|
| ![Герой](docs/screenshots/01_hero.png) | ![Крупный план](docs/screenshots/02_closeup.png) | ![Вид сверху](docs/screenshots/03_top.png) |

Мини-сайт с той же галереей: **https://ildargiv.github.io/blender-mcp-skill/**

## Быстрый старт

**Требования:** Blender 4.x+ (проверено на 5.3), аддон Blender MCP и MCP-клиент (OpenCode или Hermes Agent).

```powershell
git clone https://github.com/ildargiv/blender-mcp-skill
```

### OpenCode

```powershell
# глобально
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.config\opencode\skills\blender-mcp"
# или в проект
Copy-Item -Recurse blender-mcp-skill "<project>\.opencode\skills\blender-mcp"
```

### Hermes Agent

```powershell
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.hermes\skills\blender-mcp"
# или в проект: <project>\.hermes\skills\blender-mcp
# кросс-инструментальный каталог: <project>\.agents\skills\blender-mcp
```

### Аддон Blender MCP

```powershell
uvx mcp-for-blender install-addon
```

Откройте Blender, при необходимости включите аддон и запускайте чат с агентом.

## Что внутри

```
blender-mcp/
├── SKILL.md                     # роутер: режимы, карта 12 инструментов, 19 правил, API-таблица
├── references/
│   ├── tools.md                 # все инструменты: параметры, дефолты, лимиты, цены
│   ├── workflows.md             # 13 рецептов: осмотр, моделирование, ассеты, генерация, видео, QA, экспорт
│   ├── bpy-cookbook.md          # проверенные сниппеты для execute_blender_code
│   ├── api-changes-5x.md        # таблица API 4.x → 5.x: проверено / по отчётам
│   └── troubleshooting.md       # 16 сбоев и их лечение
├── scripts/
│   └── scene_audit.py           # read-only аудит сцены → компактный JSON
└── docs/                        # демо-сцена, рендеры, вывод аудита, мини-сайт
```

## Как работает скилл

| Запрос | Что загружает агент |
|---|---|
| «Сделай лампу в Blender» | `SKILL.md` → `references/workflows.md` (моделирование) → `bpy-cookbook.md` |
| «Импортируй HDRI заката» | `SKILL.md` → `tools.md` (ассеты) → рецепт 3 |
| «Сгенерируй 3D-сундук» | `SKILL.md` → `tools.md` (`generate_3d`) → правила цен |
| «Сцена готова к экспорту?» | `SKILL.md` → `scripts/scene_audit.py` → `workflows.md` (QA-гейт) |
| Старый скрипт падает с AttributeError | `SKILL.md` → `api-changes-5x.md` |
| MCP не подключается | `SKILL.md` → `troubleshooting.md` |

Описание во frontmatter `SKILL.md` — то, по чему агент автоматически выбирает скилл для Blender-MCP задач.

## Проверено на Blender 5.3.0

Примеры фактов, снятых интроспекцией, а не по памяти:

- `action.fcurves` больше нет → `action.layers[0].strips[0].channelbag(action.slots[0]).fcurves`
- `scene.node_tree` → `scene.compositing_node_group`
- Переименованы сокеты Principled: `Subsurface Weight`, `Transmission Weight`, `Coat Weight`, `Emission Color`, `Specular IOR Level`
- Boolean-солверы: `FLOAT`, `EXACT`, `MANIFOLD` (без `FAST`)
- `transform_apply()` по умолчанию применяет location/rotation/scale
- `mesh.use_auto_smooth` удалён
- Enum движков недопоказывает (`BLENDER_EEVEE`) → присваивать в `try/except`

## Пример QA

`scripts/scene_audit.py` на демо-сцене (полный вывод: [`docs/audit_output.txt`](docs/audit_output.txt)):

| Объекты | Треугольники | Материалы | Проблемы | Итог |
|---|---|---|---|---|
| 24 (20 мешей, 2 света, камера, empty) | 1 130 | 6 | 0 | ✅ |

## Примеры запросов

- «Собери уютный уголок для чтения в Blender и покажи рендер.»
- «Импортируй текстуру деревянного пола из Poly Haven и студийный HDRI.»
- «Сгенерируй 3D-сундук, отмасштабируй до 1 м и поставь на землю.»
- «Прогони аудит сцены и исправь всё перед экспортом в GLB.»
- «Анимируй камеру и сделай из этого короткое видео.» (скилл требует 4-шаговый протокол согласования)

## FAQ

### Что такое Blender MCP?
MCP-сервер плюс аддон Blender, которые позволяют ИИ-агенту исполнять Python в живой сессии Blender и пользоваться инструментами сцены, превью, ассетов и ИИ-генерации.

### Работает ли скилл вне OpenCode и Hermes Agent?
Да. Это обычный пакет `SKILL.md` в формате agentskills.io; его может загрузить любой клиент с поддержкой формата (Claude Code, Codex и другие используют ту же конвенцию).

### Какие версии Blender поддерживаются?
Blender 4.x и новее. Все заметки об API проверены на Blender 5.3.0; генерация Gaussian-миров требует Blender 5.3+.

### Это бесплатно?
Скилл и Blender бесплатны (MIT / GPL). Платятся только опциональные ИИ-генераторы (3D, изображения, видео, миры) внутри Blender MCP, и скилл вызывает их только с вашего согласия.

### Почему не просто скормить модели документацию Blender?
Документация говорит, что существует; этот скилл говорит, что *ломается*, что стоит денег и что проверять перед словом «готово» — именно то, в чём агенты ошибаются на практике.

## Участие

Issues и pull requests приветствуются. См. [CONTRIBUTING.md](CONTRIBUTING.md).

## Лицензия

[MIT](LICENSE) © ildargiv
