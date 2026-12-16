"""Build an animated FiveM prop inside Blender. One script for every prop.

Run this INSIDE Blender via BlenderMCP (execute_blender_code):

    exec(open(r"<skill>\\build_prop.py").read())

Config comes from a JSON file, so nothing in this script needs editing:

    _build.json in the blend's folder, or $FIVEM_PROP_JSON

    {
      "prop":  "rys_ikanpokemon",          // drawable / archetype / clip name
      "blend": "C:/.../source.blend",      // optional, defaults to the open file
      "out":   "export",                   // optional, relative to the blend folder
      "tex_dir": "textures",               // optional, relative to the blend folder
      "frame_end": 159,                    // optional, defaults to the action length
      "fps": 30,
      "shader": "emissive.sps",
      "col_dds": "...", "nor_dds": "...", "spec_dds": "...",   // optional overrides
      "strays": ["FB_Jaw_000"],            // optional objects to delete
      "mesh_map": {"_gltfNode_0": "body"}  // optional mesh renames
    }

Everything binary: .ydr and .ytyp are written by Sollumz directly, .ycd comes out
as XML and is converted by ycd_to_binary.py.
"""
import bpy
import importlib
import json
import math
import os
import shutil
import sys
from collections import Counter

# this file is exec'd, not imported, so its own folder is not on the path -
# rig_static sits beside it. exec() defines no __file__, so fall back to the
# plugin runner's env var, then the skill's own install location.
# [headless] fivem-animated-prop plugin: FIVEM_PROP_PIPELINE_DIR is set by
# scripts/fivem_prop_driver.py so the vendored copy resolves its siblings.
try:
    _HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    _HERE = os.environ.get("FIVEM_PROP_PIPELINE_DIR") or os.path.expanduser(
        "~/.claude/skills/fivem-animated-prop")
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# [headless] context override lives in prop_env (no window / VIEW_3D in --background)
import prop_env  # noqa: E402  (sys.path above must run first)
_override = prop_env.override

from bl_ext.user_default.sollumz.sollumz_properties import SollumType
from bl_ext.user_default.sollumz.tools.drawablehelper import convert_obj_to_model
from bl_ext.user_default.sollumz.ycd.ycdimport import create_anim_obj

DEFAULTS = {
    "fps": 30,
    "shader": "emissive.sps",
    "out": "export",
    "tex_dir": "textures",
}

# PER_PROP (the keys a batch entry may override for its own prop) lives in
# rig_static, which is the module that reads them back. Imported lazily inside
# step_clean_batch to avoid a circular import - build_prop imports rig_static.


# ---------------------------------------------------------------- config ----
def _load_config():
    raw = os.environ.get("FIVEM_PROP_JSON")
    if not raw:
        blend = bpy.data.filepath
        if blend:
            raw = os.path.join(os.path.dirname(blend), "_build.json")
    if not raw or not os.path.isfile(raw):
        raise RuntimeError(
            "no config: create _build.json next to the blend, or set FIVEM_PROP_JSON")
    cfg = dict(DEFAULTS)
    with open(raw, encoding="utf-8") as fh:
        cfg.update(json.load(fh))

    blend = cfg.get("blend") or bpy.data.filepath
    if not blend:
        raise RuntimeError("config needs 'blend' when no file is open")
    cfg["blend"] = os.path.abspath(blend)
    base = os.path.dirname(cfg["blend"])
    for key in ("out", "tex_dir"):
        if cfg.get(key):
            cfg[key] = os.path.join(base, cfg[key])
    if not cfg.get("prop"):
        raise RuntimeError("config needs 'prop'")
    return cfg


def _pick_dds(tex_dir, kind, explicit=None):
    """Pick the diffuse / normal / roughness map out of a texture folder."""
    if explicit:
        return os.path.join(tex_dir, explicit)
    if not tex_dir or not os.path.isdir(tex_dir):
        return None
    tags = {
        "col": ("_col", "basecolor", "_diffuse", "_albedo", "_bc"),
        "nor": ("_nor", "_normal", "_nrm"),
        "spec": ("_rou", "_roughness", "_mr", "_spec", "_metal"),
    }[kind]
    cands = [f for f in sorted(os.listdir(tex_dir))
             if f.lower().endswith(".dds") and not f.lower().endswith(".tga.dds")]
    for tag in tags:
        for f in cands:
            if tag in f.lower():
                return os.path.join(tex_dir, f)
    return None


