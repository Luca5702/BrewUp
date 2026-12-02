#!/usr/bin/env python3
"""BrewUp 3D Mesh Normalizer & Sample Generator (`tools/mesh_pipe.py`).

Can be run directly with `python3 tools/mesh_pipe.py ...` — automatically delegates
mesh operations to headless Blender (`blender --background --factory-startup --python`).

Features:
  1. `normalize`: Imports raw AI-generated (TRELLIS.2) or downloaded (.glb/.fbx/.obj) meshes,
     cleans loose vertices, decimates to triangle budget, aligns pivot to exact bottom-center
     `(0, 0, 0)` so `R` rotation in BrewUp's 1m x 1m grid never drifts, scales uniformly to
     target tile footprint, exports clean `.glb`, and updates `assets_manifest.json`.
  2. `make-samples`: Procedurally constructs stylized Low-Poly alchemy test meshes
     (`cauldron_raw.glb` intentionally oversized/off-center/high-poly, and
     `health_potion_3d_raw.glb`) to verify the mesh & Godot icon-baking pipeline end-to-end.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

IN_BLENDER = "bpy" in sys.modules
if not IN_BLENDER:
    try:
        import bpy  # type: ignore  # noqa: F401
        IN_BLENDER = True
    except ImportError:
        IN_BLENDER = False


def relaunch_in_blender() -> int:
    blender_bin = os.environ.get("BLENDER_BIN") or shutil.which("blender")
    if not blender_bin:
        sys.stderr.write("Error: 'blender' binary not found on PATH.\n")
        return 1
    cmd = [
        blender_bin,
        "--background",
        "--factory-startup",
        "--python",
        str(Path(__file__).resolve()),
        "--",
        *sys.argv[1:],
    ]
    env = os.environ.copy()
    for k in ("PYTHONHOME", "PYTHONPATH", "__PYVENV_LAUNCHER__"):
        env.pop(k, None)
    env["PATH"] = ":".join(
        p for p in env.get("PATH", "").split(":") if "pyenv" not in p
    )
    res = subprocess.run(cmd, env=env)
    return res.returncode


def run_blender_main(argv: list[str]) -> None:
    if os.path.isdir("/usr/lib/python3/dist-packages") and "/usr/lib/python3/dist-packages" not in sys.path:
        sys.path.append("/usr/lib/python3/dist-packages")
    import bpy  # type: ignore
    import bmesh  # type: ignore
    from mathutils import Vector  # type: ignore

    tools_dir = str(Path(__file__).resolve().parent)
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from manifest import record_asset

    def clear_scene() -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def import_any_mesh(path: Path) -> None:
        ext = path.suffix.lower()
        if ext in {".glb", ".gltf"}:
            bpy.ops.import_scene.gltf(filepath=str(path))
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(path))
        elif ext == ".obj":
            if hasattr(bpy.ops.wm, "obj_import"):
                bpy.ops.wm.obj_import(filepath=str(path))
            else:
                bpy.ops.import_scene.obj(filepath=str(path))
        else:
            raise ValueError(f"Unsupported 3D mesh extension: {ext}")

    def count_triangles(mesh_objs: list) -> int:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        total = 0
        for obj in mesh_objs:
            eval_obj = obj.evaluated_get(depsgraph)
            mesh = eval_obj.to_mesh()
            mesh.calc_loop_triangles()
            total += len(mesh.loop_triangles)
            eval_obj.to_mesh_clear()
        return total

    def make_material(
        name: str,
        base_rgba: tuple[float, float, float, float],
        roughness: float = 0.55,
        metallic: float = 0.0,
        emission_rgb: tuple[float, float, float] | None = None,
        emission_strength: float = 0.0,
        alpha: float = 1.0,
    ):
        mat = bpy.data.materials.new(name=name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = base_rgba
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Metallic"].default_value = metallic
        if alpha < 1.0:
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = alpha
            mat.blend_method = "BLEND"
        if emission_rgb is not None:
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = (*emission_rgb, 1.0)
                bsdf.inputs["Emission Strength"].default_value = emission_strength
            elif "Emission" in bsdf.inputs:
                bsdf.inputs["Emission"].default_value = (*emission_rgb, 1.0)
        return mat

    def cmd_normalize(args: argparse.Namespace) -> None:
        in_path = Path(args.input).resolve()
        out_path = Path(args.output).resolve()
        clear_scene()
        import_any_mesh(in_path)

        mesh_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        if not mesh_objs:
            raise SystemExit(f"No mesh objects found in {in_path}")

        # Remove non-mesh helper empties/cameras/lights if not rigged
        armatures = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
        if not armatures:
            for o in list(bpy.context.scene.objects):
                if o.type not in {"MESH"}:
                    bpy.data.objects.remove(o, do_unlink=True)

        bpy.ops.object.select_all(action="DESELECT")
        for o in mesh_objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = mesh_objs[0]
        if not armatures:
            bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

        tris_before = count_triangles(mesh_objs)

        # Clean loose vertices
        for o in mesh_objs:
            bm = bmesh.new()
            bm.from_mesh(o.data)
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
            bm.to_mesh(o.data)
            bm.free()
            o.data.update()

        # Decimate proportionally if over triangle budget
        if args.max_tris > 0 and tris_before > args.max_tris and not armatures:
            ratio = max(0.05, min(1.0, args.max_tris / float(tris_before)))
            for o in mesh_objs:
                mod = o.modifiers.new(name="BrewUpDecimate", type="DECIMATE")
                mod.ratio = ratio
                bpy.context.view_layer.objects.active = o
                bpy.ops.object.modifier_apply(modifier=mod.name)

        tris_after = count_triangles(mesh_objs)

        # Compute world-space AABB across all meshes (Blender: X, Y horizontal, Z vertical)
        mins = Vector((1e9, 1e9, 1e9))
        maxs = Vector((-1e9, -1e9, -1e9))
        for o in mesh_objs:
            for v in o.data.vertices:
                wv = o.matrix_world @ v.co
                mins.x = min(mins.x, wv.x)
                mins.y = min(mins.y, wv.y)
                mins.z = min(mins.z, wv.z)
                maxs.x = max(maxs.x, wv.x)
                maxs.y = max(maxs.y, wv.y)
                maxs.z = max(maxs.z, wv.z)

        size = maxs - mins
        center_xy_bottom_z = Vector(((mins.x + maxs.x) * 0.5, (mins.y + maxs.y) * 0.5, mins.z))

        horiz_span = max(size.x, size.y, 1e-5)
        scale_xy = args.footprint / horiz_span
        scale_z = (args.max_height / max(size.z, 1e-5)) if args.max_height > 0 else scale_xy
        uniform_scale = min(scale_xy, scale_z)

        for o in mesh_objs:
            for v in o.data.vertices:
                wv = o.matrix_world @ v.co
                nv = (wv - center_xy_bottom_z) * uniform_scale
                v.co = o.matrix_world.inverted() @ nv
            o.data.update()

        final_size = size * uniform_scale
        out_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.export_scene.gltf(
            filepath=str(out_path),
            export_format="GLB",
            export_apply=True,
            export_yup=True,
        )

        # glTF Y-up dimensions in Godot: X = final_size.x, Y = final_size.z, Z = final_size.y
        godot_dims = [round(final_size.x, 3), round(final_size.z, 3), round(final_size.y, 3)]
        record_asset(
            out_path,
            category="3d_model_glb",
            tool="tools/mesh_pipe.py:normalize",
            source=in_path.name,
            license_id=args.license,
            ai_generated=args.ai_generated,
            params={
                "tris_before": tris_before,
                "tris_after": tris_after,
                "footprint_limit_m": args.footprint,
                "godot_aabb_m": godot_dims,
                "pivot": "bottom_center_0_0_0",
            },
        )
        print(
            json.dumps(
                {
                    "output": str(out_path),
                    "tris_before": tris_before,
                    "tris_after": tris_after,
                    "godot_aabb_m": godot_dims,
                }
            )
        )

    def cmd_make_samples(args: argparse.Namespace) -> None:
        out_dir = Path(args.output_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        # Sample 1: Intentionally unnormalized, high-poly, off-center Alchemy Cauldron
        clear_scene()
        iron_mat = make_material("CauldronIron", (0.16, 0.15, 0.19, 1.0), roughness=0.45, metallic=0.65)
        brew_mat = make_material(
            "HealingBrew",
            (0.82, 0.06, 0.12, 1.0),
            roughness=0.22,
            emission_rgb=(0.45, 0.03, 0.06),
            emission_strength=0.35,
        )
        wood_mat = make_material("Firewood", (0.36, 0.20, 0.09, 1.0), roughness=0.85)

        bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=48, radius=1.55, location=(2.4, -1.5, 1.65))
        pot = bpy.context.active_object
        pot.scale = (1.0, 1.0, 0.72)
        pot.data.materials.append(iron_mat)

        bpy.ops.mesh.primitive_torus_add(
            major_radius=1.28, minor_radius=0.18, major_segments=64, minor_segments=24, location=(2.4, -1.5, 2.72)
        )
        rim = bpy.context.active_object
        rim.data.materials.append(iron_mat)

        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=1.18, depth=0.18, location=(2.4, -1.5, 2.74))
        liquid = bpy.context.active_object
        liquid.data.materials.append(brew_mat)

        for angle_i in range(3):
            import math
            ang = angle_i * (2.0 * math.pi / 3.0)
            bpy.ops.mesh.primitive_cylinder_add(
                vertices=16,
                radius=0.18,
                depth=0.9,
                location=(2.4 + math.cos(ang) * 0.95, -1.5 + math.sin(ang) * 0.95, 0.65),
            )
            leg = bpy.context.active_object
            leg.data.materials.append(wood_mat)

        cauldron_raw = out_dir / "cauldron_raw.glb"
        bpy.ops.export_scene.gltf(filepath=str(cauldron_raw), export_format="GLB", export_yup=True)

        # Sample 2: Stylized Low-Poly Health Potion Flask (for 3D->2D Icon Baker test!)
        clear_scene()
        glass_mat = make_material("PotionGlass", (0.72, 0.84, 0.92, 1.0), roughness=0.18, metallic=0.05)
        ruby_mat = make_material(
            "RubyPotion",
            (0.80, 0.05, 0.12, 1.0),
            roughness=0.22,
            emission_rgb=(0.40, 0.02, 0.05),
            emission_strength=0.30,
        )
        cork_mat = make_material("CorkWood", (0.45, 0.26, 0.12, 1.0), roughness=0.82)
        gold_mat = make_material("GoldRim", (0.88, 0.66, 0.18, 1.0), roughness=0.32, metallic=0.75)

        # Faceted low-poly ruby core + outer rim/neck/cork
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=0.34, location=(0.0, 0.0, 0.36))
        body = bpy.context.active_object
        body.data.materials.append(ruby_mat)

        bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=0.14, depth=0.22, location=(0.0, 0.0, 0.72))
        neck = bpy.context.active_object
        neck.data.materials.append(glass_mat)

        bpy.ops.mesh.primitive_torus_add(
            major_radius=0.16, minor_radius=0.035, major_segments=12, minor_segments=8, location=(0.0, 0.0, 0.81)
        )
        lip = bpy.context.active_object
        lip.data.materials.append(gold_mat)

        bpy.ops.mesh.primitive_cone_add(
            vertices=10, radius1=0.11, radius2=0.14, depth=0.16, location=(0.0, 0.0, 0.90)
        )
        cork = bpy.context.active_object
        cork.data.materials.append(cork_mat)

        potion_raw = out_dir / "health_potion_raw.glb"
        bpy.ops.export_scene.gltf(filepath=str(potion_raw), export_format="GLB", export_yup=True)
        print(f"[mesh_pipe] Generated raw samples -> {cauldron_raw}, {potion_raw}")

    p = argparse.ArgumentParser(prog="mesh_pipe.py")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_norm = sub.add_parser("normalize")
    p_norm.add_argument("input")
    p_norm.add_argument("output")
    p_norm.add_argument("--footprint", type=float, default=0.85, help="Max X/Z tile span in meters")
    p_norm.add_argument("--max-height", type=float, default=1.25, help="Max Y height in meters")
    p_norm.add_argument("--max-tris", type=int, default=1800, help="Target triangle cap (0 = skip)")
    p_norm.add_argument("--license", default="CC0-or-MIT")
    p_norm.add_argument("--ai-generated", action="store_true")
    p_norm.set_defaults(func=cmd_normalize)

    p_samp = sub.add_parser("make-samples")
    p_samp.add_argument("output_dir")
    p_samp.set_defaults(func=cmd_make_samples)

    ns = p.parse_args(argv)
    ns.func(ns)


if __name__ == "__main__":
    if not IN_BLENDER:
        sys.exit(relaunch_in_blender())
    else:
        argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
        run_blender_main(argv)
