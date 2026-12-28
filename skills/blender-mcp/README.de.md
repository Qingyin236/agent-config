# blender-mcp-skill

**Universeller Blender-MCP-Skill für OpenCode und Hermes Agent** — ein einzelnes `SKILL.md`-Paket, das einem KI-Agenten beibringt, eine laufende Blender-Sitzung über den Blender-MCP-Server (`mcp-for-blender`, früher `blender-mcp`) zu steuern: bpy-Skripting, Szenen-Inspektion, Asset-Bibliotheken, KI-Generierung von 3D / Bildern / Videos, QA und kostensichere Abläufe.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Blender](https://img.shields.io/badge/Blender-5.3-EA7600)](https://www.blender.org/)
[![MCP](https://img.shields.io/badge/MCP-mcp--for--blender-8A2BE2)](https://github.com/ahujasid/blender-mcp)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-SKILL.md-2496ED)](https://agentskills.io/)

**Sprachen:** [English](README.md) | [Русский](README.ru.md) | [Español](README.es.md) | [中文](README.zh-CN.md) | **Deutsch**

![Hero-Render einer Studioszene, gebaut mit den bpy-Rezepten des Skills](docs/screenshots/01_hero.png)

## Überblick

[Blender MCP](https://github.com/ahujasid/blender-mcp) verbindet jedes LLM mit einem laufenden Blender: Ein Add-on in Blender führt Python aus (`bpy`, `bmesh`, `mathutils`), und der MCP-Server stellt 12 Werkzeuge für Szenen-Info, Vorschau-Renderings, Asset-Bibliotheken und KI-Generierung bereit.

Dieses Repository verpackt das als portablen **Agent Skill** (das `SKILL.md`-Format von [agentskills.io](https://agentskills.io/)), der unverändert in **OpenCode** und **Hermes Agent** funktioniert. Enthalten ist das Betriebswissen, das ein Agent braucht, um den MCP-Server *gut* zu nutzen: verifizierte bpy-Rezepte, API-Hinweise zu Blender 5.x, Regeln zu Kosten und Job-Handles sowie ein Nur-Lese-Skript zur Szenenprüfung.

## Funktionen

- **Volle Abdeckung aller 12 Werkzeuge** des Blender-MCP-Servers.
- **Erprobtes bpy-Kochbuch**: `bmesh`-Bearbeitung, `temp_override`, ausgewertete Meshes, numpy `foreach_get`, Slotted Actions, GLTF-Fallen, Checkpoints.
- **Blender-5.x-API-Hinweise**: jeder Eintrag markiert als *verifiziert* (Introspektion an Blender 5.3.0) oder *gemeldet*, plus Code zur erneuten Prüfung.
- **Nur-Lese-QA-Prüfung** (`scripts/scene_audit.py`): Non-Manifold-Kanten getrennt von offenen Rändern, nicht angewandter Maßstab, leere Material-Slots, fehlende Texturen, Objekte unter dem Boden, verwaiste Daten.
- **Kostensicherheit**: bezahlte Generierung nur mit Zustimmung; Job-Handles werden fortgesetzt statt neu abgerechnet.
- **Progressive Offenlegung**: kompakter `SKILL.md`-Router plus tiefe Referenzen, die nur bei Bedarf geladen werden.
- **Läuft in beiden Ökosystemen**: OpenCode (`~/.config/opencode/skills`) und Hermes Agent (`~/.hermes/skills`), global oder pro Projekt.

## Screenshots

Gerendert in **Blender 5.3** (Cycles) mit Code aus `references/bpy-cookbook.md` — eine Studioszene mit 24 Objekten, prozeduralen Materialien, Kamera und Licht. Szenendatei: [`docs/demo_scene.blend`](docs/demo_scene.blend).

| Hauptansicht | Nahaufnahme | Draufsicht |
|---|---|---|
| ![Hauptansicht](docs/screenshots/01_hero.png) | ![Nahaufnahme](docs/screenshots/02_closeup.png) | ![Draufsicht](docs/screenshots/03_top.png) |

Mini-Website: **https://ildargiv.github.io/blender-mcp-skill/**

## Schnellstart

**Voraussetzungen:** Blender 4.x+ (verifiziert auf 5.3), Blender-MCP-Add-on und ein MCP-fähiger Client (OpenCode oder Hermes Agent).

```powershell
git clone https://github.com/ildargiv/blender-mcp-skill
```

### OpenCode

```powershell
# global
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.config\opencode\skills\blender-mcp"
# oder pro Projekt
Copy-Item -Recurse blender-mcp-skill "<project>\.opencode\skills\blender-mcp"
```

### Hermes Agent

```powershell
Copy-Item -Recurse blender-mcp-skill "C:\Users\<user>\.hermes\skills\blender-mcp"
# oder pro Projekt: <project>\.hermes\skills\blender-mcp
# Cross-Tool-Konvention: <project>\.agents\skills\blender-mcp
```

### Blender-MCP-Add-on

```powershell
uvx mcp-for-blender install-addon
```

Blender öffnen, das Add-on bei Bedarf aktivieren und den Chat mit dem Agenten starten.

## Inhalt

```
blender-mcp/
├── SKILL.md                     # Router: Modi, Karte der 12 Werkzeuge, 19 Regeln, API-Tabelle
├── references/
│   ├── tools.md                 # jedes Werkzeug: Parameter, Defaults, Limits, Preise
│   ├── workflows.md             # 13 Rezepte: Inspektion, Modellierung, Assets, Generierung, Video, QA, Export
│   ├── bpy-cookbook.md          # verifizierte Snippets für execute_blender_code
│   ├── api-changes-5x.md        # API-Tabelle 4.x → 5.x: verifiziert / gemeldet
│   └── troubleshooting.md       # 16 Fehlerbilder und Lösungen
├── scripts/
│   └── scene_audit.py           # Nur-Lese-Szenenprüfung → kompaktes JSON
└── docs/                        # Demo-Szene, Renderings, Audit-Ausgabe, Mini-Website
```

## Funktionsweise

| Anfrage | Was der Agent lädt |
|---|---|
| „Mach mir eine Lampe in Blender“ | `SKILL.md` → `references/workflows.md` (Modellierung) → `bpy-cookbook.md` |
| „Importiere ein Sonnenuntergangs-HDRI“ | `SKILL.md` → `tools.md` (Assets) → Rezept 3 |
| „Generiere eine 3D-Truhe“ | `SKILL.md` → `tools.md` (`generate_3d`) → Kostenregeln |
| „Ist die Szene exportbereit?“ | `SKILL.md` → `scripts/scene_audit.py` → `workflows.md` (QA-Gate) |
| Altes Skript scheitert mit AttributeError | `SKILL.md` → `api-changes-5x.md` |
| MCP verbindet nicht | `SKILL.md` → `troubleshooting.md` |

Die Beschreibung im `SKILL.md`-Frontmatter sorgt dafür, dass der Agent den Skill bei Blender-MCP-Aufgaben automatisch wählt.

## Verifiziert auf Blender 5.3.0

Beispiele durch Introspektion geprüfter Fakten statt Erinnerung:

- `action.fcurves` gibt es nicht mehr → `action.layers[0].strips[0].channelbag(action.slots[0]).fcurves`
- `scene.node_tree` → `scene.compositing_node_group`
- Principled-Sockets umbenannt: `Subsurface Weight`, `Transmission Weight`, `Coat Weight`, `Emission Color`, `Specular IOR Level`
- Boolean-Solver: `FLOAT`, `EXACT`, `MANIFOLD` (kein `FAST`)
- `transform_apply()` wendet standardmäßig Location/Rotation/Scale an
- `mesh.use_auto_smooth` entfernt
- Engine-Enum zeigt nicht alle Werte (`BLENDER_EEVEE`) → immer in `try/except` zuweisen

## QA-Beispiel

`scripts/scene_audit.py` auf der Demo-Szene (vollständige Ausgabe: [`docs/audit_output.txt`](docs/audit_output.txt)):

| Objekte | Dreiecke | Materialien | Probleme | Ergebnis |
|---|---|---|---|---|
| 24 (20 Meshes, 2 Lichter, Kamera, Empty) | 1.130 | 6 | 0 | ✅ |

## Beispiel-Prompts

- „Baue eine gemütliche Leseecke in Blender und zeig mir ein Rendering.“
- „Importiere eine Holzfußboden-Textur von Poly Haven und ein Studio-HDRI.“
- „Generiere eine 3D-Truhe, skaliere sie auf 1 m und stell sie auf den Boden.“
- „Führe die Szenenprüfung aus und behebe alles vor dem GLB-Export.“
- „Animierte die Kamera und mach daraus ein kurzes Video.“ (der Skill erzwingt das 4-Schritte-Freigabeprotokoll)

## FAQ

### Was ist Blender MCP?
Ein MCP-Server plus Blender-Add-on, mit dem ein KI-Agent Python in einer laufenden Blender-Sitzung ausführen und Werkzeuge für Szenen-Info, Vorschauen, Assets und KI-Generierung nutzen kann.

### Funktioniert der Skill außerhalb von OpenCode und Hermes Agent?
Ja. Es ist ein normales `SKILL.md`-Paket im agentskills.io-Format; jeder Client mit Unterstützung dieses Formats kann es laden.

### Welche Blender-Versionen werden unterstützt?
Blender 4.x und neuer. Alle API-Hinweise wurden auf Blender 5.3.0 verifiziert; Gaussian-World-Generierung benötigt Blender 5.3+.

### Ist es kostenlos?
Der Skill und Blender sind kostenlos (MIT / GPL). Bezahlt werden nur optionale KI-Generatoren in Blender MCP, die der Skill nur mit Zustimmung aufruft.

## Mitwirken

Issues und Pull Requests sind willkommen. Siehe [CONTRIBUTING.md](CONTRIBUTING.md).

## Lizenz

[MIT](LICENSE) © ildargiv
