"""Build a PED clip dictionary (.ycd) from an IK control rig, inside Blender.

Props and peds are different exports. A prop ships YDR + YTYP + YCD; a ped ships
ONLY the animation, because the ped model already exists in GTA. So this script
does the one thing build_prop.py does not: it bakes an IK control rig down onto
a stock GTAV skeleton and writes a multi-clip `.ycd`.

Why the bake exists
-------------------
The animation lives on a control rig (`CTRL_*`) with IK constraints. GTA has no
IK, no constraints, no helpers - it plays raw bone rotations. Exporting the rig
directly ships `CTRL_L_Calf` tracks for a skeleton whose bones are called
`SKEL_L_Calf`: nothing plays.

Every `MCH_SKEL_<name>` bone in such a rig is the actual skeleton bone driven by
its CTRL bone, and its rest pose is bit-identical to the ped's `<name>` bone (the
build checks this before baking). So a COPY_TRANSFORMS from `MCH_SKEL_X` onto
`X` is exact, and baking that with visual keying turns the IK result into plain
per-bone rotation keys GTA understands.

Run inside Blender (BlenderMCP or `blender -b file.blend -P build_ped.py`).
Config comes from `_ped.json` beside the blend, or $FIVEM_PED_JSON:

    {
      "ped": "mp_m_freemode_01",
      "rig": "CTRL_CSGO_BombRig",
      "dict": "c4_anim@rush",                  // clip dictionary name
      "clips": ["plant_c4", "defuse_loop"],    // action on the rig -> clip name
      "out": "export",
      "fps": 30
    }

The `.ycd` is written as XML (Sollumz cannot write binary) and must be converted:

    python ycd_to_binary.py export/c4_anim@rush.ycd.xml
"""
import bpy
import json
import os
import sys

MCH_PREFIX = "MCH_SKEL_"
# Sollumz's own workaround: the game computes thigh-roll rotation at runtime from
# the .yed expression, which we cannot ship, so copy the thigh rotation instead
# or the legs collapse during playback.
THIGH_ROLL = (("RB_L_ThighRoll", "SKEL_L_Thigh"), ("RB_R_ThighRoll", "SKEL_R_Thigh"))


def _override():
    win = bpy.context.window_manager.windows
    if win:
        base = dict(window=win[0], scene=bpy.context.scene,
                    view_layer=bpy.context.view_layer)
        area = next((a for a in win[0].screen.areas if a.type == "VIEW_3D"), None)
        if area:
            base["area"] = area
        return base
    return dict(scene=bpy.context.scene, view_layer=bpy.context.view_layer)