# ---------------------------------------------------------------- helpers ----
def _material_col_dds(mat, tex_dir):
    """The DDS twin of whatever texture feeds this material's diffuse.

    A prop whose parts have their own maps (body / eyes / tongue) must keep them:
    pointing every material at one global diffuse paints the tongue as body skin.
    Must run BEFORE the Sollumz conversion, which rebuilds the node tree.
    """
    if not (tex_dir and os.path.isdir(tex_dir)) or not mat.use_nodes:
        return None

    def twin_of(image):
        if not image:
            return None
        twin = os.path.splitext(os.path.basename(image.name))[0] + ".dds"
        path = os.path.join(tex_dir, twin)
        return path if os.path.isfile(path) else None

    # a material that already went through Sollumz keeps its map on DiffuseSampler,
    # and its Principled BSDF is no longer wired to it - read the node directly
    node = next((n for n in mat.node_tree.nodes
                 if n.type == "TEX_IMAGE" and n.name == "DiffuseSampler"), None)
    if node is not None:
        return twin_of(node.image)

    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return None
    link = next((l for l in bsdf.inputs["Base Color"].links), None)
    while link is not None:
        node = link.from_node
        if node.type == "TEX_IMAGE":
            return twin_of(node.image)
        # walk back through mix / colour nodes to the first image behind them
        upstream = [l for i in node.inputs for l in i.links]
        link = upstream[0] if upstream else None
    return None


# mesh name -> the diffuse DDS its material pointed at, captured before conversion
SRC_DIFFUSE = {}

# [headless] _override is imported from prop_env at the top of this file; the
# upstream GUI-mode definition (window + VIEW_3D area) cannot run under
# `blender --background`, where both are absent.


def _channelbags(action):
    for layer in action.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                yield cb


def _fcurves(action):
    for cb in _channelbags(action):
        for fc in cb.fcurves:
            yield fc


def _select(objs, active=None):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = active or objs[0]


# ------------------------------------------------------------------ steps ----
def step_open(cfg):
    if bpy.data.filepath != cfg["blend"]:
        bpy.ops.wm.open_mainfile(filepath=cfg["blend"])
    print("[1] opened", bpy.data.filepath)


def step_clean(cfg):
    for name in cfg.get("strays", []):
        obj = bpy.data.objects.get(name)
        if obj:
            bpy.data.objects.remove(obj, do_unlink=True)
            print("    removed stray object:", name)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if len(arms) != 1:
        if cfg.get("batch"):
            # batch mode builds one rig per entry, so none may exist yet
            return None
        raise RuntimeError(f"expected exactly 1 armature, found {len(arms)}")
    arm = arms[0]
    scale = tuple(round(v, 5) for v in arm.matrix_world.to_scale())
    print("[2] armature:", arm.name, "| bones:", len(arm.data.bones), "| object scale:", scale)
    if any(abs(v - 1.0) > 1e-6 for v in scale):
        print("    NOTE: object scale is not 1.0 - that is the user's deliberate sizing.")
        print("    Do NOT run transform_apply; it rescales the rest pose but not the action.")
    return arm


def step_unify_root(arm):
    """RAGE needs exactly one root bone; glTF rigs often import as several islands.

    A new static root at the armature origin has an identity rest matrix, so every
    re-parented root keeps its basis channels byte-for-byte - no re-keying needed.
    """
    if arm is None:
        return None
    roots = [b.name for b in arm.data.bones if b.parent is None]
    if len(roots) == 1:
        return None
    print(f"[*] {len(roots)} root bones {roots} - adding one static root above them")
    with bpy.context.temp_override(**_override()):
        _select([arm], arm)
        bpy.ops.object.mode_set(mode="EDIT")
        eb = arm.data.edit_bones
        new = eb.new("root")
        new.head, new.tail, new.roll = (0.0, 0.0, 0.0), (0.0, 0.1, 0.0), 0.0
        for name in roots:
            eb[name].parent = new
            eb[name].use_connect = False
        bpy.ops.object.mode_set(mode="OBJECT")

    rest = arm.data.bones["root"].matrix_local
    if any(abs(rest[i][j] - (1.0 if i == j else 0.0)) > 1e-6 for i in range(4) for j in range(4)):
        raise RuntimeError(f"new root's rest matrix is not identity: {rest}")
    print("    root now:", [b.name for b in arm.data.bones if b.parent is None])
    return "root"


