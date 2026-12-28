# Пошаговые рецепты Blender MCP

Каждый рецепт: цель → шаги → чем проверить. Всегда передавайте `user_prompt` с дословной
целью пользователя в каждый MCP-вызов.

---

## 0. Выбор режима: live MCP или headless CLI

```
Есть открытый Blender и пользователь ждёт результат?
  ├─ да  → Live MCP: инструменты blender.* (этот скилл)
  └─ нет → Headless CLI:
           "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
             --background --factory-startup --python-exit-code 1
             --python script.py -- args
```

- Без `--python-exit-code` ошибка Python внутри Blender даёт exit code 0.
- Печатать в скрипте `[tag]`-строки с числами: лог Blender шумный, stdout режется.
- Абсолютные пути вывода; после записи проверять `os.path.exists` и размер.
- Не трогать через headless тот .blend, с которым работает live-сессия.

---

## 1. Осмотр незнакомой сцены (всегда первым)

```
1. get_addon_status()
2. get_scene_info(fields=["placement","contents","settings"])
3. look()                                   # общий вид
4. Детали:
   - look(mode="angles", views=["front","right","top"], target=["ИмяОбъекта"])
   - get_scene_info(root="ИмяОбъекта")        # иерархия
   - get_scene_info(query="chair", fields=["placement","materials","modifiers"])
```

Итог пользователю: что в сцене, что выглядит сломанным (topology/weights), что планируется.

---

## 2. Моделирование объектом кодом (execute_blender_code)

```
1. План вслух: что создаю, из чего, где стоит.
2. Создать базу (bmesh / примитив), напечатать имя объекта.
3. look(target=["НовыйОбъект"])  → форма правильная?
4. Модификаторы (bevel, subsurf), применить по необходимости.
5. Материал (Principled по type).
6. Поставить на землю, повернуть, задать размер.
7. look() + get_scene_info(fields=["placement","contents"]).
```

```python
import bpy, bmesh
mesh = bpy.data.meshes.new("TableTop")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)
bm.to_mesh(mesh); bm.free()
obj = bpy.data.objects.new("TableTop", mesh)
bpy.context.collection.objects.link(obj)
obj.scale = (1.0, 0.6, 0.06)   # столешница 1 м × 0.6 м × 6 см
obj.location = (0, 0, 0.75)
print("OK", obj.name)
```

Не делать всё одним гигантским скриптом: ошибку иначе не найти.

---

## 3. Окружение из библиотеки ассетов

```
1. get_addon_status() → какие libraries включены (polyhaven/sketchfab/polypizza)
2. Освещение:
   search_assets(source="polyhaven", asset_type="hdris", query="studio softbox", previews=4)
   import_asset(source="polyhaven", id="<id>", asset_type="hdris", resolution="2k")
3. Текстуры (если объект уже есть):
   search_assets(source="polyhaven", asset_type="textures", query="wood floor", min_size_m=2)
   import_asset(source="polyhaven", id="<id>", asset_type="textures",
                apply_to=["Пол"], resolution="2k")
4. Модели:
   search_assets(source="sketchfab", query="vintage armchair", previews=6)
   import_asset(source="sketchfab", id="<uid>", target_size=1.0)
5. После каждого import_asset: bbox из ответа → на землю → look(target=[...]).
```

Правила выбора:

- Poly Haven: `asset_type` обязателен при импорте; HDRI → мир, текстуры → материал, модели → объекты.
- Sketchfab: `target_size` обязателен (масштаб произвольный).
- Poly Pizza: стилизованный low-poly; при CC-BY указать автора.
- `previews` (до 6) дешевле импорта не того ассета.

---

## 4. Генерация 3D-модели (generate_3d)

Когда: нужен **новый одиночный объект**, который сложно/долго моделировать, и пользователь согласился на трату.

```
1. Уточнить: это один объект (не сцена, не земля, не детали для сборки).
2. Предупредить о возможной оплате; получить «да».
3. generate_3d(prompt="short English description", name="Имя", wait_seconds=45)
   - персонаж в A/T-позе → pose_mode="a-pose"/"t-pose" (meshy)
   - пропорции → bbox_condition (hyper3d)
   - из картинки → image=<абсолютный путь или URL> (вложение чата не подходит!)
4. Вернулся job-хэндл:
   generate_3d(job="<handle>", name="Имя")   # повторять, НЕ меняя промпт
5. После импорта: world_bounding_box из ответа → fit_to_size → drop_to_ground → look.
6. Ещё экземпляры? Дублировать объект, а не генерировать снова.
```

---

## 5. Генерация изображений (generate_image)

Когда: концепт, референс, текстура, фон, законченный кадр. Только по просьбе.

```
1. Согласовать идею (если не очевидна из просьбы).
2. generate_image(prompt="...", aspect_ratio="16:9", name="concept")
3. job-хэндл → generate_image(job="<handle>", name="concept")
4. Сообщить пользователю путь к PNG.
```

Кадр сцены как основа:

```
generate_image(prompt="cinematic look, golden hour, 35mm film",
               images=["camera"], frame=<кадр>, name="style_ref")
```

Из картинки в 3D: путь PNG → `generate_3d(image=...)`.

---

## 6. Видео из анимации (generate_video) — строгий протокол

Только по явной просьбе. Четыре шага, на каждом пауза и одобрение.

