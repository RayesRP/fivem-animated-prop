"""Rig a static mesh and write a swim cycle, for props that ship without a skeleton.

OBJ / GLB sources for these props are unrigged single meshes. This builds the
skeleton a YCD needs and keys a loopable wave onto it, so `build_prop.py` can
run its normal pipeline afterwards.

    import rig_static
    arm = rig_static.build_one(cfg, mesh_objects)

Called by build_prop.py's batch mode; runnable on its own for one mesh:

    exec(open(r"<skill>\\rig_static.py").read())
    arm = build_one(_load_config(), [bpy.data.objects["ikan_abyssal_shark.model"]])

What it makes
-------------
A chain of `bones` bones from the head to the tail, one static root, and a
travelling S-wave on the rest:

    spine_00  (root, head end, NO keys - the head stays put)
    spine_01 .. spine_NN   RotZ, amplitude ramping toward the tail
    jaw                    hinges down on a line FITTED TO THE MESH
    fin_l / fin_r          pectoral flap
    limb_{i}_{l,r}         limb swing, for arms and legs (off by default)

Only rotation is keyed. No location and no scale curves, so no Trans* bone flags
and nothing for `loc_scale` to rescale.

Config (all optional, in `_build.json`):

    bones 8      cycles 2    wave 0.75    amp 0.22    ramp 1.5
    fins true    fin_amp 0.35 fin_cycles 2
    jaw true     jaw_amp 0.42 bites 2
    limbs 0      limb_y 0.5  limb_spread 0.5   limb_drop 0.4
    limb_amp 0.45   limb_cycles 1
    frame_end 60 fps 30

`cycles` is tail beats per clip and MUST be a whole number or the loop jumps.
`wave` is wavelengths along the body: ~0.75 swims, 2+ cancels out.
`ramp` is how sharply the wave grows toward the tail - 1.5 leaves the front of
the body stiff, 0.8 makes the whole body undulate.

Turn `jaw` off for a prop whose "head" is a bare sphere - there is no mouth line
to find and the weights would tear the eye off.

Limbs
-----
An unrigged source has no bone for an arm, leg or tentacle, so that whole region
is skinned to the spine and gets dragged through the body wave. Rigging one bone
per limb stops that. Set `limbs` to the number of PAIRS and say where each pair
sits along the body:

    limbs 2   limb_y 0.5    (pair 0 at mid body, pair 1 further back)
              limb_spread 0.5   half-span, as a fraction of body width
              limb_drop 0.4     how far the tip falls below the spine
              limb_amp 0.45     swing amplitude, radians
              limb_cycles 1     swing beats per clip

Every pair is mirrored left/right, matching `fins`. `limbs 0` (the default)
leaves the rig exactly as it was, so existing props are unaffected.
"""
import bpy
import math
import os
from mathutils import Matrix, Quaternion, Vector

# [headless] fivem-animated-prop plugin: context override lives in prop_env
# (no window / VIEW_3D area under `blender --background`).
import prop_env  # noqa: E402
_override = prop_env.override

# GTA's vertex format has 4 blend weights and 4 blend indices. More influences
# than this are silently dropped on export, which is why every vertex has to be
# capped here rather than relying on the exporter to sort it out.
MAX_INFLUENCES = 4

# Keys a batch entry may override for its own prop. build_prop stamps them onto
# the mesh as `fivem_<key>` and build_one reads them back. Without this a
# jellyfish and a fish would have to share one rig config, which cannot work -
# one wants a stiff bell with tentacle limbs, the other a tail wave.
PER_PROP = (
    "col_dds", "nor_dds", "spec_dds",
    "fins", "fin_amp", "fin_cycles",
    "jaw", "jaw_amp", "bites",
    "bones", "cycles", "wave", "amp", "ramp", "head", "head_hold", "weight_floor",
    "limbs", "limb_y", "limb_z", "limb_spread", "limb_drop",
    "limb_amp", "limb_cycles",
    "bell", "bell_z", "bell_len", "bell_amp", "bell_cycles",
)

