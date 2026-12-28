# bpy-cookbook для `execute_blender_code`

Проверенные шаблоны Python для живого Blender (5.x). Работайте маленькими шагами и печатайте
то, что нужно узнать. В каждом новом вызове `execute_blender_code` — свежее пространство имён:
импорты повторяются каждый раз (модули кэшируются в `sys.modules`, это дёшево).

```python
import bpy, bmesh, traceback
from mathutils import Vector
print("BLENDER", bpy.app.version_string)
```

## Содержание

1. [Инспекция сцены](#1-инспекция-сцены)
2. [Контекст и операторы](#2-контекст-и-операторы)
3. [Edit Mode через bmesh](#3-edit-mode-через-bmesh)
4. [Evaluated data и большие меши](#4-evaluated-data-и-большие-меши)
5. [Создание объектов и коллекции](#5-создание-объектов-и-коллекции)
6. [Материалы и их аудит](#6-материалы-и-их-аудит)
7. [Масштаб и посадка на землю](#7-масштаб-и-посадка-на-землю)
8. [Модификаторы и освобождённые данные](#8-модификаторы-и-освобождённые-данные)
9. [Анимация (slotted actions)](#9-анимация-slotted-actions)
10. [Камера и свет](#10-камера-и-свет)
11. [Рендер, пути, сохранение](#11-рендер-пути-сохранение)
12. [Экспорт и GLTF-грабли](#12-экспорт-и-gltf-грабли)
13. [Чекпоинты и уборка](#13-чекпоинты-и-уборка)
14. [QA-сниппеты и безопасные шаблоны](#14-qa-сниппеты-и-безопасные-шаблоны)

---

## 1. Инспекция сцены

```python
import bpy

print("=== OBJECTS ===")
for o in bpy.context.scene.objects:
    print(f"{o.name:40s} {o.type:8s} loc={tuple(round(v,3) for v in o.location)} "
          f"dim={tuple(round(v,3) for v in o.dimensions)} hide={o.hide_get()}")

print("=== COLLECTIONS ===", [c.name for c in bpy.data.collections])
print("ACTIVE:", bpy.context.view_layer.objects.active)
print("SELECTED:", [o.name for o in bpy.context.selected_objects])
print("MODE:", bpy.context.mode)
```

Настройки сцены:

```python
scene = bpy.context.scene
print("FILE:", bpy.data.filepath, "DIRTY:", bpy.data.is_dirty)
print("ENGINE:", scene.render.engine)
print("FRAMES:", scene.frame_start, scene.frame_end, "fps:", scene.render.fps)
print("RES:", scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage, "%")
print("CAMERA:", scene.camera.name if scene.camera else None)
print("WORLD:", scene.world.name if scene.world else None)
print("UNITS:", scene.unit_settings.system, scene.unit_settings.scale_length)
```

Данные:

```python
for m in bpy.data.meshes:
    print("MESH", m.name, "verts", len(m.vertices), "polys", len(m.polygons), "users", m.users)
for m in bpy.data.materials:
    print("MAT", m.name, "users", m.users)
for i in bpy.data.images:
    print("IMG", i.name, i.size[:], i.filepath)
```

## 2. Контекст и операторы

```python
def make_active(obj):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

def ensure_object_mode():
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
```

Оператор без выделения в UI — через `temp_override`:

```python
ensure_object_mode()
with bpy.context.temp_override(object=obj, active_object=obj,
                              selected_objects=[obj], selected_editable_objects=[obj]):
    res = bpy.ops.object.modifier_apply(modifier="Bevel")
print("RESULT", res)   # должно быть {'FINISHED'}
```

Объединение объектов:

```python
ensure_object_mode()
for o in bpy.context.view_layer.objects:
    o.select_set(False)
for name in ["Cube", "Cylinder"]:
    bpy.data.objects[name].select_set(True)
bpy.context.view_layer.objects.active = bpy.data.objects["Cube"]
bpy.ops.object.join()   # результат в активном объекте
```

Дублирование (для повторов уже оплаченной генерации):

```python
make_active(obj)
bpy.ops.object.duplicate()
dup = bpy.context.active_object
dup.location.x += 2.0
dup.name = obj.name + "_copy"
```

## 3. Edit Mode через bmesh

`obj.data` не обновляется в Edit Mode. Правильный путь:

```python
bpy.context.view_layer.objects.active = obj
bpy.ops.object.mode_set(mode="EDIT")
bm = bmesh.from_edit_mesh(obj.data)

for v in bm.verts:
    if v.co.z < 0:
        v.co.z = 0.0

bmesh.update_edit_mesh(obj.data)
bpy.ops.object.mode_set(mode="OBJECT")
print("DONE", len(obj.data.vertices))
```

Чистка меша в Object Mode через `bmesh`:

```python
bm = bmesh.new()
bm.from_mesh(obj.data)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=bm.edges)
bm.to_mesh(obj.data)
bm.free()
obj.data.update()
print("CLEANED", len(obj.data.vertices))
```

## 4. Evaluated data и большие меши

Результат с модификаторами (обязательно `to_mesh_clear`):

```python
dg = bpy.context.evaluated_depsgraph_get()
ob_eval = obj.evaluated_get(dg)
me_eval = ob_eval.to_mesh()
try:
    print("EVAL", len(me_eval.vertices), len(me_eval.polygons))
finally:
    ob_eval.to_mesh_clear()
```

Большие меши — numpy через `foreach_get` (без циклов по вершинам):

```python
import numpy as np
me = obj.data
n = len(me.vertices)
co = np.empty(n * 3, dtype=np.float32)
me.vertices.foreach_get("co", co)
co = co.reshape(n, 3)
print("MIN", co.min(axis=0), "MAX", co.max(axis=0))

# Без numpy можно так же через foreach_get в list
vals = [0.0] * (n * 3)
me.vertices.foreach_get("co", vals)
```

Массовая правка через foreach_set:

```python
co[:, 2] = np.maximum(co[:, 2], 0.0)   # поднять всё ниже нуля
me.vertices.foreach_set("co", co.ravel())
me.update()
```

Перед чтением `matrix_world` после изменения трансформаций: `bpy.context.view_layer.update()`.

## 5. Создание объектов и коллекции

```python
import bpy, bmesh

mesh = bpy.data.meshes.new("MyMesh")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)   # create_uvsphere(bm, u_segments=32, v_segments=16, radius=0.5)
bm.to_mesh(mesh)
bm.free()

obj = bpy.data.objects.new("MyCube", mesh)
bpy.context.collection.objects.link(obj)
obj.location = (2, 0, 0.5)
print("CREATED", obj.name)
```

Коллекция:

```python
col = bpy.data.collections.get("Props") or bpy.data.collections.new("Props")
if col.name not in bpy.context.scene.collection.children:
    bpy.context.scene.collection.children.link(col)
if obj.name not in col.objects:
    col.objects.link(obj)
# убрать объект из старой коллекции, если он не должен быть в двух
# bpy.context.collection.objects.unlink(obj)
```

Единицы:

```python
us = bpy.context.scene.unit_settings
us.system = "METRIC"
us.scale_length = 1.0
us.length_unit = "METERS"
```

Импорт:

```python
bpy.ops.wm.obj_import(filepath=r"C:\path\model.obj")     # 4.x+/5.x
# bpy.ops.wm.stl_import(filepath=...)
# bpy.ops.import_scene.gltf(filepath=r"C:\path\model.glb")
print("IMPORTED:", [o.name for o in bpy.context.selected_objects])
```

## 6. Материалы и их аудит

```python
mat = bpy.data.materials.new("MyMat")
# в 5.x новые материалы уже с node tree; use_nodes ставить не обязательно
bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
bsdf.inputs["Base Color"].default_value = (0.05, 0.3, 0.8, 1.0)
bsdf.inputs["Metallic"].default_value = 0.0
bsdf.inputs["Roughness"].default_value = 0.35

obj.data.materials.append(mat)         # добавить слот
# obj.data.materials.clear(); obj.data.materials.append(mat)  # заменить все
print("MATERIAL", mat.name, "on", obj.name)
```

Проверить имена входов своей версии (не угадывать):

```python
print([s.name for s in bsdf.inputs])
```

Аудит материалов перед экспортом:

```python
for mat in bpy.data.materials:
    if not mat.node_tree:
        print("NO NODES", mat.name)
        continue
    if not any(n.type == "BSDF_PRINCIPLED" for n in mat.node_tree.nodes):
        print("NO PRINCIPLED", mat.name)
    for n in mat.node_tree.nodes:
        if n.type in {"TEX_NOISE", "TEX_VORONOI", "TEX_WAVE", "TEX_MAGIC", "VALTORGB"}:
            print("PROCEDURAL (не уйдёт в glTF)", mat.name, n.type)
        if n.type == "TEX_IMAGE" and n.image:
            print("IMAGE", mat.name, n.image.filepath, n.image.size[:])
```

Текстура в материал:

```python
img = bpy.data.images.load(r"C:\path\texture.png")
tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
tex.image = img
mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
```

`material.diffuse_color` влияет только на viewport/solid-режим, не на рендер.

## 7. Масштаб и посадка на землю

```python
from mathutils import Vector

def world_bbox(obj):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    pts = [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx, mx - mn

def fit_to_size(obj, target):
    mn, mx, size = world_bbox(obj)
    obj.scale *= target / max(size)
    return world_bbox(obj)

def drop_to_ground(obj):
    mn, mx, size = world_bbox(obj)
    obj.location.z -= mn.z
    return world_bbox(obj)

mn, mx, size = fit_to_size(obj, 1.0)   # стул ≈ 1 м
drop_to_ground(obj)
print("SIZE", tuple(round(v, 3) for v in size), "MINZ", round(world_bbox(obj)[0].z, 4))
```

Проверка не применённых трансформаций:

```python
for o in bpy.context.scene.objects:
    if any(abs(s - 1) > 1e-4 for s in o.scale):
        print("UNAPPLIED SCALE", o.name, tuple(round(s, 4) for s in o.scale))
    if o.scale.x * o.scale.y * o.scale.z < 0:
        print("NEGATIVE SCALE (перевернёт нормали при экспорте)", o.name)
```

## 8. Модификаторы и освобождённые данные

```python
make_active(obj)
mod = obj.modifiers.new("Bevel", "BEVEL")
mod.width = 0.02
mod.segments = 3
bpy.ops.object.modifier_apply(modifier=mod.name)   # активный объект + Object Mode
print("MODIFIERS LEFT:", [m.name for m in obj.modifiers])
```

Subdivision без применения:

```python
mod = obj.modifiers.new("Subdiv", "SUBSURF")
mod.levels = 2
mod.render_levels = 2
```

**Освобождённые данные**: после apply/remove модификатора или удаления объекта старые Python-ссылки
(`mod`, `obj`) указывают в никуда. Сначала собрать имена (`[m.name for m in obj.modifiers]`), потом
действовать по именам через `bpy.data`.

## 9. Анимация (slotted actions)

```python
obj.location = (0, 0, 0); obj.keyframe_insert("location", frame=1)
obj.location = (0, 0, 2); obj.keyframe_insert("location", frame=60)

scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 60
scene.render.fps = 24
print("FRAME", scene.frame_current)
```

Доступ к f-кривым в 5.x (в 5.3 `action.fcurves` больше нет):

```python
act = obj.animation_data.action
if hasattr(act, "fcurves"):
    fcurves = act.fcurves                                  # старые версии
else:
    fcurves = act.layers[0].strips[0].channelbag(act.slots[0]).fcurves   # 5.x
for fc in fcurves:
    for kp in fc.keyframe_points:
        kp.interpolation = "BEZIER"
    print("FCURVE", fc.data_path, fc.array_index, len(fc.keyframe_points))
```

Переключение кадра и оценка позы:

```python
scene.frame_set(30)
bpy.context.view_layer.update()
print("LOC @30", tuple(round(v, 3) for v in obj.matrix_world.translation))
```

## 10. Камера и свет

```python
cam_data = bpy.data.cameras.new("Cam")
cam = bpy.data.objects.new("Cam", cam_data)
bpy.context.collection.objects.link(cam)
cam.location = (7, -7, 5)
bpy.context.scene.camera = cam

con = cam.constraints.new("TRACK_TO")
con.target = obj
con.track_axis = "TRACK_NEGATIVE_Z"
con.up_axis = "UP_Y"

sun_data = bpy.data.lights.new("Sun", "SUN")
sun_data.energy = 3.0
sun = bpy.data.objects.new("Sun", sun_data)
bpy.context.collection.objects.link(sun)
sun.rotation_euler = (0.8, 0.2, 0.5)
print("CAMERA", cam.name, "SUN", sun.name)
```

## 11. Рендер, пути, сохранение

```python
import os, tempfile
scene = bpy.context.scene
scene.render.filepath = os.path.join(tempfile.gettempdir(), "render.png")
scene.render.image_settings.file_format = "PNG"
bpy.ops.render.render(write_still=True)
p = bpy.path.abspath(scene.render.filepath)
print("WROTE", p, os.path.exists(p), os.path.getsize(p) if os.path.exists(p) else 0)
```

Безопасная смена движка (динамический enum может недопоказывать значения):

```python
print("ENGINE BEFORE:", bpy.context.scene.render.engine)
try:
    bpy.context.scene.render.engine = "CYCLES"
except TypeError as e:
    print("ENGINE ERROR:", e)   # текст перечислит допустимые значения
print("ENGINE AFTER:", bpy.context.scene.render.engine)
print([i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items])
```

Сохранение:

```python
bpy.ops.wm.save_as_mainfile(filepath=r"C:\path\scene.blend")
# чекпоинт-копия, не меняя текущий файл:
bpy.ops.wm.save_as_mainfile(filepath=r"C:\path\checkpoint.blend", copy=True)
```

## 12. Экспорт и GLTF-грабли

```python
import os
out = os.path.abspath(r"C:\path\out.glb")
bpy.ops.export_scene.gltf(
    filepath=out,
    export_format="GLB",
    export_apply=False,          # не запекать модификаторы: Array иначе раздувает файл в разы
    export_animations=True,
    export_nla_strips=True,
    export_cameras=True,
    export_lights=False,
    export_draco_mesh_compression_enable=False,   # Draco применять последним шагом
)
print("EXISTS", os.path.exists(out), os.path.getsize(out) if os.path.exists(out) else 0)
```

Параметры экспортёров меняются между версиями: при ошибке читать сигнатуру, а не гадать.

```python
print([p.identifier for p in bpy.ops.export_scene.gltf.get_rna_type().properties])
```

Что **не** уходит в glTF: процедурные текстуры (Noise, Voronoi, Wave, Color Ramp и т.п.),
сложные Mix Shader. Уходит: плоские значения Principled, image-текстуры (без remap через Color
Ramp), запечённые normal-карты. Если нужна процедурная красота в GLB — запекать в изображения.

Оптимизация GLB вне Blender (`gltf-transform`):

```
npx @gltf-transform/cli inspect out.glb
npx @gltf-transform/cli resize out.glb resized.glb --width 1024 --height 1024
npx @gltf-transform/cli webp resized.glb webp.glb --quality 90
npx @gltf-transform/cli draco webp.glb final.glb    # Draco — последним, он необратим
```

Не использовать `gltf-transform optimize` целиком: в нём есть simplify, который портит геометрию.
Имя меша в glTF может отличаться от Blender (пробелы → `_`, точки убираются): проверять имена в
экспортированном файле, если на них ссылается код.

Другие экспортёры:

```python
bpy.ops.export_scene.fbx(filepath=r"C:\path\out.fbx")
bpy.ops.wm.obj_export(filepath=r"C:\path\out.obj")
bpy.ops.wm.stl_export(filepath=r"C:\path\out.stl", export_selected_objects=True)
print("EXPORTED")
```

## 13. Чекпоинты и уборка

```python
import os, time, tempfile
backup = os.path.join(os.path.dirname(bpy.data.filepath) or tempfile.gettempdir(),
                      f"checkpoint_{time.strftime('%Y%m%d_%H%M%S')}.blend")
bpy.ops.wm.save_as_mainfile(filepath=backup, copy=True)
print("CHECKPOINT", backup)
```

Открыть чекпоинт (только с согласия пользователя: файл перезагрузится):

```python
bpy.ops.wm.open_mainfile(filepath=backup)
```

Уборка осиротевших данных:

```python
bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
print("PURGED")
```

## 14. QA-сниппеты и безопасные шаблоны

Обёртка, которая не оставит сцену в неизвестном состоянии молча:

```python
import traceback
try:
    # --- ваш код ---
    print("OK")
except Exception:
    traceback.print_exc()
```

Проверка топологии меша:

```python
import bmesh
def mesh_issues(obj, max_faces=500_000):
    me = obj.data
    if len(me.polygons) > max_faces:
        return {"skipped_big": len(me.polygons)}
    bm = bmesh.new()
    bm.from_mesh(me)
    try:
        return {
            "nonmanifold_edges": sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary),
            "boundary_edges": sum(1 for e in bm.edges if e.is_boundary),   # открытые поверхности
            "loose_verts": sum(1 for v in bm.verts if not v.link_edges),
            "ngons": sum(1 for f in bm.faces if len(f.verts) > 4),
            "degenerate_faces": sum(1 for f in bm.faces if f.calc_area() < 1e-9),
        }
    finally:
        bm.free()

for o in bpy.context.scene.objects:
    if o.type == "MESH":
        print(o.name, mesh_issues(o))
```

Битые текстуры:

```python
import os
for img in bpy.data.images:
    if img.source == "FILE" and not img.packed_file:
        p = bpy.path.abspath(img.filepath)
        if not os.path.exists(p):
            print("MISSING IMAGE", img.name, p)
```

Печать структурированного итога шага:

```python
print("STEP_OK", {
    "objects": len(bpy.data.objects),
    "active": bpy.context.view_layer.objects.active.name if bpy.context.view_layer.objects.active else None,
})
```

Правила:

- Не запускать долгие циклы и `time.sleep` в живом Blender.
- Не вызывать модальные операторы без пользователя.
- После ошибки оператора проверить сцену (`get_scene_info`), а не предполагать.
- Не хардкодить enum: читать из `bl_rna` или ловить `TypeError` с текстом допустимых значений.
- Шейдерные узлы искать по `type`, а не по имени (имена локализуются).