def _unroll_quaternions(action):
    """Make baked quaternion curves travel one way instead of flipping sign.

    nla.bake writes each frame's quaternion independently, so a continuous 360
    degree spin comes out as q, -q, q ... . LINEAR interpolation between a q and
    a -q key sweeps the long way round, so the prop visibly reverses mid-clip:
    measured on a 250-frame spin, 188 direction reversals and a 180 degree jump
    at the halfway frame.

    A quaternion and its negation are the same rotation, so flipping the sign of
    a whole keyframe changes nothing about the pose while making the curve
    continuous. Walk the keys in frame order and negate any key whose dot product
    with the previous one is negative.
    """
    groups = {}
    for cb in _channelbags(action):
        for fc in cb.fcurves:
            if not fc.data_path.endswith("rotation_quaternion"):
                continue
            groups.setdefault(fc.data_path, {})[fc.array_index] = fc

    fixed = 0
    for path, comps in groups.items():
        if len(comps) != 4:
            continue
        curves = [comps[i] for i in range(4)]
        counts = {len(fc.keyframe_points) for fc in curves}
        if len(counts) != 1:
            continue
        n = counts.pop()
        prev = None
        flipped_any = False
        for i in range(n):
            q = [fc.keyframe_points[i].co[1] for fc in curves]
            if prev is not None:
                dot = sum(a * b for a, b in zip(q, prev))
                if dot < 0.0:
                    for fc in curves:
                        kp = fc.keyframe_points[i]
                        kp.co[1] = -kp.co[1]
                        kp.handle_left[1] = -kp.handle_left[1]
                        kp.handle_right[1] = -kp.handle_right[1]
                    q = [-v for v in q]
                    flipped_any = True
            prev = q
        if flipped_any:
            for fc in curves:
                fc.update()
            fixed += 1
    return fixed


def step_animation(cfg, arm, meshes=None):
    """30 fps, keyed on every integer frame, no scale curves, LINEAR."""
    sc = bpy.context.scene
    action = arm.animation_data.action
    if action is None:
        raise RuntimeError(f"{arm.name}: no action to bake - did rigging run?")
    # Before anything reads the action: a keyframe whose quaternion got
    # normalised to w >= 0 (mathutils does that on assignment) is the negation of
    # the rotation you asked for. LINEAR interpolation between q and -q crosses
    # the 180 degree pole via zero, so a 360 degree spin visibly reverses at the
    # halfway frame. Walking the keys and negating the flipped ones restores the
    # one-directional travel without changing any pose.
    pre_fixed = _unroll_quaternions(action)
    if pre_fixed:
        print(f"    unrolled {pre_fixed} source quaternion channel(s) before bake")
    # glTF actions are timed in seconds; Blender converted them with whatever fps
    # the scene had at import (24). Switching to 30 without rescaling would play
    # the clip 25% fast, so move every key by the fps ratio first.
    src_fps = sc.render.fps / (sc.render.fps_base or 1.0)
    ratio = cfg["fps"] / src_fps
    if abs(ratio - 1.0) > 1e-6:
        for fc in _fcurves(action):
            for k in fc.keyframe_points:
                k.co[0] *= ratio
                k.handle_left[0] *= ratio
                k.handle_right[0] *= ratio
            fc.update()
        print("    rescaled keys by %g (%g fps -> %g fps)" % (ratio, src_fps, cfg["fps"]))

    # Pose-bone location is measured in armature units, not in bone lengths, so
    # shrinking a rig's rest pose leaves the action's location keys at their old
    # size - the prop still travels its original 60m while the body is 1m tall, and
    # the clip plays 5x too large. loc_scale brings those keys down with the rest.
    # Tracked on the action so a rebuild does not scale them a second time.
    want = float(cfg.get("loc_scale", 1.0))
    done = float(action.get("fivem_loc_scale", 1.0))
    delta = want / done
    if abs(delta - 1.0) > 1e-9:
        touched = 0
        for fc in _fcurves(action):
            if not fc.data_path.endswith(".location"):
                continue
            for kp in fc.keyframe_points:
                kp.co[1] *= delta
                kp.handle_left[1] *= delta
                kp.handle_right[1] *= delta
            fc.update()
            touched += 1
        action["fivem_loc_scale"] = want
        print("    scaled %d location curves by %g (bone motion vs rig size)"
              % (touched, delta))

    sc.render.fps = cfg["fps"]
    sc.render.fps_base = 1.0
    src_range = tuple(action.frame_range)
    frame_end = cfg.get("frame_end") or math.ceil(src_range[1])
    if frame_end < math.ceil(src_range[1]):
        raise RuntimeError(
            f"frame_end {frame_end} truncates the action, which runs to "
            f"{src_range[1]:g}; raise it or drop the key from _build.json")
    sc.frame_start = 0
    sc.frame_end = frame_end
    print("[3] source action:", action.name, tuple(round(v, 3) for v in src_range),
          "-> 0..%d @ %d fps" % (frame_end, cfg["fps"]))

    with bpy.context.temp_override(**_override()):
        _select([arm], arm)
        bpy.ops.object.mode_set(mode="POSE")
        bpy.ops.pose.select_all(action="SELECT")
        bpy.ops.nla.bake(frame_start=0, frame_end=frame_end, step=1,
                         only_selected=False, visual_keying=True,
                         clear_constraints=False, clear_parents=False,
                         use_current_action=True, bake_types={"POSE"})
        bpy.ops.object.mode_set(mode="OBJECT")

    action = arm.animation_data.action
    removed_scale = removed_sub = 0
    for cb in _channelbags(action):
        for fc in list(cb.fcurves):
            if fc.data_path.endswith("scale"):
                cb.fcurves.remove(fc)
                removed_scale += 1
    for cb in _channelbags(action):
        for fc in cb.fcurves:
            drop = [k for k in fc.keyframe_points
                    if abs(k.co[0] - round(k.co[0])) > 1e-4]
            for k in reversed(drop):
                fc.keyframe_points.remove(k, fast=True)
            removed_sub += len(drop)
            for k in fc.keyframe_points:
                k.interpolation = "LINEAR"
            fc.update()

    unrolled = _unroll_quaternions(action)
    if unrolled:
        print(f"    unrolled quaternion sign flips on {unrolled} bone channel(s)")

    counts = sorted({len(fc.keyframe_points) for fc in _fcurves(action)})
    print(f"    removed {removed_scale} scale curves, {removed_sub} sub-frame keys")
    print("    keyframe counts per curve:", counts, "(want [%d])" % (frame_end + 1))
    if counts != [frame_end + 1]:
        print("    WARNING: keyframe counts are not uniform")
    if removed_scale:
        print("    WARNING: scale curves were present - they crash CodeWalker")

    dg = bpy.context.evaluated_depsgraph_get()
    # the mesh belonging to THIS armature - in a batch, "the first mesh in the
    # scene" measures the wrong prop and reports a bogus 0%
    mesh = (meshes or [None])[0] or next(
        (o for o in bpy.data.objects
         if o.type == "MESH" and o.parent == arm), None) \
        or next(o for o in bpy.data.objects if o.type == "MESH")

    def snapshot(frame):
        sc.frame_set(frame)
        ev = mesh.evaluated_get(dg)
        m = ev.to_mesh()
        pts = [v.co.copy() for v in m.vertices]
        ev.to_mesh_clear()
        return pts

    # Sampling frame_end//2 is useless for a loop with a whole number of cycles:
    # that frame is the same phase as frame 0 and always measures 0. Probe
    # quarter-periods and keep the largest swing.
    anchor = snapshot(0)
    best, best_frame = 0.0, 0
    for frac in (0.25, 0.5, 0.125, 0.375):
        f = int(round(frame_end * frac))
        moved = max((p - q).length for p, q in zip(anchor, snapshot(f)))
        if moved > best:
            best, best_frame = moved, f
    size = max(mesh.dimensions)
    print(f"    max displacement 0->{best_frame}: {best:.3f} "
          f"({100 * best / size:.1f}% of body) - want 5-15%, not 0")
    sc.frame_set(0)
    return action, frame_end