DEFAULTS = {
    "bones": 8,
    # cycles = tail beats per clip. Must be a whole number or the loop jumps.
    "cycles": 2,
    # wave = wavelengths carried along the body. ~0.75 is a swimming fish; 2 or
    # more puts adjacent bones ~180 deg out of phase and they cancel, so the
    # body stops visibly bending.
    "wave": 0.75,
    "amp": 0.22,
    # ramp = how sharply amplitude grows toward the tail: amp * (i/n) ** ramp.
    # 1.5 leaves the front third of the body almost rigid; below 1 the head
    # carries some motion too, which is what makes a fish read as undulating
    # rather than as a tail wagging on a stiff body.
    "ramp": 1.5,
    # weight_floor = skinning falloff softness, in world units. Neighbours must
    # share nearly all of their bone influence or a bend tears them apart and
    # the body reads as squashed. Raise it to smooth a short fat prop further;
    # lower it toward rigid binding on a very long thin one.
    "weight_floor": 0.15,
    "fin_amp": 0.35,
    # fin_cycles = fin beats per clip, independent of `cycles`. At the same
    # count as the tail the whole body pulses in unison; a different count
    # separates the fin ripple from the body wave.
    "fin_cycles": 2,
    "fins": True,
    # limbs = number of limb PAIRS (arm/leg/tentacle), mirrored like fins. 0 pads
    # out the armpit-to-body smoothness but means an arm has no bone of its own
    # and gets dragged by the spine wave. See the module docstring.
    "limbs": 0,
    "limb_y": 0.5,       # pair i sits at lerp(limb_y, 0.8, i/(limbs-1)) of the body
    "limb_spread": 0.5,  # half-span from the spine, as a fraction of body width
    "limb_drop": 0.4,    # tip offset below the spine, as a fraction of body span
    "limb_amp": 0.45,    # swing amplitude, radians
    # limb_cycles = swing beats per clip. A different count from `cycles` keeps
    # the limbs out of lockstep with the tail, which reads as swimming.
    "limb_cycles": 1,
    "jaw": True,
    "jaw_amp": 0.42,
    "bites": 2,
    "frame_end": 60,
    "fps": 30,
    # "low" / "high" forces which end of the Y span is the head. Leave unset to
    # let the detector decide, and set it whenever its printed cues disagree with
    # what the model actually looks like - a reversed rig waves the head.
    "head": None,
}

# [headless] _override is imported from prop_env at the top of this file; the
# upstream GUI-mode definition (window + VIEW_3D area) cannot run under
# `blender --background`, where both are absent.

