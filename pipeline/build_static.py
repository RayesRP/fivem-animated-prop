"""Static FiveM / GTA V prop: drawable (YDR) + archetype (YTYP) + embedded DDS.

Companion to `build_prop.py` for props that do NOT animate: no rig, no clip
dictionary, archetype flags 0. Runs INSIDE Blender headless, driven by
`scripts/fivem_prop_driver.py` (op: build_static).

Config comes from `FIVEM_PROP_JSON`, the same `_build.json` contract:

    { "prop": "rys_sword", "blend": "C:/.../sword.blend",
      "out": "export", "tex_dir": "textures",
      "shader": "emissive.sps", "col_dds": "sword_col.dds", ... }

Drawable container rule:
- 0 armatures -> a fresh empty named `<prop>` becomes the DRAWABLE
- 1 armature  -> the armature is the DRAWABLE (rigged static prop, e.g. an
  imported weapon with an idle pose); its skeleton is exported, no animation
"""
import os
import shutil
import sys

import bpy

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import prop_env
import collision_auto
from bl_ext.user_default.sollumz.sollumz_properties import SollumType
from bl_ext.user_default.sollumz.tools.drawablehelper import convert_obj_to_model

# Reuse build_prop's steps by exec'ing its source WITHOUT the trailing main()
# call (bare `main()` at the end of that file would run the animated pipeline).
_bp_src = open(os.path.join(_HERE, "build_prop.py"), encoding="utf-8").read().rstrip()
_TAIL = "main()"
assert _bp_src.endswith(_TAIL), "build_prop.py tail changed; update build_static.py"
_bp = {}
exec(_bp_src[: -len(_TAIL)], _bp)


def _white_color_attribute(mesh):
    """Standing requirement: white Color 1 (BYTE_COLOR, CORNER) on every vertex."""
    ca = next((c for c in mesh.data.color_attributes
               if c.name == "Color 1" and c.domain == "CORNER"
               and c.data_type == "BYTE_COLOR"), None)
    if ca is None or any(tuple(d.color) != (1.0, 1.0, 1.0, 1.0) for d in ca.data):
        for existing in list(mesh.data.color_attributes):
            mesh.data.color_attributes.remove(existing)
        ca = mesh.data.color_attributes.new(name="Color 1", type="BYTE_COLOR",
                                            domain="CORNER")
        for i in range(len(ca.data)):
            ca.data[i].color = (1.0, 1.0, 1.0, 1.0)


def _make_ytyp_static(cfg, drawable, has_collision=False):
    """One CBaseArchetypeDef, flags 0, no clip dictionary."""
    sc = bpy.context.scene
    sc.ytyps.clear()
    if sc.ytyp_index >= len(sc.ytyps):
        sc.ytyp_index = 0
    ytyp = sc.ytyps.add()
    ytyp.name = cfg["prop"]
    with bpy.context.temp_override(**prop_env.override()):
        _bp["_select"]([drawable], drawable)
        bpy.ops.sollumz.createarchetypefromselected()
    arch = ytyp.archetypes[-1]
    prop = cfg["prop"]
    arch.name = prop
    arch.texture_dictionary = prop
    arch.clip_dictionary = ""
    if has_collision:
        # embedded bound -> physics dictionary = drawable name
        arch.physics_dictionary = prop
    arch.lod_dist = 200
    arch.flags.flag10 = False      # Has Anim - off for static
    arch.flags.flag20 = False      # Auto Start Anim - off
    arch.flags.flag18 = False      # Dynamic - never
    total = int(arch.flags.total)  # Sollumz exposes flags.total as a string
    if total != 0:
        raise RuntimeError(f"{prop}: unexpected static flags {total}, expected 0")
    print(f"[7] archetype {prop}: flags {total} (static, no clip)")
    if len(ytyp.archetypes) != 1:
        raise RuntimeError(f"{len(ytyp.archetypes)} archetypes for one drawable")
    return ytyp


