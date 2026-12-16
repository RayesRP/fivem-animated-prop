"""Add or replace the embedded collision bound of an already-built prop blend
and re-export YDR + YTYP without re-running the whole build.

Runs INSIDE Blender headless via driver op `collision`. Config comes from
FIVEM_PROP_JSON (same _build.json contract), with a truthy `collision` key:

    { "prop": "lvndr_giftbox", "blend": "C:/.../lvndr_giftbox_sollumz.blend",
      "out": "export",
      "collision": { "mode": "auto", "obb": true, ... } }

Steps: open blend -> locate drawable -> build AutoCol boxes -> parent under
drawable as composite/BVH/poly primitives -> set ytyp physics_dictionary ->
save blend -> export YDR + YTYP (and YCD untouched if present).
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


def _load_cfg():
    import json
    raw = os.environ.get("FIVEM_PROP_JSON")
    if not raw or not os.path.isfile(raw):
        raise RuntimeError("collision: no config (driver must pass configJson)")
    with open(raw, encoding="utf-8") as fh:
        cfg = json.load(fh)
    blend = cfg.get("blend") or bpy.data.filepath
    if not blend:
        raise RuntimeError("collision: config needs 'blend'")
    cfg["blend"] = os.path.abspath(blend)
    base = os.path.dirname(cfg["blend"])
    for key in ("out", "tex_dir"):
        if cfg.get(key):
            cfg[key] = os.path.join(base, cfg[key])
    if not cfg.get("prop"):
        raise RuntimeError("collision: config needs 'prop'")
    if not cfg.get("collision"):
        raise RuntimeError("collision: config needs a truthy 'collision' key")
    return cfg


def _select(objs, active=None):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = active or objs[0]


def _find_drawable(prop):
    obj = bpy.data.objects.get(prop)
    if obj is not None and getattr(obj, "sollum_type", None) == SollumType.DRAWABLE:
        return obj
    # fall back: whichever object is a Sollumz drawable
    for o in bpy.data.objects:
        if getattr(o, "sollum_type", None) == SollumType.DRAWABLE:
            return o
    raise RuntimeError(f"collision: no Sollumz DRAWABLE object named {prop!r} or otherwise in the blend")


def _ensure_ytyp(drawable, prop):
    sc = bpy.context.scene
    ytyp = None
    for y in sc.ytyps:
        for a in y.archetypes:
            if a.name.lower() == prop.lower():
                ytyp = y
                arch = a
                break
    if ytyp is None:
        if len(sc.ytyps) == 0:
            sc.ytyps.add()
        ytyp = sc.ytyps[0]
        with bpy.context.temp_override(**prop_env.override()):
            _select([drawable], drawable)
            bpy.ops.sollumz.createarchetypefromselected()
        arch = ytyp.archetypes[-1]
    arch.name = prop
    arch.physics_dictionary = prop
    arch.texture_dictionary = arch.texture_dictionary or prop
    return arch


def _export(cfg, drawable):
    out_dir, prop = cfg["out"], cfg["prop"]
    os.makedirs(out_dir, exist_ok=True)
    keep = ("ycd",)
    for name in os.listdir(out_dir):
        path = os.path.join(out_dir, name)
        ext = name.split(".")[-1].lower()
        if os.path.isfile(path) and ext in ("ydr", "ytyp", "xml"):
            os.remove(path)
    with bpy.context.temp_override(**prop_env.override()):
        _select([drawable], drawable)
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
    print("[collision] exported to", out_dir)
    for name in sorted(os.listdir(out_dir)):
        path = os.path.join(out_dir, name)
        if os.path.isfile(path):
            with open(path, "rb") as fh:
                magic = fh.read(4)
            print(f"    {name:34} {os.path.getsize(path):>9}  {magic}")
    return out_dir


def main():
    prop_env.ensure_sollumz()
    cfg = _load_cfg()
    print("=== add collision:", cfg["prop"], "===")
    blend = cfg["blend"]
    if os.path.abspath(bpy.data.filepath or "") != blend:
        bpy.ops.wm.open_mainfile(filepath=blend)
    prop = cfg["prop"]
    drawable = _find_drawable(prop)
    drawable.name = prop
    meshes = [o for o in drawable.children
              if o.type == "MESH" and getattr(o, "sollum_type", None) in
              (SollumType.DRAWABLE_MODEL, SollumType.DRAWABLE_GEOMETRY)]
    if not meshes:
        meshes = [o for o in bpy.data.objects
                  if o.type == "MESH" and getattr(o, "sollum_type", None) == SollumType.DRAWABLE_MODEL]
    if not meshes:
        raise RuntimeError("collision: no drawable model mesh under the drawable")

    res = collision_auto.build_collision(drawable, meshes, cfg["collision"], static=False)
    arch = _ensure_ytyp(drawable, prop)
    print("[collision] archetype", prop, "| physics_dictionary:", repr(arch.physics_dictionary),
          "| flags:", int(arch.flags.total), "| clip:", repr(arch.clip_dictionary))

    save_path = os.environ.get("FIVEM_PROP_SAVE_BLEND") or cfg["blend"]
    bpy.ops.wm.save_as_mainfile(filepath=save_path)
    out_dir = _export(cfg, drawable)
    print("DONE", out_dir)
    return out_dir


main()