# ------------------------------------------------------------------ geometry --
def _bounds(objs):
    pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _end_stats(objs, lo, hi, frac=0.25):
    """Width and vertex density at each end of the Y span.

    Two independent cues for which end is the head:
      width   - a fish tapers; the tail is the thinner end
      density - a long thin caudal fin can be half the bounding box and still
                hold a tenth of the vertices, so the sparse end is the tail

    Width is the median slab within the end, so one flared or angled fin cannot
    decide it alone. Density is vertices per unit length.
    """
    span = hi.y - lo.y
    if span <= 0:
        raise RuntimeError(f"mesh has no Y span ({span:.4g})")
    pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    stats = []
    for low in (True, False):
        start = lo.y if low else hi.y - span * frac
        end = start + span * frac
        band = [p for p in pts if start <= p.y <= end]
        slabs = []
        for i in range(3):
            a, b = start + span * frac * i / 3, start + span * frac * (i + 1) / 3
            xs = [p.x for p in band if a <= p.y <= b]
            if xs:
                slabs.append(max(xs) - min(xs))
        slabs.sort()
        stats.append((slabs[len(slabs) // 2] if slabs else 0.0,
                      len(band) / (span * frac)))
    return stats


def _head_is_low_y(objs, lo, hi, override=None):
    """Which end of the Y span is the head.

    The root bone sits at the head and is the only bone with no keys, so getting
    this backwards keeps the tail still and waves the head. No measurement is
    safe on every model, so `head` in _build.json ("low" / "high") skips the
    detector entirely - set it whenever the printed cues look wrong.
    """
    (w_lo, d_lo), (w_hi, d_hi) = _end_stats(objs, lo, hi)
    print(f"    head cues: low  width {w_lo:.3f} density {d_lo:.2f}/u")
    print(f"               high width {w_hi:.3f} density {d_hi:.2f}/u")
    if override in ("low", "high"):
        print(f"    head: {override} (forced by _build.json)")
        return override == "low"
    by_width, by_density = w_lo > w_hi, d_lo > d_hi
    if by_width != by_density:
        # density wins: a flared caudal fin can be the widest part of a fish, but
        # it is almost always the sparsest
        print("    WARNING: width and density disagree - going with density.")
        print('    If the rig comes out reversed, set "head": "low" or "high" '
              "in _build.json.")
    return by_density


# --------------------------------------------------------------------- rig ----
def _mouth_cut(objs, lo, hi, head_low):
    """Find the line a jaw actually hinges on, from the mesh.

    A jaw is not a plane at a fixed height. The mouth line runs from the snout
    tip at mid-height back and upward to the jaw joint beside the eye. Placing
    the hinge at a guessed Z would either leave the mouth shut or slice through
    solid skull, so fit the line to the geometry instead:

      y0 = snout - where the head stops tapering at the front
      y1 = joint - the widest point behind it (the cheek / gill area), moved
                   back by a fraction, which is where a real jaw joint sits
      z0 = the vertical middle of the snout cross-section
      z1 = the tallest point of the cross-section at the joint

    Returns (y0, z0, y1, z1) or None when the mouth is not visible from outside.
    """
    ys = [(o.matrix_world @ v.co) for o in objs for v in o.data.vertices]
    span = hi.y - lo.y
    head_y = lo.y if head_low else hi.y
    sign = 1.0 if head_low else -1.0

    def slab(frac_a, frac_b):
        a, b = head_y + sign * span * frac_a, head_y + sign * span * frac_b
        rng = (min(a, b), max(a, b))
        return [p for p in ys if rng[0] <= p.y <= rng[1]]

    # snout: between 12% and 20% of the span in from the tip
    snout = slab(0.12, 0.20)
    if len(snout) < 8:
        return None
    z0 = (min(p.z for p in snout) + max(p.z for p in snout)) / 2.0
    y0 = head_y + sign * span * 0.16

    # joint: the widest cross-section in the front half, then step back a little
    best_w, best_i = -1.0, None
    for i in range(6):
        s = slab(0.20 + i * 0.05, 0.25 + i * 0.05)
        if len(s) < 8:
            continue
        w = max(p.x for p in s) - min(p.x for p in s)
        if w > best_w:
            best_w, best_i = w, i
    if best_i is None:
        return None
    joint = slab(0.20 + best_i * 0.05, 0.25 + best_i * 0.05)
    z1 = max(p.z for p in joint)
    y1 = head_y + sign * span * (0.22 + best_i * 0.05)
    if abs(y1 - y0) < span * 0.05:
        return None
    return y0, z0, y1, z1


def _bone_edges(objs, lo, hi, n, head_low, head_hold=0.0):
    """Bone boundaries placed by vertex density, not by arc length.

    Returns `n+1` Y values in **rig order**: edges[0] is the head, edges[n] the
    tail. build_rig puts the static root on edges[0], so this order is what
    decides which end moves - get it backwards and the head waves instead.

    A fish is not uniform along Y: a long thin tail fin can be half the bounding
    box while holding a tenth of the vertices. Splitting the span evenly puts
    most bones in the fin and starves the body, so the body barely bends.
    Cutting at equal vertex-count quantiles gives each bone a comparable share
    of the mesh instead.

    Quantiles alone leave the static root far too short on a mesh whose vertices
    pile up at the head: 1/n of the vertices then covers only a few percent of
    the BODY, so the head is on an animated bone and visibly moves. `head_hold`
    is the share of the span the root gets outright, before the remaining bones
    split the rest by density. 0 leaves the old quantile behaviour.
    """
    ys = sorted((o.matrix_world @ v.co).y for o in objs for v in o.data.vertices)
    if not ys:
        raise RuntimeError("mesh has no vertices")
    span, total = hi.y - lo.y, len(ys)
    edges = [ys[min(total - 1, int(round(total * i / n)))] for i in range(n + 1)]
    edges[0], edges[-1] = lo.y, hi.y           # reach the true ends
    # quantiles are ascending low -> high; the rig walks head -> tail, so it
    # only matches when the head is the LOW end
    if not head_low:
        edges.reverse()

    # The root takes `head_hold` of the span outright, and the remaining n-1
    # bones re-split only the rest. Done after the rig order is settled, so the
    # head is always edges[0] whichever end it lies on. Without this, a mesh
    # whose vertices pile up at the head gives the root barely any LENGTH -
    # 1/n of the vertices covers a few percent of the body - and the head ends
    # up on an animated bone and visibly moves.
    if head_hold and n > 1:
        sign = 1.0 if head_low else -1.0
        hold = abs(span) * min(0.45, max(0.0, head_hold))
        first = edges[0] + sign * hold
        rest = sorted((y for y in ys if (y - first) * sign >= 0),
                      reverse=not head_low)
        if len(rest) >= n - 1:
            m = len(rest)
            edges = [edges[0], first] + [
                rest[min(m - 1, int(round(m * i / (n - 1))))] for i in range(1, n)
            ]
    # quantiles can repeat on a coarse mesh; nudge so no bone has zero length
    floor = abs(span) / (n * 50.0)
    sign = 1.0 if head_low else -1.0
    for i in range(1, len(edges)):
        if abs(edges[i] - edges[i - 1]) < floor:
            # walk away from the head, whichever way the head lies
            edges[i] = edges[i - 1] + sign * floor
    return edges


def build_rig(name, objs, cfg):
    """Armature with one root at the head and a chain running to the tail."""
    lo, hi = _bounds(objs)
    span = hi.y - lo.y
    cx, cz = (lo.x + hi.x) / 2.0, (lo.z + hi.z) / 2.0
    head_low = _head_is_low_y(objs, lo, hi, cfg.get("head"))
    edges = _bone_edges(objs, lo, hi, cfg["bones"], head_low,
                        cfg.get("head_hold", 0.0))

    arm_data = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name, arm_data)
    bpy.context.scene.collection.objects.link(arm)
    # check_ends reads this back to know which end it must find still
    arm_data["head_low"] = head_low

    with bpy.context.temp_override(**_override()):
        bpy.ops.object.select_all(action="DESELECT")
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        eb = arm_data.edit_bones
        prev = None
        for i in range(cfg["bones"]):
            b = eb.new(f"spine_{i:02d}")
            b.head = (cx, edges[i], cz)
            b.tail = (cx, edges[i + 1], cz)
            b.roll = 0.0
            if prev is not None:
                b.parent = prev
                b.use_connect = True
            prev = b
        if cfg.get("fins"):
            anchor = eb["spine_02"] if cfg["bones"] > 2 else eb["spine_00"]
            fin_y = edges[2] if cfg["bones"] > 2 else edges[0]
            for side, sx in (("l", -1.0), ("r", 1.0)):
                fb = eb.new(f"fin_{side}")
                fb.head = (cx + sx * (hi.x - lo.x) * 0.35, fin_y, cz)
                fb.tail = (cx + sx * ((hi.x - lo.x) * 0.35 + span * 0.15),
                           fin_y + (edges[3] - edges[2] if cfg["bones"] > 3 else span * 0.1),
                           cz)
                fb.roll = 0.0
                fb.parent = anchor
                fb.use_connect = False
        # bname, not name - `name` is this function's own prop-name argument and
        # is still used by the log line at the end
        for bname, idx, head, tail in _limb_specs(cfg, lo, hi, edges):
            lb = eb.new(bname)
            lb.head = head
            lb.tail = tail
            lb.roll = 0.0
            lb.parent = eb[f"spine_{idx:02d}"]
            lb.use_connect = False
        spec = _bell_spec(lo, hi, edges, cfg)
        if spec:
            bname, idx, head, tail = spec
            bb = eb.new(bname)
            bb.head = head
            bb.tail = tail
            bb.roll = 0.0
            bb.parent = eb[f"spine_{idx:02d}"]
            bb.use_connect = False
        mouth = None
        if cfg.get("jaw"):
            mouth = _mouth_cut(objs, lo, hi, head_low)
            if mouth is None:
                print("    jaw: no mouth line found - skipping lower jaw")
            else:
                y0, z0, y1, z1 = mouth
                jb = eb.new("jaw")
                jb.head = (cx, y1, z1)
                jb.tail = (cx, y0, z0)
                jb.roll = 0.0
                jb.parent = eb["spine_00"]
                jb.use_connect = False
                # remember the hinge so skin() can split jaw verts from spine verts
                arm_data["jaw_hinge"] = list(mouth)
                print(f"    jaw hinge: y {y1:.2f} z {z1:.2f} -> tip y {y0:.2f} z {z0:.2f}")
        bpy.ops.object.mode_set(mode="OBJECT")

    roots = [b.name for b in arm_data.bones if b.parent is None]
    if roots != ["spine_00"]:
        raise RuntimeError(f"expected one root (spine_00), got {roots}")
    tag = arm_data.bones["spine_00"].bone_properties
    tag.flags.clear()
    for n in ("RotX", "RotY", "RotZ", "TransX", "TransY", "TransZ"):
        tag.flags.add().name = n
    print(f"    rig {name}: {len(arm_data.bones)} bones | span {span:.2f} "
          f"| head at {'low' if head_low else 'high'} Y | bone0 tag {tag.get_tag()}")
    print("    bone spans: " + ", ".join(
        f"{arm_data.bones[f'spine_{i:02d}'].length:.2f}" for i in range(cfg["bones"])))
    return arm