def step_bone_flags(arm, action, new_root=None):
    """Rot on every bone; Trans only where a location curve actually moves."""
    loc_bones = set()
    for fc in _fcurves(action):
        if fc.data_path.endswith(".location"):
            vals = [k.co[1] for k in fc.keyframe_points]
            if vals and max(abs(v) for v in vals) > 1e-6:
                loc_bones.add(fc.data_path.split('"')[1])

    for bone in arm.data.bones:
        props = bone.bone_properties
        props.flags.clear()
        names = ["RotX", "RotY", "RotZ"]
        if bone.name in loc_bones:
            names += ["TransX", "TransY", "TransZ"]
        for n in names:
            props.flags.add().name = n

    if new_root:
        # a static root with no channels: Sollumz gives it tag 0 and the YCD needs
        # no entry for it
        bone = arm.data.bones[new_root].bone_properties
        bone.flags.clear()
        for n in ("RotX", "RotY", "RotZ", "TransX", "TransY", "TransZ"):
            bone.flags.add().name = n
        print("    static root '%s' tagged %d" % (new_root, bone.get_tag()))

    dist = Counter(", ".join(f.name for f in b.bone_properties.flags) or "NONE"
                   for b in arm.data.bones)
    print("[4] bones with location motion:", len(loc_bones))
    print("    flag distribution:", dict(dist))
    roots = [b.name for b in arm.data.bones if b.parent is None]
    print("    root bones:", roots, "| tag:", arm.data.bones[roots[0]].bone_properties.get_tag())