def _export_static(cfg, drawable):
    """Binary YDR (via export_assets) + YTYP (via export_ytyp_io). No YCD."""
    out_dir, prop = cfg["out"], cfg["prop"]
    os.makedirs(out_dir, exist_ok=True)
    for name in os.listdir(out_dir):
        path = os.path.join(out_dir, name)
        if os.path.isfile(path) and name.split(".")[-1] in ("ydr", "ytyp", "xml"):
            os.remove(path)
    with bpy.context.temp_override(**prop_env.override()):
        _bp["_select"]([drawable], drawable)
        bpy.ops.sollumz.export_assets(
            directory=out_dir, direct_export=True, use_custom_settings=True,
            target_formats={"NATIVE"}, target_versions={"GEN8"},
            limit_to_selected=True, exclude_skeleton=False, apply_transforms=False)
    bpy.ops.sollumz.export_ytyp_io(directory=out_dir, use_custom_settings=True,
                                   target_formats={"NATIVE"}, target_versions={"GEN8"})
    nested = os.path.join(out_dir, "native")
    if os.path.isdir(nested):
        for name in os.listdir(nested):
            shutil.move(os.path.join(nested, name), os.path.join(out_dir, name))
        shutil.rmtree(nested)
    print("[8] exported to", out_dir)
    for name in sorted(os.listdir(out_dir)):
        path = os.path.join(out_dir, name)
        if os.path.isfile(path):
            with open(path, "rb") as fh:
                magic = fh.read(4)
            print(f"    {name:34} {os.path.getsize(path):>9}  {magic}")
    return out_dir


def main():
    prop_env.ensure_sollumz()
    cfg = _bp["_load_config"]()
    print("=== build static prop:", cfg["prop"], "===")
    _bp["step_open"](cfg)

    for name in cfg.get("strays", []):
        obj = bpy.data.objects.get(name)
        if obj:
            bpy.data.objects.remove(obj, do_unlink=True)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if len(arms) > 1:
        raise RuntimeError(f"expected 0 or 1 armature, found {len(arms)}")
    # Sollumz lights ride inside the YDR (drawable.lights), so a light whose
    # data.sollum_type is set has to survive this cleanup and be re-parented.
    def _is_sz_light(obj):
        if obj.type != "LIGHT":
            return False
        value = getattr(obj.data, "sollum_type", None)
        return bool(value) and str(value) != "sollumz_light_none"

    for obj in [o for o in bpy.data.objects
                if o.type in ("EMPTY", "CAMERA")
                or (o.type == "LIGHT" and not _is_sz_light(o))]:
        bpy.data.objects.remove(obj, do_unlink=True)
    lights = [o for o in bpy.data.objects if _is_sz_light(o)]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("no mesh objects to build into a drawable")

    if arms:
        drawable = arms[0]
        world = drawable.matrix_world.copy()
        drawable.parent = None
        drawable.matrix_world = world
    else:
        drawable = bpy.data.objects.new(cfg["prop"], None)
        bpy.context.scene.collection.objects.link(drawable)
    drawable.name = cfg["prop"]
    drawable.sollum_type = SollumType.DRAWABLE
    print(f"[2] drawable: {drawable.name} ({drawable.type}) | {len(meshes)} mesh(es)")

    mesh_map = cfg.get("mesh_map", {})
    for mesh in meshes:
        world = mesh.matrix_world.copy()
        mesh.parent = None
        mesh.matrix_world = world
        if mesh.sollum_type == SollumType.DRAWABLE_MODEL and mesh.name.endswith(".model"):
            base = mesh.name[: -len(".model")]
        else:
            base = mesh_map.get(mesh.name) or f"{cfg['prop']}_{mesh.name.lstrip('_')[:24]}"
        mesh.name = base
        convert_obj_to_model(mesh)
        mesh.name = f"{base}.model"
        mesh.parent = drawable
        for mod in mesh.modifiers:
            if mod.type == "ARMATURE":
                mod.object = drawable if drawable.type == "ARMATURE" else None
        uv = mesh.data.uv_layers
        if uv and uv[0].name != "UVMap 0":
            uv[0].name = "UVMap 0"
        _white_color_attribute(mesh)
        print("    mesh:", mesh.name,
              "| uv:", [l.name for l in uv],
              "| colours:", [c.name for c in mesh.data.color_attributes],
              "| mats:", [m.name for m in mesh.data.materials])

    _bp["step_materials"](cfg, meshes)
    for light in lights:
        world = light.matrix_world.copy()
        light.parent = drawable
        light.matrix_world = world
        print("    light:", light.name, "| type:", light.data.sollum_type,
              "| flashiness:", light.data.light_properties.flashiness,
              "| local pos:", tuple(round(v, 4) for v in light.location))
    collision_cfg = cfg.get("collision")
    coll_result = None
    if collision_cfg:
        coll_result = collision_auto.build_collision(drawable, meshes, collision_cfg,
                                                     static=True)
        print("[6] collision: %d box + %d cylinder, %d primitive(s)"
              % (coll_result["counts"]["boxes"], coll_result["counts"]["cylinders"],
                 len(coll_result["primitives"])))
    _make_ytyp_static(cfg, drawable, has_collision=coll_result is not None)
    blend_out = os.path.join(os.path.dirname(cfg["blend"]),
                             f"{cfg['prop']}_sollumz.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_out)
    out_dir = _export_static(cfg, drawable)
    print("\nDONE")
    return out_dir


main()