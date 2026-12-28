"""scene_audit - read-only audit of the open Blender scene.

Use: send this file's contents to the Blender MCP `execute_blender_code` tool
(or run `blender --background file.blend --python scene_audit.py`).
It changes nothing and prints one compact JSON object prefixed with AUDIT_JSON.

Checks: version/file/units/engine/camera, object counts, tris, non-manifold and
boundary edges, loose verts, n-gons, unapplied/negative scale, missing or empty
material slots, objects below ground, missing texture files, orphan data.
"""

import bpy
import json
import os

MAX_FACES = 500_000      # topology check is skipped above this
MAX_OBJECT_LINES = 300   # object list is truncated above this


def rounded(vec, n=3):
    return [round(float(v), n) for v in vec]


def mesh_stats(obj):
    me = obj.data
    st = {"verts": len(me.vertices), "faces": len(me.polygons)}
    if len(me.polygons) > MAX_FACES:
        st["topology_skipped_big"] = len(me.polygons)
        return st
    st["tris"] = sum(len(p.vertices) - 2 for p in me.polygons)
    st["ngons"] = sum(1 for p in me.polygons if len(p.vertices) > 4)
    try:
        import bmesh
        bm = bmesh.new()
        bm.from_mesh(me)
        try:
            # boundary edges (open surfaces) are reported separately:
            # they are often intentional (planes, open shades), unlike true non-manifold
            st["nonmanifold_edges"] = sum(
                1 for e in bm.edges if not e.is_manifold and not e.is_boundary
            )
            st["boundary_edges"] = sum(1 for e in bm.edges if e.is_boundary)
            st["loose_verts"] = sum(1 for v in bm.verts if not v.link_edges)
        finally:
            bm.free()
    except Exception as exc:  # noqa: BLE001 - audit must never fail the session
        st["bmesh_error"] = str(exc)
    return st


def main():
    scene = bpy.context.scene
    out = {
        "blender": bpy.app.version_string,
        "file": bpy.data.filepath,
        "dirty": bool(bpy.data.is_dirty),
        "units": [scene.unit_settings.system, round(scene.unit_settings.scale_length, 6)],
        "engine": scene.render.engine,
        "frames": [scene.frame_start, scene.frame_end, scene.render.fps],
        "resolution": [
            scene.render.resolution_x,
            scene.render.resolution_y,
            scene.render.resolution_percentage,
        ],
        "camera": scene.camera.name if scene.camera else None,
        "world": scene.world.name if scene.world else None,
        "mode": bpy.context.mode,
        "active": (
            bpy.context.view_layer.objects.active.name
            if bpy.context.view_layer.objects.active
            else None
        ),
        "counts": {},
        "totals": {
            "tris": 0,
            "materials": len(bpy.data.materials),
            "images": len(bpy.data.images),
            "linked_libraries": [lib.filepath for lib in bpy.data.libraries],
        },
        "orphans": {
            "meshes": sum(1 for d in bpy.data.meshes if d.users == 0),
            "materials": sum(1 for d in bpy.data.materials if d.users == 0),
            "images": sum(1 for d in bpy.data.images if d.users == 0),
        },
        "objects": [],
        "issues": [],
    }

    for obj in scene.objects:
        out["counts"][obj.type] = out["counts"].get(obj.type, 0) + 1

    listed = 0
    for obj in scene.objects:
        row = {"name": obj.name, "type": obj.type}
        if obj.hide_get():
            row["hidden"] = True
        if obj.parent:
            row["parent"] = obj.parent.name
        row["loc"] = rounded(obj.location)
        row["dim"] = rounded(obj.dimensions)
        row["scale"] = rounded(obj.scale)

        if any(abs(s - 1.0) > 1e-4 for s in obj.scale):
            out["issues"].append(f"unapplied_scale: {obj.name} {rounded(obj.scale)}")
        if obj.scale.x * obj.scale.y * obj.scale.z < 0:
            out["issues"].append(f"negative_scale: {obj.name}")

        if obj.type == "MESH":
            stats = mesh_stats(obj)
            row["mesh"] = stats
            out["totals"]["tris"] += stats.get("tris") or 0
            if stats.get("nonmanifold_edges"):
                out["issues"].append(f"nonmanifold: {obj.name} edges={stats['nonmanifold_edges']}")
            if stats.get("loose_verts"):
                out["issues"].append(f"loose_verts: {obj.name} count={stats['loose_verts']}")

            mats = [slot.material.name if slot.material else None for slot in obj.material_slots]
            row["materials"] = mats
            if not mats:
                out["issues"].append(f"no_material: {obj.name}")
            elif any(m is None for m in mats):
                out["issues"].append(f"empty_material_slot: {obj.name}")

            mods = [m.type for m in obj.modifiers]
            if mods:
                row["modifiers"] = mods

            if len(obj.data.vertices):
                from mathutils import Vector

                corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
                min_z = min(c.z for c in corners)
                if min_z < -0.01:
                    out["issues"].append(f"below_ground: {obj.name} min_z={round(min_z, 3)}")

        if listed < MAX_OBJECT_LINES:
            out["objects"].append(row)
            listed += 1

    if len(scene.objects) > MAX_OBJECT_LINES:
        out["objects_truncated"] = len(scene.objects) - MAX_OBJECT_LINES

    for img in bpy.data.images:
        if img.source == "FILE" and not img.packed_file:
            path = bpy.path.abspath(img.filepath)
            if not os.path.exists(path):
                out["issues"].append(f"missing_image: {img.name} -> {path}")

    out["pass"] = not out["issues"]
    print(
        "AUDIT_JSON "
        + json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=str)
    )


try:
    main()
except Exception:  # noqa: BLE001
    import traceback

    traceback.print_exc()