def step_drawable(cfg, arm, meshes=None, prop=None):
    """Unparent from the import chain, then make the armature the drawable."""
    prop = prop or cfg["prop"]
    world = arm.matrix_world.copy()
    arm.parent = None
    arm.matrix_world = world

    if meshes is None:
        # single-prop mode: the armature came from the file, its meshes are the scene's
        for obj in [o for o in bpy.data.objects if o.type in ("EMPTY", "LIGHT")]:
            bpy.data.objects.remove(obj, do_unlink=True)
        meshes = [o for o in bpy.data.objects if o.type == "MESH"]

    arm.name = prop
    arm.data.name = prop
    arm.sollum_type = SollumType.DRAWABLE

    mesh_map = cfg.get("mesh_map", {})
    for mesh in meshes:
        if mesh.sollum_type == SollumType.DRAWABLE_MODEL:
            # rebuilding a prop that is already a drawable: keep the name it has,
            # do not prefix it a second time
            base = mesh.name[:-len(".model")] if mesh.name.endswith(".model") else mesh.name
        else:
            base = mesh_map.get(mesh.name) or f"{prop}_{mesh.name.lstrip('_')[:24]}"
        mesh.name = base
        convert_obj_to_model(mesh)
        mesh.name = f"{base}.model"
        mesh.parent = arm
        for mod in mesh.modifiers:
            if mod.type == "ARMATURE":
                mod.object = arm
        uv = mesh.data.uv_layers
        if uv and uv[0].name != "UVMap 0":
            uv[0].name = "UVMap 0"
        # STANDING REQUIREMENT: white vertex colour + emissive shader = glows at night.
        # Rewrite unless it is already the white CORNER byte colour we want - on a
        # rebuild the mesh is live and dropping the old one churns vertex data.
        ca = next((c for c in mesh.data.color_attributes
                   if c.name == "Color 1" and c.domain == "CORNER"
                   and c.data_type == "BYTE_COLOR"), None)
        if ca is None or any(tuple(d.color) != (1.0, 1.0, 1.0, 1.0) for d in ca.data):
            for existing in list(mesh.data.color_attributes):
                mesh.data.color_attributes.remove(existing)
            ca = mesh.data.color_attributes.new(name="Color 1", type="BYTE_COLOR",
                                                domain="CORNER")
            for i in range(len(ca.data)):
                ca.data[i].color = (1.0, 1.0, 1.0, 1.0)     # RGB 255,255,255 alpha 255
        print("    mesh:", mesh.name, "| uv:", [l.name for l in uv],
              "| colours:", [c.name for c in mesh.data.color_attributes],
              "| mats:", [m.name for m in mesh.data.materials])
    return meshes


