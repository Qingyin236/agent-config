# Blender API: 4.x → 5.x, что ломает старые туториалы и память модели

Каждая строка: «что писали раньше» → «как в 5.x». Статус:

- **Проверено** — проверено на Blender 5.3.0 (headless introspection) при написании скилла.
- **По отчётам** — утверждают внешние Blender-скиллы/документация; перед использованием перепроверить на живой версии.

## Таблица

| Раньше | В 5.x | Статус |
|---|---|---|
| `action.fcurves` | `action.layers[0].strips[0].channelbag(action.slots[0]).fcurves` (slotted actions: `action.layers`, `action.slots`) | **Проверено**: `hasattr(action, "fcurves") == False`, `layers == True`, `slots == 1` |
| `scene.node_tree` (композитор) | `scene.compositing_node_group` | **Проверено**: `node_tree` отсутствует, `compositing_node_group` есть |
| `BLENDER_EEVEE_NEXT` | `BLENDER_EEVEE` | **Проверено**: в 5.3 идентификатор `BLENDER_EEVEE` |
| Principled: `Subsurface` | `Subsurface Weight` (+ `Subsurface Radius`, `Subsurface Scale`, `Subsurface IOR`, `Subsurface Anisotropy`) | **Проверено** списком входов 5.3 |
| Principled: `Transmission` | `Transmission Weight` (+ `Transmission Dispersion Scale`, `Transmission Dispersion Abbe Number`) | **Проверено** |
| Principled: `Clearcoat` | `Coat Weight` (+ `Coat Roughness`, `Coat IOR`, `Coat Tint`, `Coat Normal`) | **Проверено** |
| Principled: `Emission` | `Emission Color` + `Emission Strength` | **Проверено** |
| Principled: `Specular` | `Specular IOR Level` (+ `Specular Tint`) | **Проверено** |
| Principled: `Sheen` | `Sheen Weight` (+ `Sheen Roughness`, `Sheen Tint`) | **Проверено** |
| Principled: — | новые входы `Thin Wall`, `Thin Film Thickness`, `Thin Film IOR` | **Проверено** |
| `mesh.use_auto_smooth` | удалён: `bpy.ops.object.shade_auto_smooth()` или `set_sharp_from_angle` | **Проверено**: свойства нет |
| Boolean solver `FAST` | `FLOAT`, `EXACT`, `MANIFOLD` | **Проверено** enum модификатора |
| `bpy.ops.import_scene.obj` | `bpy.ops.wm.obj_import` (STL: `wm.stl_import`, PLY: `wm.ply_import`) | **Проверено**: оба имени существуют в 5.3, но использовать `wm.*_import` |
| `material.use_nodes = True` для нового материала | новые материалы уже имеют node tree | **Проверено**: `use_nodes == True` по умолчанию |
| `bpy.ops.object.transform_apply(scale=True)` «только масштаб» | применяет **всё**: по умолчанию location/rotation/scale = True. Для только scale: `location=False, rotation=False` | **Проверено** default-значения |
| `import bgl` | `import gpu` (в background сначала `gpu.init()`, 5.2+) | По отчётам |
| `mod["Socket_2"] = x` (Geometry Nodes) | `mod.properties.inputs.Socket_2.value` | По отчётам (5.2); `NodesModifier.properties` в 5.3 существует — **проверено** |
| `scene["cycles"]` как dict | к `bpy.props` больше нет dict-доступа | По отчётам |
| `transform_apply(scale=True)` на объекте с родителем | сначала `parent_clear(type='CLEAR_KEEP_TRANSFORM')` | Правило практики |

## Как проверить самому (живой Blender)

Отправить в `execute_blender_code` (или `blender --background --python-expr`):

```python
import bpy
T = bpy.types
print("VERSION", bpy.app.version_string)
print("ENGINES", [i.identifier for i in T.RenderSettings.bl_rna.properties["engine"].enum_items])
print("HAS scene.node_tree", hasattr(bpy.context.scene, "node_tree"))
print("HAS compositing_node_group", hasattr(bpy.context.scene, "compositing_node_group"))
print("MESH use_auto_smooth", "use_auto_smooth" in T.Mesh.bl_rna.properties)
print("BOOLEAN solvers", [i.identifier for i in T.BooleanModifier.bl_rna.properties["solver"].enum_items])

mat = bpy.data.materials.new("Probe")
bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
print("PRINCIPLED", [s.name for s in bsdf.inputs])

obj = bpy.data.objects.new("Probe", None)
bpy.context.collection.objects.link(obj)
obj.keyframe_insert("location", frame=1)
act = obj.animation_data.action
print("ACTION fcurves", hasattr(act, "fcurves"), "layers", hasattr(act, "layers"), "slots", len(act.slots))

ta = bpy.ops.object.transform_apply.get_rna_type()
print("TRANSFORM_APPLY defaults", {k: ta.properties[k].default for k in ("location", "rotation", "scale")})
```

## Практические правила

1. **Enum читать, а не помнить**: `[i.identifier for i in T.bl_rna.properties[p].enum_items]`. Динамические списки (движки, view transform) могут недопоказывать значения: присваивать в `try/except TypeError` и читать текст ошибки.
2. **Не хардкодить имена узлов и сокетов** из старых туториалов: узлы искать по `type`, сокеты проверять `print([s.name for s in node.inputs])`.
3. **Ошибки AttributeError/KeyError после старого кода** — первым делом искать строку в этой таблице.
4. **Версию фиксировать в отчёте**: `print(bpy.app.version_string)` в первом шаге сессии.