# ------------------------------------------------------------------ skinning --
def _bell_spec(lo, hi, edges, cfg):
    """(name, parent spine index, head, tail) for a vertical bone up the axis.

    A dome-shaped body - a jellyfish bell - cannot be driven by the horizontal
    spine chain: that models it as a sausage lying across the top, so a pulse
    reads as a sideways shear. A bone standing up the axis lets the bell
    contract and relax the way a real one does.

    `bell_z` is where the bone starts, as a fraction of the Z span from the
    bottom (0.6 on the kingjellyfish drops it at the skirt, where the dome
    begins). `bell_len` is how far up it reaches, same fraction, so 0.4 covers
    the whole bell. Returns None when `bell` is off, which is the default.
    """
    if not cfg.get("bell"):
        return None
    span = hi.y - lo.y
    zspan = hi.z - lo.z
    cx, cy = (lo.x + hi.x) / 2.0, (lo.y + hi.y) / 2.0
    z0 = cfg.get("bell_z", 0.6)
    length = cfg.get("bell_len", 0.4)
    head = Vector((cx, cy, lo.z + zspan * z0))
    tail = Vector((cx, cy, lo.z + zspan * (z0 + length)))
    # anchored to the nearest spine so it still rides the body wave
    idx = min(range(max(1, len(edges) - 1)),
              key=lambda k: abs(edges[k] - cy))
    del span
    return ("bell", idx, head, tail)