def step_materials(cfg, meshes):
    """Convert to a Sollumz shader, point textures at DDS, mark them embedded."""
    mat_ops = importlib.import_module("bl_ext.user_default.sollumz.ydr.operators.materials")
    shader_mod = importlib.import_module("bl_ext.user_default.sollumz.ydr.shader_materials")
    shader = cfg["shader"]

    index = next((i for i, s in enumerate(mat_ops.shadermats) if s.value == shader), None)
    if index is None:
        raise RuntimeError(f"shader not found: {shader}")

    # capture each mesh's own diffuse before the conversion rewrites the node tree
    SRC_DIFFUSE.clear()
    mat_dds = cfg.get("mat_dds", {})
    for mesh in meshes:
        entry_override = mesh.get("fivem_col_dds")
        for mat in mesh.data.materials:
            override = entry_override or mat_dds.get(mat.name)
            if override:
                SRC_DIFFUSE[mesh.name] = os.path.join(cfg["tex_dir"], override)
                continue
            dds = _material_col_dds(mat, cfg.get("tex_dir"))
            if dds:
                SRC_DIFFUSE[mesh.name] = dds

    # already-converted materials are left alone: converting again appends another
    # suffix and rebuilds the node tree on every rebuild
    todo = [m for m in meshes
            if any(getattr(mat, "sollum_type", None) != "sollumz_material_shader"
                   for mat in m.data.materials)]
    if todo:
        with bpy.context.temp_override(**_override()):
            _select(todo)
            bpy.context.window_manager.sz_shader_material_index = index
            bpy.ops.sollumz.convertallmaterialstoselected()
    print("    converted %d of %d mesh(es); rest already use a Sollumz shader"
          % (len(todo), len(meshes)))

    shader_def = shader_mod.ShaderManager.find_shader(shader)
    params = [p.name for p in shader_def.parameters] if shader_def else []
    wanted = {"DiffuseSampler": ("col", "col_dds")}
    if "BumpSampler" in params:
        wanted["BumpSampler"] = ("nor", "nor_dds")
    if "SpecSampler" in params:
        wanted["SpecSampler"] = ("spec", "spec_dds")
    sources = {node: _pick_dds(cfg.get("tex_dir"), kind, cfg.get(override))
               for node, (kind, override) in wanted.items()}
    print("[5] shader:", shader, "| params:", params)
    # only the shared fallback - a mesh with its own col_dds overrides this, and
    # the per-mesh "diffuse <-" lines below are the ones that actually ship
    for node, path in sources.items():
        print(f"    {node:14} <- {os.path.basename(path) if path else 'MISSING'}"
              f"{'  (fallback, per-mesh override may win)' if path else ''}")

    embedded = 0
    used = set()
    for mesh in meshes:
        for mat in mesh.data.materials:
            if not mat or getattr(mat, "sollum_type", None) != "sollumz_material_shader":
                continue
            per_mat = dict(sources)
            if mesh.name in SRC_DIFFUSE and os.path.isfile(SRC_DIFFUSE[mesh.name]):
                per_mat["DiffuseSampler"] = SRC_DIFFUSE[mesh.name]
            used.add(per_mat.get("DiffuseSampler"))
            nodes = {n.name: n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE"}
            # convertallmaterialstoselected rebuilds the tree, sometimes renaming
            # the diffuse node ("Image Texture" / ".001"); fall back to any image
            # node that is not wired into the Bump or Spec slot
            if "DiffuseSampler" not in nodes and per_mat.get("DiffuseSampler"):
                linked = {l.from_node.name for n in mat.node_tree.nodes
                          if n.type in ("NORMAL_MAP", "SPECULAR_BSDF")
                          for i in n.inputs for l in i.links}
                spare = [n.name for n in mat.node_tree.nodes
                         if n.type == "TEX_IMAGE" and n.name not in linked]
                if spare:
                    nodes["DiffuseSampler"] = next(n for n in mat.node_tree.nodes
                                                   if n.name == spare[0])
            for node_name, dds in per_mat.items():
                node = nodes.get(node_name)
                if node is None or not dds:
                    continue
                node.image = bpy.data.images.load(dds, check_existing=True)
                # DXT5 stores alpha premultiplied-style in sRGB; linear reads it wrong
                node.image.colorspace_settings.name = "sRGB"
                if node.image.packed_file:
                    node.image.unpack(method="REMOVE")
                node.image.filepath = dds
                try:
                    node.image.reload()
                except Exception as exc:
                    print("    reload failed:", exc)
                node.image.pack()
                node.texture_properties.embedded = True
                embedded += 1
    print("    embedded texture nodes:", embedded,
          "| distinct diffuse maps:", len({p for p in used if p}))
    for path in sorted({p for p in used if p}):
        print("      diffuse <-", os.path.basename(path))
    if not embedded:
        raise RuntimeError("no texture was embedded - the drawable would need a .ytd")


def _make_clip(arm, action, frame_end, fps):
    """One `clip@<drawable>` dictionary: hash and name both the drawable name."""
    prop = arm.name
    root = create_anim_obj(SollumType.CLIP_DICTIONARY)
    root.name = f"clip@{prop}"
    anims = create_anim_obj(SollumType.ANIMATIONS)
    anims.parent = root
    clips = create_anim_obj(SollumType.CLIPS)
    clips.parent = root

    anim = create_anim_obj(SollumType.ANIMATION)
    anim.name = f"{prop}_anim"
    anim.parent = anims
    ap = anim.animation_properties
    ap.hash = prop
    ap.action = action
    ap.target_id_type = "ARMATURE"
    ap.target_id = arm.data

    clip = create_anim_obj(SollumType.CLIP)
    clip.name = f"{prop}_clip"
    clip.parent = clips
    cp = clip.clip_properties
    cp.hash = prop
    cp.name = prop
    cp.duration = frame_end / float(fps)
    ca = cp.animations.add()
    ca.animation = anim
    ca.start_frame = 0.0
    ca.end_frame = float(frame_end)

    # target_id must resolve, or export dies with
    # "The armature bone-map is required at this point"
    from bl_ext.user_default.sollumz.tools.animationhelper import get_target_from_id
    if get_target_from_id(ap.target_id) is None:
        raise RuntimeError("target_id does not resolve to a scene armature object")
    print("[6] clip hash:", cp.hash, "| name:", cp.name,
          "| duration:", round(cp.duration, 4))
    return root


def step_clip_dictionary(cfg, arm, action, frame_end):
    """Clip hash and animation hash must equal the drawable name."""
    for obj in [o for o in bpy.data.objects
                if o.sollum_type in (SollumType.CLIP_DICTIONARY, SollumType.ANIMATIONS,
                                     SollumType.CLIPS, SollumType.ANIMATION,
                                     SollumType.CLIP)]:
        bpy.data.objects.remove(obj, do_unlink=True)
    return _make_clip(arm, action, frame_end, cfg["fps"])


def step_clips_batch(cfg, pairs):
    for obj in [o for o in bpy.data.objects
                if o.sollum_type in (SollumType.CLIP_DICTIONARY, SollumType.ANIMATIONS,
                                     SollumType.CLIPS, SollumType.ANIMATION,
                                     SollumType.CLIP)]:
        bpy.data.objects.remove(obj, do_unlink=True)
    return [_make_clip(arm, action, frame_end, cfg["fps"])
            for arm, action, frame_end in pairs]


def _make_ytyp(ytyp_name, arms):
    """One CMapTypes holding one archetype per armature, each auto-starting its clip."""
    sc = bpy.context.scene
    sc.ytyps.clear()
    # clear() leaves ytyp_index dangling when a previous run had more ytyps than
    # this one, and get_selected_ytyp() returns None - which makes
    # createarchetypefromselected fail its poll with "context is incorrect"
    if sc.ytyp_index >= len(sc.ytyps):
        sc.ytyp_index = 0
    ytyp = sc.ytyps.add()
    ytyp.name = ytyp_name
    for arm in arms:
        with bpy.context.temp_override(**_override()):
            _select([arm], arm)
            bpy.ops.sollumz.createarchetypefromselected()
        arch = ytyp.archetypes[-1]
        prop = arm.name
        arch.name = prop
        arch.texture_dictionary = prop
        arch.clip_dictionary = f"clip@{prop}"
        # embedded collision -> physics dictionary = drawable name
        has_bound = any(getattr(c, "sollum_type", None) == SollumType.BOUND_COMPOSITE
                        for c in arm.children)
        arch.physics_dictionary = prop if has_bound else ""
        arch.flags.flag10 = True     # Has Anim (YCD)
        arch.flags.flag20 = True     # Auto Start Anim
        arch.flags.flag18 = False    # Dynamic - no working prop sets this
        total = int(arch.flags.total)     # Sollumz exposes this as a string
        if total != 524800:
            raise RuntimeError(f"{prop}: unexpected flags {total}, expected 524800")
        print(f"[7] archetype {prop}: flags {total}")
    if len(ytyp.archetypes) != len(arms):
        raise RuntimeError(f"{len(ytyp.archetypes)} archetypes for {len(arms)} arms")
    return ytyp


def step_ytyp(cfg, arm):
    _make_ytyp(cfg["prop"], [arm])


def step_ytyp_batch(cfg, arms):
    _make_ytyp(cfg["prop"], arms)


def _export(cfg, arms, clip_roots):
    """Binary YDR + YTYP straight out; the YCD only as XML, converted after."""
    out_dir, prop = cfg["out"], cfg["prop"]
    os.makedirs(out_dir, exist_ok=True)
    # a rebuild under a different name would otherwise leave the previous
    # run's .ydr / .ycd behind and they would ship alongside
    for name in os.listdir(out_dir):
        path = os.path.join(out_dir, name)
        if os.path.isfile(path) and name.split(".")[-1] in ("ydr", "ytyp", "ycd", "xml"):
            os.remove(path)

    # drawables only - the export would otherwise write each clip dictionary as a
    # node under a bogus `.ydr` name, and the clip roots need direct_export=False
    with bpy.context.temp_override(**_override()):
        _select(arms, arms[0])
        bpy.ops.sollumz.export_assets(
            directory=out_dir, direct_export=True, use_custom_settings=True,
            target_formats={"NATIVE"}, target_versions={"GEN8"},
            limit_to_selected=True, exclude_skeleton=False, apply_transforms=False)

    bpy.ops.sollumz.export_ytyp_io(directory=out_dir, use_custom_settings=True,
                                   target_formats={"NATIVE"}, target_versions={"GEN8"})

    for root in clip_roots:
        name = root.name[len("clip@"):]
        with bpy.context.temp_override(**_override()):
            _select([root], root)
            bpy.ops.sollumz.export_assets_legacy(directory=out_dir, direct_export=False)
        src = os.path.join(out_dir, "clip", f"{name}.ycd.xml")
        dst = os.path.join(out_dir, f"clip@{name}.ycd.xml")
        if os.path.isfile(src):
            shutil.move(src, dst)
    shutil.rmtree(os.path.join(out_dir, "clip"), ignore_errors=True)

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
    print("\n    YCD is still XML - run ycd_to_binary.py on each, then verify_prop.py")
    return out_dir


def step_export(cfg, arm, clip_root):
    return _export(cfg, [arm], [clip_root])


def step_export_batch(cfg, arms, clip_roots):
    return _export(cfg, arms, clip_roots)


def step_clean_batch(cfg, entries):
    """Delete stray/non-prop objects, then unparent each drawable from its empty.

    Every entry must resolve to at least one mesh, or the rig has nothing to skin.
    """
    for name in cfg.get("strays", []):
        obj = bpy.data.objects.get(name)
        if obj:
            bpy.data.objects.remove(obj, do_unlink=True)
            print("    removed stray object:", name)

    groups = []
    for entry in entries:
        prop = entry["prop"]
        names = entry["meshes"] if isinstance(entry["meshes"], list) else [entry["meshes"]]
        meshes = [bpy.data.objects[n] for n in names]
        for mesh in meshes:
            world = mesh.matrix_world.copy()
            mesh.parent = None
            mesh.matrix_world = world
            # carried on the object so rig_static and step_materials can honour a
            # per-prop override. Everything in rig_static.PER_PROP is read back as
            # `fivem_<key>`; a key absent from the entry is left unset and the
            # global wins - so a batch can mix a jellyfish with fish.
            import rig_static as _rs
            for key in _rs.PER_PROP:
                if key in entry:
                    mesh[f"fivem_{key}"] = entry[key]
        groups.append((prop, meshes))
        print(f"[2] {prop}: {len(meshes)} mesh(es) "
              f"{[m.name for m in meshes]}")

    for obj in [o for o in bpy.data.objects if o.type == "EMPTY"]:
        bpy.data.objects.remove(obj, do_unlink=True)
    return groups


def _build_one(cfg, prop, meshes, arm):
    """Rig (if needed), bake, flag, label, convert, texture - one prop."""
    if arm is None:
        import rig_static
        # rig_static places bones in world space and the fresh armature sits at
        # identity, so the mesh keeps its own transform untouched
        arm = rig_static.build_one(cfg, meshes, prop)
    elif cfg.get("reanimate"):
        # a rebuild on the _sollumz blend reuses the rig it already has, so
        # changing rig_static's knobs (amp, ramp, cycles, jaw...) would otherwise
        # silently do nothing - the action is already baked. Re-key it instead of
        # re-rigging, which would throw the skin weights away.
        import rig_static
        rig_static.animate(arm, cfg)
    new_root = step_unify_root(arm)
    action, frame_end = step_animation(cfg, arm, meshes)
    step_bone_flags(arm, action, new_root)
    step_drawable(cfg, arm, meshes, prop)
    step_materials(cfg, meshes)
    collision_cfg = cfg.get("collision")
    if collision_cfg:
        import collision_auto
        coll = collision_auto.build_collision(arm, meshes, collision_cfg)
        print("[6] collision: %d box + %d cylinder, %d primitive(s)"
              % (coll["counts"]["boxes"], coll["counts"]["cylinders"],
                 len(coll["primitives"])))
    return arm.name, arm, action, frame_end


def main():
    cfg = _load_config()
    print("=== build prop:", cfg["prop"], "===")
    if bpy.data.is_dirty:
        print("NOTE: unsaved changes in the open file are discarded by the next open")
    step_open(cfg)

    if cfg.get("batch"):
        groups = step_clean_batch(cfg, cfg["batch"])
        wanted = {p for p, _ in groups}
        arms = {a.name: a for a in bpy.data.objects
                if a.type == "ARMATURE" and a.name in wanted}
        pairs = [_build_one(cfg, prop, meshes, arms.get(prop))
                 for prop, meshes in groups]
        step_clips_batch(cfg, [(a, act, fe) for _, a, act, fe in pairs])
        step_ytyp_batch(cfg, [a for _, a, _, _ in pairs])
        blend_out = os.path.join(os.path.dirname(cfg["blend"]),
                                 f"{cfg['prop']}_sollumz.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend_out)
        step_export_batch(cfg, [a for _, a, _, _ in pairs],
                          [c for c in bpy.data.objects
                           if c.sollum_type == SollumType.CLIP_DICTIONARY])
        print("\nDONE")
        return

    arm = step_clean(cfg)
    _, arm, action, frame_end = _build_one(cfg, cfg["prop"],
                                           [o for o in bpy.data.objects
                                            if o.type == "MESH" and o.parent == arm],
                                           arm)
    clip_root = step_clip_dictionary(cfg, arm, action, frame_end)
    step_ytyp(cfg, arm)
    blend_out = os.path.join(os.path.dirname(cfg["blend"]), f"{cfg['prop']}_sollumz.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_out)
    out_dir = step_export(cfg, arm, clip_root)
    print("\nDONE")
    return out_dir


main()