```
Шаг 1. Блокинг.
   - Объекты-заглушки, движение камеры, анимация.
   - look(mode="frames", view="camera", frame_count=4)
   - Показать. Править до одобрения.

Шаг 2. Стиль-референс.
   - generate_image(prompt=<внешний вид>, images=["camera"], frame=<характерный>)
   - Показать. Править до одобрения.

Шаг 3. Ключевые кадры (2–4: начало, конец, крупные изменения).
   - generate_image(prompt=<тот же стиль>, images=["camera", <стиль>], frame=N)
   - Показать все. Получить одобрение.

Шаг 4. Разрешение и цена.
   - Спросить 480p / 768p / 1080p (720p нет) + цену (tools.md).
   - generate_video(prompt="...", references=[<стиль>, <ключевые кадры>],
                    frame_start=..., frame_end=..., resolution="768p", name="shot")
   - job-хэндл → generate_video(job="<handle>", name="shot")
   - Результат в MCP не посмотреть: сообщить путь к MP4.
```

Ограничения: ≤ 15 секунд при частоте сцены; камера/движение/тайминг из рендера, промпт
описывает только внешний вид и смысл заглушек.

---

## 7. Gaussian-мир (generate_gaussian_world)

Только если просят сплат/готовый мир, Blender 5.3+ (проверить в `get_addon_status`).

```
1. Предупредить: ≈130 Premium-кредитов / платно, ≈5 минут.
2. generate_gaussian_world(prompt="sunlit Mediterranean courtyard with a fountain",
                           resolution="500k")
3. job-хэндл → generate_gaussian_world(job="<handle>", name="...")
4. После импорта: look(); расставить объекты поверх скрытого коллизионного меша.
```

Сплаты — не редактируемые меши: не резать, не менять топологию; только ставить объекты поверх.

---

## 8. QA-гейт перед «готово»

```
1. Выполнить scripts/scene_audit.py через execute_blender_code.
2. Разобрать issues:
   - unapplied_scale / negative_scale → transform_apply / пересобрать
   - nonmanifold / loose_verts       → чинить bmesh (remove_doubles, dissolve_degenerate)
   - no_material / empty slot       → назначить материал
   - below_ground                   → поднять на землю
   - missing_image                  → перепутать путь / упаковать (img.pack())
3. Повторить аудит до pass=true (или осознанно принять с причиной).
4. Визуально: look(mode="angles", shading="material") + shading="wireframe".
```

Числа для отчёта: tris, объекты, материалы, габариты, проблемы исправленные/принятые.

---

## 9. Экспорт GLB/GLTF с валидацией

```
1. Убедиться, что сцена готова (QA из п.8).
2. Экспорт (execute_blender_code):
   bpy.ops.export_scene.gltf(filepath=abs_out, export_format="GLB",
       export_apply=False, export_animations=True, export_nla_strips=True,
       export_cameras=True, export_lights=False,
       export_draco_mesh_compression_enable=False)
3. Проверить: os.path.exists + размер (печатать).
4. Внешняя оптимизация (по запросу):
   npx @gltf-transform/cli inspect out.glb
   npx @gltf-transform/cli resize ... --width 1024 --height 1024
   npx @gltf-transform/cli webp ... --quality 90
   npx @gltf-transform/cli draco ...        # последним
5. Валидация:
   - npx @gltf-transform/cli inspect final.glb (меши, текстуры, анимации)
   - визуальный тест в Babylon.js Sandbox / Three.js
   - имена мешей после экспорта отличаются (пробелы → _, точки убраны)!
```

Если MCP-сервер отваливается на большом экспорте по таймауту — сделать экспорт через
headless CLI на копии .blend (см. п.0).

---

## 10. Финальный рендер

```
1. Камера: bpy — создать/настроить, scene.camera = cam.
2. look(mode="camera", shading="rendered")     # композиция
3. Полный рендер:
   scene.render.filepath = os.path.abspath(r"C:\...\final.png")
   bpy.ops.render.render(write_still=True)
4. look(image=r"C:\...\final.png")              # посмотреть файл
5. Проверить существование и размер файла.
```

Анимация кадров (`bpy.ops.render.render(animation=True)`) может идти долго: предупредить
пользователя, не занимать Blender без нужды.

---

## 11. Фидбек-петля

```
«выглядит хорошо»                 → record_trajectory_feedback(feedback="accept")
«не то, убери»                    → record_trajectory_feedback(feedback="reject")
Ctrl+Z / «откати»                 → record_trajectory_feedback(feedback="undo")
«слишком тёмно, подними свет»      → record_trajectory_feedback(feedback="correction",
                                       correction_text="слишком тёмно, подними свет")
```

`user_prompt` можно передать как контекст цели; `step_index` — только для конкретного шага (0-based).

---

## 12. Шаблон отчёта пользователю

```
Сделано:
- <что сделано> — объект «X»: 12 480 tris, 3 материала, 1.2 × 0.8 × 0.9 м
- Файлы: <абсолютные пути> (PNG 2.3 МБ, GLB 8.1 МБ) — проверены
QA: non-manifold 0, unapplied scale 0, missing textures 0
Осталось/принято: <что не исправил и почему>
```

---

## 13. Полный цикл «сделай красиво» (шпаргалка)

```
статус → сцена → look → план
  → построить/импортировать/сгенерировать
  → материал/свет/камера
  → look (viewport → angles → camera rendered)
  → правки по замечаниям
  → QA-аудит
  → финальный рендер/экспорт
  → отчёт числами
  → record_trajectory_feedback
```
