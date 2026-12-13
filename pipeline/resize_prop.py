"""Resize a FiveM/Sollumz prop blend WITHOUT breaking its skin or its animation.

    blender -b <source.blend> -P resize_prop.py -- --scale 0.5
    blender -b <source.blend> -P resize_prop.py -- --height 6.0
    blender -b <source.blend> -P resize_prop.py -- --scale 0.5 --out out.blend

WHY THIS SCRIPT EXISTS
----------------------
Sollumz' drawable export writes the geometry in the mesh's own units and drops
the object matrix. So an asset authored in centimetres and fixed up with a 0.01
parent empty (the usual Cinema4D / glTF-FBX import) exports 100x too big: the
boss_dragon rig measured 18.14 m in Blender and shipped as a 1814 m .ydr.
Setting the object's Scale in Blender therefore does NOTHING to the shipped size.

You also cannot just Object > Apply > Scale on the armature: that rescales the
rest pose but leaves the pose-bone LOCATION keyframes at their old size, because
a pose-bone location is expressed in armature units, not in bone lengths. The
result is a prop whose limbs fly off the body.

This script scales the three things that must move together:
    1. every mesh's vertices (and shape keys)
    2. every armature bone's REST head/tail (edit bones)
    3. every pose-bone LOCATION keyframe, in every action
Rotations are scale-invariant and are left alone. The world-space result of any
frame is unchanged apart from the uniform factor, which it verifies and prints.

Run it on the pre-build source blend (the editable one), then re-run the
fivem_prop_build tool with the same prop name.
"""
import argparse
import json
import os
import sys

import bpy
from mathutils import Vector


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="resize_prop.py")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--scale", type=float, help="uniform factor, e.g. 0.5 halves it")
    g.add_argument("--height", type=float, help="target total height (Z extent), metres")
    ap.add_argument("--out", default="", help="output .blend (default <name>_resized.blend)")
    ap.add_argument("--overwrite", action="store_true")
    return ap.parse_args(argv)


def action_fcurves(action):
    """Blender 4.4+ keeps channels in layers/strips/channelbags; 3.x used .fcurves."""
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for cb in strip.channelbags:
                for fc in cb.fcurves:
                    yield fc
    for fc in getattr(action, "fcurves", []):
        yield fc


def world_size(meshes):
    lo = [1e18] * 3
    hi = [-1e18] * 3
    for ob in meshes:
        mw = ob.matrix_world
        for v in ob.data.vertices:
            p = mw @ v.co
            for i in range(3):
                lo[i] = min(lo[i], p[i])
                hi[i] = max(hi[i], p[i])
    return [hi[i] - lo[i] for i in range(3)]


def main():
    args = parse_args()
    bpy.context.view_layer.update()

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.data.vertices]
    if len(arms) != 1:
        raise SystemExit("resize_prop: expected exactly 1 armature, found %d" % len(arms))
    if not meshes:
        raise SystemExit("resize_prop: no mesh objects in this blend")
    arm = arms[0]

    before = world_size(meshes)
    if args.scale is not None:
        factor = args.scale
    else:
        if before[2] <= 1e-9:
            raise SystemExit("resize_prop: model has no height to scale against")
        factor = args.height / before[2]
    if not (factor > 1e-6):
        raise SystemExit("resize_prop: factor must be positive")

    strides = {ob.name: [round(v, 4) for v in ob.matrix_world.to_scale()] for ob in [arm] + meshes}

    # 1. vertices (and shape keys, which are vertex offsets in the same space)
    verts = 0
    for ob in meshes:
        me = ob.data
        for v in me.vertices:
            v.co = v.co * factor
            verts += 1
        if me.shape_keys:
            for kb in me.shape_keys.key_blocks:
                for p in kb.data:
                    p.co = p.co * factor

    # 2. rest pose: bone heads/tails. Both ends move together, so use_connect
    #    chains stay connected.
    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for b in arm.data.edit_bones:
        b.head = b.head * factor
        b.tail = b.tail * factor
        b.head_radius *= factor
        b.tail_radius *= factor
        b.envelope_distance *= factor
    bpy.ops.object.mode_set(mode="OBJECT")

    # 3. pose-bone location keys, in every action that could drive this rig
    curves = keys = 0
    for action in bpy.data.actions:
        for fc in action_fcurves(action):
            if not fc.data_path.endswith(".location"):
                continue
            for kp in fc.keyframe_points:
                kp.co[1] *= factor
                kp.handle_left[1] *= factor
                kp.handle_right[1] *= factor
            fc.update()
            curves += 1
            keys += len(fc.keyframe_points)

    bpy.context.view_layer.update()
    after = world_size(meshes)
    ratio = [round(after[i] / before[i], 6) for i in range(3) if before[i] > 1e-9]

    rep = {"blend": bpy.data.filepath, "armature": arm.name,
           "bones": len(arm.data.bones), "meshes": len(meshes), "vertices": verts,
           "factor": round(factor, 6), "object_scales": strides,
           "size_before_m": [round(v, 4) for v in before],
           "size_after_m": [round(v, 4) for v in after],
           "achieved_ratio": ratio, "loc_curves_scaled": curves, "loc_keys_scaled": keys}
    print(json.dumps(rep, indent=1))

    if max(abs(r - factor) for r in ratio) > 1e-4:
        raise SystemExit("resize_prop: geometry did not scale as asked: %s" % ratio)

    out = args.out
    if not out:
        base = bpy.data.filepath
        out = base[:-6] + "_resized.blend" if base.lower().endswith(".blend") else base + "_resized.blend"
    if os.path.exists(out) and not args.overwrite:
        raise SystemExit("resize_prop: %s exists - pass --overwrite or choose another --out" % out)
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("saved:", out)
    print("now rebuild:  fivem_prop_build(blend_path=%r, prop=<prop>)" % out)


main()