def _cfg():
    raw = os.environ.get("FIVEM_PED_JSON")
    if not raw:
        blend = bpy.data.filepath
        if blend:
            raw = os.path.join(os.path.dirname(blend), "_ped.json")
    if not raw or not os.path.isfile(raw):
        raise RuntimeError("no config: write _ped.json beside the blend, or set FIVEM_PED_JSON")
    with open(raw, encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg.setdefault("fps", 30)
    cfg.setdefault("out", "export")
    base = os.path.dirname(os.path.abspath(bpy.data.filepath))
    cfg["out"] = cfg["out"] if os.path.isabs(cfg["out"]) else os.path.join(base, cfg["out"])
    for key in ("ped", "rig", "dict", "clips"):
        if not cfg.get(key):
            raise RuntimeError(f"config needs '{key}'")
    return cfg


def skeleton_map(ped, rig):
    """ped bone name -> rig MCH bone name, verifying the rest poses agree.

    The rig names its solver bones `MCH_SKEL_<bone>` while the ped skeleton calls
    them `SKEL_<bone>` (a ped's `MCH_SKEL_Pelvis` drives `SKEL_Pelvis`), so the
    prefix swap is what pairs them, not a straight concatenation.
    """
    pairs, drift = {}, []
    for mch in rig.data.bones:
        if not mch.name.startswith(MCH_PREFIX):
            continue
        b = ped.data.bones.get("SKEL_" + mch.name[len(MCH_PREFIX):])
        if b is None:
            continue
        delta = (b.head_local - mch.head_local).length
        if delta > 1e-4:
            drift.append((b.name, round(delta, 5)))
            continue
        pairs[b.name] = mch.name
    if drift:
        raise RuntimeError(f"rig rest pose drifted from the ped skeleton: {drift[:5]}")
    if not pairs:
        raise RuntimeError(f"no {MCH_PREFIX}* bones in {rig.name} match {ped.name}'s skeleton")
    return pairs


def link(ped, rig, pairs):
    """Drive every ped bone from its MCH bone so a visual-key bake can read it."""
    made = []
    for ped_bone, mch_bone in pairs.items():
        c = ped.pose.bones[ped_bone].constraints.new("COPY_TRANSFORMS")
        c.target, c.subtarget = rig, mch_bone
        made.append(c)
    for roll, thigh in THIGH_ROLL:
        if roll in ped.pose.bones and thigh in ped.pose.bones:
            c = ped.pose.bones[roll].constraints.new("COPY_ROTATION")
            c.target, c.subtarget = ped, thigh
            made.append(c)
    return made


def bake_clip(ped, rig, action, pairs, fps):
    """Bake one rig action onto the ped skeleton and return the new action."""
    if ped.animation_data is None:
        ped.animation_data_create()
    rig.animation_data.action = action
    start, end = (int(round(x)) for x in action.frame_range)

    bpy.context.scene.render.fps = fps
    bpy.context.scene.render.fps_base = 1.0
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = start, end

    made = link(ped, rig, pairs)
    try:
        with bpy.context.temp_override(**_override()):
            bpy.context.view_layer.objects.active = ped
            for o in bpy.context.selected_objects:
                o.select_set(False)
            ped.select_set(True)
            bpy.ops.object.mode_set(mode="POSE")
            wanted = set(pairs) | {r for r, _ in THIGH_ROLL}
            for pb in ped.pose.bones:
                pb.select = pb.name in wanted
            bpy.ops.nla.bake(frame_start=start, frame_end=end, step=1,
                             only_selected=True, visual_keying=True,
                             clear_constraints=True, clear_parents=False,
                             use_current_action=False, bake_types={"POSE"})
            bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        # clear_constraints normally took them, but a failed bake must not leave
        # the ped bound to the rig for the next clip
        for pb in ped.pose.bones:
            for c in list(pb.constraints):
                if c.target == rig or (c.type == "COPY_ROTATION" and c.target == ped):
                    pb.constraints.remove(c)

    baked = ped.animation_data.action
    if baked is None:
        raise RuntimeError(f"{action.name}: bake produced no action")
    # the rig action keeps its name; the baked one gets the clip name in main()
    baked.name = f"baked_{action.name}"
    baked.use_fake_user = True
    rig.animation_data.action = None
    return baked, start, end


def trim(action):
    """Drop scale channels (CodeWalker crashes) and keep quaternions only."""
    for lb in action.layers:
        for st in lb.strips:
            for slot in action.slots:
                cb = st.channelbag(slot)
                if cb is None:
                    continue
                for fc in list(cb.fcurves):
                    if fc.data_path.endswith(".scale"):
                        cb.fcurves.remove(fc)
    return action


def report_positions(name, action):
    """Pose-bone location is parent-relative bone space: rest is (0,0,0).

    GTA peds are animated with rotation only; a large position track means the
    bake captured a rest offset instead of motion, and the ped will drift.
    """
    worst = (0.0, None)
    for lb in action.layers:
        for st in lb.strips:
            for sl in action.slots:
                cb = st.channelbag(sl)
                if cb is None:
                    continue
                for fc in cb.fcurves:
                    if not fc.data_path.endswith(".location"):
                        continue
                    bone = fc.data_path.split('"')[1]
                    dev = max(abs(k.co[1]) for k in fc.keyframe_points)
                    if dev > worst[0]:
                        worst = (dev, bone)
    print(f"[pos] {name}: max |bone location| = {worst[0]:.5f} m"
          + (f" on {worst[1]}" if worst[1] else ""))
    if worst[0] > 0.5:
        print(f"[pos] WARNING: {worst[1]} moves {worst[0]:.2f} m - check the bake")


def clip_dictionary(cfg, ped, baked):
    """One dictionary holding one clip + one animation per baked action."""
    from bl_ext.user_default.sollumz.sollumz_properties import SollumType
    from bl_ext.user_default.sollumz.ycd.ycdimport import create_anim_obj

    for o in [o for o in bpy.data.objects
              if o.sollum_type in (SollumType.CLIP_DICTIONARY, SollumType.ANIMATIONS,
                                   SollumType.CLIPS, SollumType.ANIMATION, SollumType.CLIP)]:
        bpy.data.objects.remove(o, do_unlink=True)

    root = create_anim_obj(SollumType.CLIP_DICTIONARY)
    root.name = cfg["dict"]
    anims = create_anim_obj(SollumType.ANIMATIONS)
    anims.parent = root
    clips = create_anim_obj(SollumType.CLIPS)
    clips.parent = root

    for name, action, start, end in baked:
        anim = create_anim_obj(SollumType.ANIMATION)
        anim.name = f"{name}_anim"
        anim.parent = anims
        ap = anim.animation_properties
        ap.hash = name
        # target before action: Sollumz retargets on target change, and with an
        # action already set that retarget asserts on a missing bone map
        ap.target_id_type = "ARMATURE"
        ap.target_id = ped.data
        ap.action = action

        clip = create_anim_obj(SollumType.CLIP)
        clip.name = f"{name}_clip"
        clip.parent = clips
        cp = clip.clip_properties
        cp.hash = name
        cp.name = name
        cp.duration = (end - start) / float(cfg["fps"])
        ca = cp.animations.add()
        ca.animation = anim
        ca.start_frame = float(start)
        ca.end_frame = float(end)
        print(f"[clip] {name}: frames {start}..{end} duration {cp.duration:.4f}s")

    from bl_ext.user_default.sollumz.tools.animationhelper import get_target_from_id
    for anim in anims.children:
        if get_target_from_id(anim.animation_properties.target_id) is None:
            raise RuntimeError("target_id does not resolve to the ped armature")
    return root


def neutralise_root(xml_path):
    """Force the skeleton root's rotation track to identity.

    Sollumz's clip writer converts a pose-bone quaternion to bone space with
    `quat.rotate(rest_rel_matrix)`, which is right for every bone EXCEPT the
    root: a GTAV skeleton's `SKEL_ROOT` rest is diag(-1,-1,1) (the ped fronts
    -Y), so a perfectly still root exports as a 180 deg Z rotation. GTA applies
    that to the ped's heading and the player snaps around on every emote.

    Toolchain-made ped clips (and Sollumz's own import, round-tripped back out)
    ship the root as identity. Mover/heading motion is not something an emote
    should own anyway - TaskPlayAnim deliberately keeps the ped's heading - so
    this rewrites the root's rotation channel to identity and leaves every
    other bone untouched.
    """
    text = open(xml_path, encoding="utf-8").read()
    return _rewrite_root_channels(xml_path, text)


def _rewrite_root_channels(xml_path, text):
    """Rebuild the file with (bone 0, track 1) channels set to identity."""
    import xml.etree.ElementTree as ET

    tree = ET.parse(xml_path).getroot()
    changed = 0
    for anim in tree.findall("Animations/Item"):
        ids_el, seqs_el = anim.find("BoneIds"), anim.find("Sequences")
        if ids_el is None or seqs_el is None:
            continue
        pairs = [(int(i.find("BoneId").get("value")), int(i.find("Track").get("value")))
                 for i in ids_el.findall("Item")]
        datas = []
        for seq in seqs_el.findall("Item"):
            datas.extend(list(seq.find("SequenceData")))
        for idx, (bid, track) in enumerate(pairs):
            if bid != 0 or track != 1 or idx >= len(datas):
                continue
            channels = datas[idx].find("Channels")
            if channels is None:
                continue
            for item in list(channels):
                channels.remove(item)
            item = ET.SubElement(channels, "Item")
            ET.SubElement(item, "Type").set("value", "StaticQuaternion")
            ET.SubElement(item, "Value", {"x": "0.0", "y": "0.0", "z": "0.0", "w": "1.0"})
            changed += 1

    if changed:
        ET.ElementTree(tree).write(xml_path, encoding="utf-8", xml_declaration=True)
        print(f"[root] neutralised {changed} root rotation track(s)")
    else:
        print("[root] WARNING: no root rotation channel found to neutralise")
    return changed


def export(cfg, root):
    os.makedirs(cfg["out"], exist_ok=True)
    for n in os.listdir(cfg["out"]):
        p = os.path.join(cfg["out"], n)
        if os.path.isfile(p) and n.split(".")[-1] in ("ycd", "xml"):
            os.remove(p)
    # export_ycd directly: the legacy operator walks the whole scene and would
    # also dump the ped itself as a .yft (it is a Sollumz fragment)
    from bl_ext.user_default.sollumz.ycd.ycdexport import export_ycd
    xml = os.path.join(cfg["out"], f"{cfg['dict']}.ycd.xml")
    if not export_ycd(root, xml):
        raise RuntimeError("export_ycd failed - check the Sollumz info log")
    neutralise_root(xml)
    print("[export]", xml)
    return xml


def main():
    cfg = _cfg()
    ped = bpy.data.objects.get(cfg["ped"])
    rig = bpy.data.objects.get(cfg["rig"])
    if ped is None or ped.type != "ARMATURE":
        raise RuntimeError(f"'{cfg['ped']}' is not an armature in this scene")
    if rig is None or rig.type != "ARMATURE":
        raise RuntimeError(f"'{cfg['rig']}' is not an armature in this scene")

    pairs = skeleton_map(ped, rig)
    print(f"[map] {len(pairs)} ped bones driven by {MCH_PREFIX}*")

    baked = []
    for name in cfg["clips"]:
        action = bpy.data.actions.get(name)
        if action is None:
            raise RuntimeError(f"clip '{name}': no such action")
        new, start, end = bake_clip(ped, rig, action, pairs, cfg["fps"])
        trim(new)
        keys = max((len(fc.keyframe_points) for lb in new.layers for st in lb.strips
                    for sl in new.slots for fc in (st.channelbag(sl).fcurves if st.channelbag(sl) else [])),
                   default=0)
        if keys == 0:
            raise RuntimeError(f"clip '{name}': baked action has no keys")
        report_positions(name, new)
        baked.append((name, new, start, end))
        print(f"[bake] {name}: {keys} keys/curve over {start}..{end}")

    root = clip_dictionary(cfg, ped, baked)
    xml = export(cfg, root)
    if cfg.get("save", True):
        bpy.ops.wm.save_mainfile()
        print("[save]", bpy.data.filepath)
    print(f"[done] convert with: python ycd_to_binary.py \"{xml}\"")


if __name__ == "__main__":
    main()