def _limb_specs(cfg, lo, hi, edges):
    """(name, parent spine index, head, tail) for each mirrored limb bone.

    Pairs are spread along the body from `limb_y` to 0.8 of the span, so
    `limbs 2` puts pair 0 at limb_y and pair 1 further back. Each pair is
    anchored to the nearest spine bone, which is what makes the limb ride the
    body wave instead of tearing away from it.

    `limb_z` is where the bone HEAD sits, as a fraction of the Z span measured
    from the bottom. It defaults to 0.5 (the middle), which is right for a fish
    lying along Y - but a hanging limb has to be attached BELOW the body it
    belongs to. With the head at mid-height the bone starts up inside the belly
    and its weights bleed into it, so the part that should not move gets dragged
    along. For a jellyfish the tentacles hang from the skirt, so the head wants
    to be up near the yoke: ~0.6, with `limb_drop` carrying the tail down through
    the tentacle mass. Bone LENGTH does not matter for weighting, because
    skinning uses distance to the bone SEGMENT, not to the head point.
    """
    n = int(cfg.get("limbs", 0))
    if n <= 0:
        return []
    span = hi.y - lo.y
    zspan = hi.z - lo.z
    cx = (lo.x + hi.x) / 2.0
    half = max(1e-6, (hi.x - lo.x) / 2.0)
    spread = cfg.get("limb_spread", 0.5)
    drop = cfg.get("limb_drop", 0.4)
    y0 = cfg.get("limb_y", 0.5)
    z0 = cfg.get("limb_z", 0.5)
    nb = max(1, len(edges) - 1)

    # limb_drop is a fraction of the VERTICAL extent, not of the Y span. A fish
    # is long and shallow so the two are similar, but a jellyfish spans 7.1 in Y
    # and 7.9 in Z while its tentacles only hang through the lower 2.4 - scaling
    # the drop by the Y span kept the tail up in the bell instead of down among
    # the tentacles.
    drop_dist = zspan * drop

    out = []
    for i in range(n):
        frac = y0 if n == 1 else y0 + (0.8 - y0) * i / (n - 1)
        y = lo.y + span * frac
        idx = min(range(nb), key=lambda k: abs(edges[k] - y))
        zhead = lo.z + zspan * z0
        for side, sx in (("l", -1.0), ("r", 1.0)):
            x = cx + sx * half * spread
            out.append((f"limb_{i}_{side}", idx,
                        Vector((x, y, zhead)),
                        Vector((x, y, zhead - drop_dist))))
    return out


def _dist_to_segment(p, a, b):
    ab = b - a
    denom = ab.length_squared
    t = 0.0 if denom < 1e-12 else max(0.0, min(1.0, (p - a).dot(ab) / denom))
    return (p - (a + ab * t)).length


def _below_mouth_line(p, mouth):
    """Is this vertex under the jaw line, i.e. part of the lower jaw?

    The line runs (y1,z1) joint -> (y0,z0) snout tip. Only the front section is
    eligible; past the joint the same test would carve open the belly.
    """
    y0, z0, y1, z1 = mouth
    lo_y, hi_y = min(y0, y1), max(y0, y1)
    if not (lo_y <= p.y <= hi_y):
        return False
    t = 0.0 if abs(y1 - y0) < 1e-9 else (p.y - y0) / (y1 - y0)
    return p.z < z0 + (z1 - z0) * t


def skin(mesh_obj, arm, cfg):
    """Weight every vertex against every bone, normalised by inverse distance.

    Heat weighting (parent_set ARMATURE_AUTO) fails outright on messy low-poly
    meshes and needs an operator + GUI context. Distance weighting is
    deterministic and cannot fail.

    Weighting to only the N nearest bones tears the mesh: two neighbouring
    vertices can pick disjoint bone pairs, so a bend pulls them apart and the
    surface reads as squashed and creased. Taking every bone instead guarantees
    neighbours share almost all of their influence, which is what keeps a bend
    smooth. `weight_floor` sets how soft the falloff is, in world units - larger
    blends across more of the body, smaller approaches rigid binding.

    The result is capped to MAX_INFLUENCES per vertex and renormalised. GTA's
    format holds only 4 blend weights, and a vertex with more influences than
    that exports with part of its weight missing, so it sits near its rest pose
    and the prop looks frozen.

    Fin bones are ordinary candidates. They are parented to a spine bone but
    pitched independently by `animate`, so any fin vertex weighted to the spine
    is dragged along instead of flapping.

    The lower jaw is the exception: distance weighting would hand its vertices
    to the nearest spine bone and the "jaw" would never move. Vertices under the
    mouth line are lifted off the spine and given to `jaw` alone.
    """
    spine = [b for b in arm.data.bones if b.name.startswith("spine_")]
    has_jaw = "jaw" in arm.data.bones
    mouth = (arm.data["jaw_hinge"] if has_jaw and "jaw_hinge" in arm.data else None)
    groups = spine + [b for b in arm.data.bones if b.name.startswith("fin_")]
    groups += [b for b in arm.data.bones if b.name.startswith("limb_")]
    groups += [b for b in arm.data.bones if b.name == "bell"]
    if has_jaw:
        groups.append(arm.data.bones["jaw"])
    bounds = [(b.head_local, b.tail_local) for b in groups]

    for g in list(mesh_obj.vertex_groups):
        mesh_obj.vertex_groups.remove(g)
    for b in groups:
        mesh_obj.vertex_groups.new(name=b.name)

    floor = cfg.get("weight_floor", 0.15)
    mw = mesh_obj.matrix_world
    jaw_verts = 0
    over_cap = 0
    for v in mesh_obj.data.vertices:
        p = mw @ v.co
        if mouth and _below_mouth_line(p, mouth):
            mesh_obj.vertex_groups["jaw"].add([v.index], 1.0, "REPLACE")
            jaw_verts += 1
            continue
        w = [1.0 / (_dist_to_segment(p, a, b) + floor) ** 2 for a, b in bounds]
        # GTA's vertex format carries only 4 blend weights. Handing it more than
        # that loses the surplus WITHOUT renormalising, so the vertex is left
        # under-driven and the whole mesh sits near its rest pose - the prop
        # spawns, the clip is valid, and nothing visibly moves. Keep the 4
        # strongest influences and renormalise so the weights still sum to 1.
        if len(w) > MAX_INFLUENCES:
            top = sorted(range(len(w)), key=lambda i: w[i], reverse=True)[:MAX_INFLUENCES]
            keep = set(top)
            w = [x if i in keep else 0.0 for i, x in enumerate(w)]
            over_cap += 1
        total = sum(w)
        if total <= 0.0:
            continue
        for i, x in enumerate(w):
            if x / total > 1e-4:
                mesh_obj.vertex_groups[groups[i].name].add(
                    [v.index], x / total, "REPLACE")
    if over_cap:
        print(f"    skin: {over_cap}/{len(mesh_obj.data.vertices)} verts had "
              f">{MAX_INFLUENCES} influences, capped to {MAX_INFLUENCES}")
    if has_jaw:
        print(f"    jaw weights: {jaw_verts}/{len(mesh_obj.data.vertices)} verts "
              f"({100.0 * jaw_verts / max(1, len(mesh_obj.data.vertices)):.1f}%)")

    mesh_obj.parent = arm
    mesh_obj.matrix_parent_inverse = arm.matrix_world.inverted()
    for mod in list(mesh_obj.modifiers):
        if mod.type == "ARMATURE":
            mesh_obj.modifiers.remove(mod)
    mod = mesh_obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm


# ----------------------------------------------------------------- animation --
def _local_axis(bone, world_axis):
    """The bone-local direction that points along `world_axis` in the rest pose.

    A bone points along its own Y, so a world-Z yaw is not simply "rotation_euler.z"
    - it depends on the bone's roll. Convert instead of guessing.
    """
    m = bone.matrix_local.to_3x3()
    return (m.inverted() @ Vector(world_axis)).normalized()


def _fcurves(action):
    """Blender 5 actions are layered - there is no action.fcurves."""
    for layer in action.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                for fc in cb.fcurves:
                    yield fc


def _bite_phase(f, frame_end, cycles):
    """0 while the mouth is shut, 1 at the peak of each gape.

    A jaw that follows a plain sine never quite shuts - mid-cycle the mouth hangs
    open while the fish is just cruising. Drive it from a positive sine lobe so
    the jaw snaps fully closed between bites.

    Squared, because `max(0, sin)` leaves a corner at every zero crossing: the
    jaw reaches the shut position and reverses instantly, which reads as a snap
    rather than a bite. Squaring makes the derivative vanish there, so the gape
    eases open and closed.
    """
    lobe = max(0.0, math.sin(2.0 * math.pi * cycles * f / frame_end))
    return lobe * lobe


def _phase_weights(count, amp, ramp):
    """Per-bone amplitudes: `amp * (i/n) ** ramp`, rescaled so the number of
    bones does not change the visible amount of bend.

    Rotation accumulates down a bone chain, so the total swing depends on how
    long the chain is. Without this, switching `bones` would silently change the
    tail amplitude and every `bones` value would need its own `amp`.
    """
    raw = [(i / count) ** ramp for i in range(1, count + 1)]
    return [amp * w / (sum(raw) / count) for w in raw]


def animate(arm, cfg):
    """A travelling S-wave: only rotation, keyed on every integer frame."""
    frame_end, fps = cfg["frame_end"], cfg["fps"]
    sc = bpy.context.scene
    sc.render.fps = fps
    sc.render.fps_base = 1.0
    sc.frame_start = 0
    sc.frame_end = frame_end

    spine = sorted((b for b in arm.data.bones if b.name.startswith("spine_")),
                   key=lambda b: b.name)
    moving = spine[1:]                     # spine_00 stays static: head locked
    amp, cycles, wave = cfg["amp"], cfg["cycles"], cfg.get("wave", 0.75)
    ramp = cfg.get("ramp", 1.5)
    fin_amp = cfg.get("fin_amp", 0.35)
    fin_cycles = cfg.get("fin_cycles", cycles)

    arm.animation_data_create()
    action = bpy.data.actions.new(f"{arm.name}_swim")
    arm.animation_data.action = action

    def key(bone_name, quat_at):
        pb = arm.pose.bones[bone_name]
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = quat_at(0)
        for f in range(frame_end + 1):
            pb.rotation_quaternion = quat_at(f)
            pb.keyframe_insert("rotation_quaternion", frame=f)

    amps = _phase_weights(len(moving), amp, ramp)
    for i, (bone, a) in enumerate(zip(moving, amps), start=1):
        axis = _local_axis(bone, (0.0, 0.0, 1.0))
        # spatial phase travels with `wave`, temporal phase with `cycles`
        phase = -2.0 * math.pi * wave * i / len(moving)
        key(bone.name, lambda f, a=a, ph=phase, ax=axis:
            Quaternion(ax, a * math.sin(2.0 * math.pi * cycles * f / frame_end + ph)))

    if cfg.get("fins"):
        axis_l = _local_axis(arm.data.bones["fin_l"], (1.0, 0.0, 0.0))
        axis_r = _local_axis(arm.data.bones["fin_r"], (1.0, 0.0, 0.0))
        # quarter-period behind the body wave, so the fin is not at full spread
        # exactly when the body reaches its own extreme
        fin_ph = -math.pi / 2.0
        key("fin_l", lambda f, ax=axis_l:
            Quaternion(ax, fin_amp * math.sin(
                2.0 * math.pi * fin_cycles * f / frame_end + fin_ph)))
        key("fin_r", lambda f, ax=axis_r:
            Quaternion(ax, fin_amp * math.sin(
                2.0 * math.pi * fin_cycles * f / frame_end + fin_ph)))

    limb_bones = [b for b in arm.data.bones if b.name.startswith("limb_")]
    if limb_bones:
        # swing each limb outward about its own local Y, so it travels through
        # the water instead of being dragged rigidly by the spine
        limb_amp = cfg.get("limb_amp", 0.45)
        limb_cycles = cfg.get("limb_cycles", 1)
        for b in limb_bones:
            # same axis formula on both sides, like fins: the bones are mirrored,
            # so their local axes differ and the two limbs sweep symmetrically
            axis = _local_axis(arm.data.bones[b.name], (0.0, 1.0, 0.0))
            key(b.name, lambda f, ax=axis:
                Quaternion(ax, limb_amp * math.sin(
                    2.0 * math.pi * limb_cycles * f / frame_end)))
        print(f"    limbs: {len(limb_bones)} bones, {limb_amp} rad, "
              f"{limb_cycles} beat(s) per clip")

    if "bell" in arm.data.bones:
        # a slow pulse about the bell's own X, on its own beat count so it does
        # not lock step with the tentacles
        bell_amp = cfg.get("bell_amp", 0.12)
        bell_cycles = cfg.get("bell_cycles", 1)
        axis = _local_axis(arm.data.bones["bell"], (1.0, 0.0, 0.0))
        key("bell", lambda f, ax=axis:
            Quaternion(ax, bell_amp * math.sin(
                2.0 * math.pi * bell_cycles * f / frame_end)))
        print(f"    bell: {bell_amp} rad, {bell_cycles} pulse(s) per clip")

    if "jaw" in arm.data.bones:
        # pitch the jaw down about the bone's local X, which is the hinge line
        axis = _local_axis(arm.data.bones["jaw"], (1.0, 0.0, 0.0))
        jaw_amp = cfg.get("jaw_amp", 0.42)
        bites = cfg.get("bites", cycles)
        key("jaw", lambda f, ax=axis:
            Quaternion(ax, jaw_amp * _bite_phase(f, frame_end, bites)))
        print(f"    jaw: {bites} bite(s) per clip, max {jaw_amp} rad "
              f"({math.degrees(jaw_amp):.0f} deg)")

    curves = list(_fcurves(action))
    for fc in curves:
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"
        fc.update()

    counts = sorted({len(fc.keyframe_points) for fc in curves})
    if counts != [frame_end + 1]:
        raise RuntimeError(f"non-uniform key counts {counts}, want [{frame_end + 1}]")
    print(f"    action {action.name}: {len(curves)} curves x {counts[0]} keys "
          f"| {cycles} beats, {wave} wavelengths @ {amp} rad, ramp {ramp}")
    print("    peak per bone (deg): " + ", ".join(
        f"{b.name}={math.degrees(a):.1f}" for b, a in zip(moving, amps)))
    return action, frame_end


# --------------------------------------------------------------------- entry --
def build_one(cfg, mesh_objs, name=None):
    """Rig + skin + animate one prop. Returns the armature, which IS the drawable."""
    name = name or (mesh_objs[0].name[:-len(".model")]
                    if mesh_objs[0].name.endswith(".model") else mesh_objs[0].name)
    # a batch entry's own keys win over the shared config. build_prop stamps them
    # onto the mesh as `fivem_<key>`; this was plumbed through but never read, so
    # every per-prop override silently did nothing until now.
    per = {k: mesh_objs[0][f"fivem_{k}"] for k in PER_PROP
           if f"fivem_{k}" in mesh_objs[0]}
    if per:
        cfg = {**cfg, **per}
        print(f"[rig] {name}: per-prop overrides {sorted(per)}")
    print(f"[rig] {name}: {len(mesh_objs)} mesh(es)")
    arm = build_rig(name, mesh_objs, cfg)
    for mesh in mesh_objs:
        skin(mesh, arm, cfg)
    animate(arm, cfg)
    check_ends(arm, mesh_objs)
    for mesh in mesh_objs:
        check_skin(arm, mesh)
    return arm


def check_skin(arm, mesh_obj, frac=0.15):
    """Flag mesh that bends so hard it reads as squashed.

    Each vertex is compared against its edge neighbours: if a vertex's mean
    edge length collapses to a fraction of its rest length, that patch is
    pinched. Some compression is unavoidable and correct - the inside of any
    bend must shorten, and a strong tail sweep legitimately squashes the inner
    tail edge. So the bar is a share of vertices, not any single one.

    Fixes, in order: raise `weight_floor` (smoother falloff), lower `amp` or
    `wave` (less bend), or give the affected part its own bone so it stops
    following the spine.
    """
    action = arm.animation_data.action
    frame_end = int(round(action.frame_range[1]))
    if frame_end < 2:
        return
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    n = len(mesh_obj.data.vertices)
    nbr = [[] for _ in range(n)]
    for e in mesh_obj.data.edges:
        a, b = e.vertices
        nbr[a].append(b)
        nbr[b].append(a)

    fin = set()
    for g in mesh_obj.vertex_groups:
        if g.name.startswith("fin_"):
            for v in mesh_obj.data.vertices:
                for x in v.groups:
                    if x.group == g.index and x.weight > 0.3:
                        fin.add(v.index)

    def snap(frame):
        sc.frame_set(frame)
        ev = mesh_obj.evaluated_get(dg)
        m = ev.to_mesh()
        pts = [mesh_obj.matrix_world @ v.co.copy() for v in m.vertices]
        ev.to_mesh_clear()
        return pts

    rest = snap(0)
    rest_r = [sum((rest[i] - rest[j]).length for j in nbr[i]) / len(nbr[i])
              if nbr[i] else 0.0 for i in range(n)]

    worst, worst_frame, at_fin = 0, 0, 0
    for f in range(1, frame_end + 1, 2):
        cur = snap(f)
        bad = []
        for i in range(n):
            if rest_r[i] <= 1e-6:
                continue
            c = sum((cur[i] - cur[j]).length for j in nbr[i]) / len(nbr[i])
            if c / rest_r[i] < 0.85:
                bad.append(i)
        if len(bad) > worst:
            worst, worst_frame, at_fin = len(bad), f, sum(1 for i in bad if i in fin)

    sc.frame_set(0)
    pct = 100.0 * worst / max(1, n)
    print(f"    skin: {worst}/{n} verts ({pct:.1f}%) compress >15% at f{worst_frame}"
          f" | {at_fin} on fins")
    if pct > 12.0:
        print("    WARNING: much of the mesh pinches on the bend. Raise"
              " weight_floor, lower amp, or give that part its own bone.")


def check_ends(arm, mesh_objs, frac=0.2):
    """Fail loudly when the wrong end of the prop is the one moving.

    The whole point of the rig is a still head and a waving tail. A reversed
    head detection produces a rig that looks fine in the outliner and exports
    cleanly - the only symptom is the prop waving its face in game. Measure it
    here instead: sample the mesh at frame 0 and at the largest wave extreme,
    average displacement over the vertices in each end band, and compare.

    `frac` is the share of the Y span counted as each end. Reports but does not
    raise when the head moves more - a legitimately swimming prop can carry some
    head motion, and refusing to build would be worse than a loud warning.
    """
    action = arm.animation_data.action
    frame_end = int(round(action.frame_range[1]))
    if frame_end < 2:
        return
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()

    def snap(frame):
        sc.frame_set(frame)
        out = []
        for mesh in mesh_objs:
            ev = mesh.evaluated_get(dg)
            m = ev.to_mesh()
            out += [mesh.matrix_world @ v.co.copy() for v in m.vertices]
            ev.to_mesh_clear()
        return out

    a0 = snap(0)
    if not a0:
        return
    lo_y = min(p.y for p in a0)
    hi_y = max(p.y for p in a0)
    span = hi_y - lo_y
    head_y = min(p.y for p in a0) if arm.data["head_low"] else max(p.y for p in a0)

    def mean_move(frame):
        pts = snap(frame)
        near = [i for i, p in enumerate(a0) if abs(p.y - head_y) <= span * frac]
        if not near:
            return 0.0, 0.0
        head = sum((pts[i] - a0[i]).length for i in near) / len(near)
        far = [i for i, p in enumerate(a0) if abs(p.y - head_y) > span * frac]
        tail = (sum((pts[i] - a0[i]).length for i in far) / len(far)) if far else 0.0
        return head, tail

    best = max((mean_move(f) for f in range(1, frame_end + 1)), key=lambda t: t[1])
    head_m, tail_m = best
    print(f"    end motion: head {head_m:.4f} vs tail {tail_m:.4f} "
          f"({100 * head_m / max(tail_m, 1e-9):.0f}% of tail)")
    if head_m > tail_m:
        want = "high" if arm.data["head_low"] else "low"
        print("    WARNING: the HEAD moves more than the tail - the rig is reversed.")
        print(f'    Fix: set "head": "{want}" in _build.json and rebuild.')
    sc.frame_set(0)


def _load_config():
    import json
    raw = os.environ.get("FIVEM_PROP_JSON")
    if not raw and bpy.data.filepath:
        raw = os.path.join(os.path.dirname(bpy.data.filepath), "_build.json")
    cfg = dict(DEFAULTS)
    if raw and os.path.isfile(raw):
        with open(raw, encoding="utf-8") as fh:
            cfg.update(json.load(fh))
    return cfg


if __name__ == "__main__":
    cfg = _load_config()
    target = bpy.data.objects[cfg["batch"][0]["mesh"]]
    build_one(cfg, [target])
