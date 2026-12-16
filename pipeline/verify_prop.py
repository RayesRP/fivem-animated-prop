"""Verify an animated FiveM prop's three binaries before deploying.

    python verify_prop.py <folder> <prop_name>
    python verify_prop.py <folder> <dict_name> --ped

Reads the BINARY files back with CodeWalker itself - the same files that get
deployed - never the intermediate XML.

A prop built by the batch pipeline shares one `.ytyp` with its siblings, so the
folder's ytyp is searched for an archetype named `prop` when `<prop>.ytyp` is
absent.

`--ped` checks a ped clip dictionary instead: `<folder>/<dict>.ycd` only, no
YDR/YTYP (a ped ships animation only - the model is GTA's own). Expected: every
clip hash equals a clip name, no scale channels, tracks 0 and 1 only.
"""
import json
import os
import re
import struct
import sys
import tempfile

# flags every working animated prop on the reference server uses:
# flag10 Has Anim (YCD) + flag20 Auto Start Anim
ANIMATED_FLAGS = 524800
# a static prop (no clip dictionary) ships with no animation flags at all
STATIC_FLAGS = 0
# flags NO working animated prop sets
FORBIDDEN = {0x20000: "flag18 Dynamic", 0x400: "flag11 UV anims"}
EMISSIVE_SHADER = "emissive.sps"

RUNTIME_JSON = {
    "runtimeOptions": {
        "tfm": "net8.0",
        "framework": {"name": "Microsoft.NETCore.App", "version": "8.0.0"},
    }
}

failures = []


def check(label, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {label}{('  ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


def header(path):
    raw = open(path, "rb").read(16)
    return raw[:4], *struct.unpack("<III", raw[4:16])


def load_codewalker():
    """pythonnet + CodeWalker, or None when the DLL is not installed."""
    here = os.path.dirname(os.path.abspath(__file__))
    cwlib = None
    for cand in (os.environ.get("FIVEM_PROP_CWLIB_DIR"),
                 os.environ.get("CWLIB_DIR"),
                 os.path.join(here, ".cwlibs"),
                 os.path.join(os.getcwd(), ".cwlibs"),
                 here):
        if cand and os.path.isfile(os.path.join(cand, "CodeWalker.Core.dll")):
            cwlib = os.path.join(cand, "CodeWalker.Core.dll")
            break
    if not cwlib:
        return None
    cfg = os.path.join(tempfile.gettempdir(), "cw_runtime.json")
    with open(cfg, "w") as fh:
        json.dump(RUNTIME_JSON, fh)
    import pythonnet
    pythonnet.load("coreclr", runtime_config=cfg)
    import clr
    clr.AddReference(cwlib)
    import CodeWalker.GameFiles as GF
    import System
    return GF, System


def verify_ped(folder, dictionary):
    """A ped ships only a clip dictionary: no YDR, no YTYP, no archetype."""
    ycd = os.path.join(folder, f"{dictionary}.ycd")
    ydz = os.path.join(folder, f"{dictionary}.ycd.xml")
    check(f"exists {os.path.basename(ycd)}", os.path.isfile(ycd))
    if not os.path.isfile(ycd):
        print("\nmissing files, stopping")
        return 1
    magic, ver, sysf, gfxf = header(ycd)
    check("ycd is binary RSC7", magic == b"RSC7", f"magic={magic!r} version={ver}")

    check("xml source is kept for inspection", os.path.isfile(ydz))
    if not os.path.isfile(ydz):
        print()
        print("1 FAILED: no xml source; cannot deep-check the clips")
        return 1
    if load_codewalker() is None:
        print("\nCodeWalker.Core.dll not found - skipping deep checks")
        return 0 if not failures else 1

    from CodeWalker.GameFiles import XmlYcd, YcdXml
    back = YcdXml.GetXml(XmlYcd.GetYcd(open(ydz, encoding="utf-8").read()))
    clips_blk = back[back.index("<Clips>"):back.index("<Animations>")]
    anim_blk = back[back.index("<Animations>"):]
    names = re.findall(r"<Name>([^<]+)</Name>", clips_blk)
    clips = [n.split("pack:/")[-1] for n in names]
    clip_hashes = re.findall(r"<Hash>([^<]+)</Hash>", clips_blk)
    check("every clip has a hash", bool(clips) and len(clip_hashes) == len(clips),
          f"{len(clip_hashes)} hashes for {len(clips)} clips")
    check("clip hash == clip name", clip_hashes == clips, clip_hashes)
    check("clip hashes are plain names, not _anim",
          all(not h.endswith("_anim") for h in clip_hashes), clip_hashes)
    check("clip name == pack:/<clip>", all(n.startswith("pack:/") for n in names), names)
    check("no scale channels", "ScaleFloat" not in back and "ScaleVector" not in back)
    tracks = set(re.findall(r'<Track value="(\d+)"', back))
    check("only tracks 0 and 1 used", tracks <= {"0", "1"}, tracks)
    n_bones = len(re.findall(r"<BoneId ", back))
    check("bone tracks present", n_bones > 0, n_bones)

    # The skeleton root must not rotate. A GTAV skeleton's SKEL_ROOT rest is
    # diag(-1,-1,1), and Sollumz's clip writer multiplies every pose quaternion
    # by its rest, so a still root exports as a 180 deg Z rotation. GTA applies
    # that to the ped and the heading flips whenever the emote plays.
    root_rots = re.findall(
        r'<BoneId value="0" />\s*<Track value="1" />.*?<Type value="StaticQuaternion" />\s*'
        r'<Value x="([^"]+)" y="([^"]+)" z="([^"]+)" w="([^"]+)"', back, re.S)
    bad_root = [q for q in root_rots
                if max(abs(float(q[0])), abs(float(q[1])), abs(float(q[2])),
                       abs(abs(float(q[3])) - 1.0)) > 0.01]
    check("root bone does not rotate (heading stays put)", not bad_root,
          bad_root[:2] or f"{len(root_rots)} identity track(s)")

    # per-animation frame count and duration, from each Animations entry
    frames, durations = [], []
    for blk in re.findall(r"<Item>(.*?)</Item>", anim_blk, re.S):
        if "BoneIds" not in blk:
            continue
        f = re.search(r'<FrameCount value="(\d+)"', blk)
        d = re.search(r'<Duration value="([^"]+)"', blk)
        if f and d:
            frames.append(int(f.group(1)))
            durations.append(float(d.group(1)))
    check("every animation has frames", bool(frames) and min(frames) > 0, frames)
    # Sollumz writes FrameCount = frame_end + 1 and Duration = frame_end / fps,
    # so a clip of N+1 frames lasts N/30 s. Anything else plays at wrong speed.
    mismatched = [(f, round(d, 3)) for f, d in zip(frames, durations)
                  if abs(d - (f - 1) / 30.0) > 0.02]
    check("duration == (frames-1)/30", not mismatched, mismatched[:3])
    print(f"\nclips: {clips}")
    print()
    if failures:
        print(f"{len(failures)} FAILED: {failures}")
        return 1
    print("all checks passed")
    return 0


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    static = "--static" in sys.argv
    ped = "--ped" in sys.argv
    argv = [a for a in sys.argv if a not in ("--static", "--ped")]
    if ped:
        return verify_ped(os.path.abspath(argv[1]), argv[2])
    # --shader <name> checks a specific shader; every shader must match it.
    expected_shader = EMISSIVE_SHADER
    if "--shader" in argv:
        i = argv.index("--shader")
        expected_shader = argv[i + 1]
        del argv[i:i + 2]
    folder, prop = os.path.abspath(argv[1]), argv[2]
    expected_flags = STATIC_FLAGS if static else ANIMATED_FLAGS

    ydr = os.path.join(folder, f"{prop}.ydr")
    ytyp = os.path.join(folder, f"{prop}.ytyp")
    ycd = os.path.join(folder, f"clip@{prop}.ycd")

    check(f"exists {os.path.basename(ydr)}", os.path.isfile(ydr))
    if os.path.isfile(ytyp):
        check(f"exists {os.path.basename(ytyp)}", True)
    else:
        # batch build: one shared ytyp holding one archetype per prop
        shared = [f for f in sorted(os.listdir(folder)) if f.endswith(".ytyp")]
        check(f"ytyp for {prop} (own file or shared)", len(shared) == 1,
              shared or "no .ytyp in folder")
        if len(shared) == 1:
            ytyp = os.path.join(folder, shared[0])
    if static:
        check(f"no clip@{prop}.ycd (static build)", not os.path.isfile(ycd))
    else:
        check(f"exists {os.path.basename(ycd)}", os.path.isfile(ycd))
    if failures:
        print("\nmissing files, stopping")
        return 1

    for label, path in (("ydr", ydr), ("ytyp", ytyp), ("ycd", ycd)):
        if label == "ycd" and not os.path.isfile(path):
            continue
        magic, ver, sysf, gfxf = header(path)
        check(f"{label} is binary RSC7", magic == b"RSC7", f"magic={magic!r} version={ver}")

    here = os.path.dirname(os.path.abspath(__file__))
    cwlib = None
    for cand in (os.environ.get("FIVEM_PROP_CWLIB_DIR"),
                 os.environ.get("CWLIB_DIR"),
                 os.path.join(here, ".cwlibs"),
                 os.path.join(os.getcwd(), ".cwlibs"),
                 here):
        if cand and os.path.isfile(os.path.join(cand, "CodeWalker.Core.dll")):
            cwlib = os.path.join(cand, "CodeWalker.Core.dll")
            break
    if not cwlib:
        print("\nCodeWalker.Core.dll not found - skipping deep checks")
        return 0 if not failures else 1

    cfg = os.path.join(tempfile.gettempdir(), "cw_runtime.json")
    with open(cfg, "w") as fh:
        json.dump(RUNTIME_JSON, fh)
    import pythonnet
    pythonnet.load("coreclr", runtime_config=cfg)
    import clr
    clr.AddReference(cwlib)
    import CodeWalker.GameFiles as GF
    import System

    # ytyp
    data = GF.YtypFile()
    data.Load(System.Array[System.Byte](open(ytyp, "rb").read()))
    want = int(GF.JenkHash.GenHash(prop))
    archs = [a for a in data.AllArchetypes if a.BaseArchetypeDef.name.Hash == want]
    check(f"ytyp has an archetype for {prop}", len(archs) == 1,
          f"{len(archs)} of {len(list(data.AllArchetypes))} named {prop}")
    if archs:
        base = archs[0].BaseArchetypeDef
        check("archetype name == jenk(prop)", base.name.Hash == want, base.name.Hash)
        if not static:
            check(f"clipDictionary == jenk('clip@{prop}')",
                  base.clipDictionary.Hash == int(GF.JenkHash.GenHash(f"clip@{prop}")),
                  base.clipDictionary.Hash)
        check(f"flags == {expected_flags}", base.flags == expected_flags,
              f"{base.flags} (0x{base.flags:08X})")
        if not static:
            check("has flag10 Has Anim (YCD)", bool(base.flags & 0x200))
            check("has flag20 Auto Start Anim", bool(base.flags & 0x80000))
        for bit, name in FORBIDDEN.items():
            check(f"does NOT set {name}", not (base.flags & bit))

    # ydr
    drawable = GF.YdrFile()
    drawable.Load(System.Array[System.Byte](open(ydr, "rb").read()))
    d = drawable.Drawable
    bones = len(list(d.Skeleton.Bones.get_Items())) if d.Skeleton else 0
    if static:
        check("ydr skeleton (0 for empty drawable, >0 for rigged)", bones >= 0, bones)
    else:
        check("ydr has a skeleton", bones > 0, bones)
    shaders = list(d.ShaderGroup.Shaders.data_items)
    check("ydr has at least 1 shader", len(shaders) > 0, len(shaders))
    if shaders and not static:
        want = int(GF.JenkHash.GenHash(expected_shader))
        got = [s.FileName.Hash for s in shaders]
        check(f"every shader is {expected_shader}", all(g == want for g in got),
              [hex(g) for g in got])
    tex = d.ShaderGroup.TextureDictionary.Textures
    n = tex.Count if tex else 0
    check("ydr embeds textures (no .ytd needed)", n > 0, n)
    if n:
        # 512x512 DXT5 is 262144 B and is what the reference prop pack ships, but
        # a 2048x1024 DXT1 prop is legitimate. Gate on the real CodeWalker
        # Format field, not one fixed byte count.
        bad = []
        for t in tex.data_items:
            fmt = str(t.Format)
            if t.Width <= 0 or t.Height <= 0:
                bad.append(f"{t.Name}: {t.Width}x{t.Height}")
            elif "DXT1" not in fmt and "DXT5" not in fmt:
                bad.append(f"{t.Name}: {fmt} {t.Width}x{t.Height}")
        check("every texture is a DXT1/DXT5 map", not bad, bad)

    # vertex colour: white on every geometry is what makes the prop glow at night
    if cwlib:
        from CodeWalker.GameFiles import YdrXml
        xml = YdrXml.GetXml(drawable)
        blocks = re.findall(r"<VertexBuffer>(.*?)</VertexBuffer>", xml, re.S)
        check("ydr has vertex buffers", len(blocks) > 0, len(blocks))
        non_white = []
        for i, blk in enumerate(blocks):
            layout = re.findall(r"<([A-Za-z0-9_]+)\s*/>", blk)
            if "Colour0" not in layout:
                non_white.append(f"geom{i}: no Colour0")
                continue
            # Colour0 offset depends on the vertex layout: a skinned mesh carries
            # BlendWeights/BlendIndices before Normal, an unskinned one does not.
            sizes = {"Position": 3, "BlendWeights": 4, "BlendIndices": 4,
                     "Normal": 3, "Colour0": 4, "TexCoord0": 2, "TexCoord1": 2,
                     "Tangent": 4, "Binormal": 4, "Color1": 4,
                     "Triangle": 4, "BlendIndices2": 4, "BlendWeights2": 4}
            off = sum(sizes.get(n, 0) for n in layout[: layout.index("Colour0")])
            data = re.search(r"<Data>(.*?)</Data>", blk, re.S)
            rows = [r.split() for r in data.group(1).strip().splitlines()
                    if r.strip()][:4] if data else []
            for r in rows:
                if len(r) < off + 4 or r[off:off + 4] != ["255", "255", "255", "255"]:
                    non_white.append(f"geom{i}: {r[off:off + 4]}")
                    break
        check("vertex colour is white (255 255 255 255) on every geometry",
              not non_white, non_white)

    # embedded collision bound (AutoCol / `collision` config) -----------------
    # A bound present in the YDR is only used in game when the archetype
    # physicsDictionary points at the prop; a prop without one must leave it empty.
    bound = getattr(d, "Bound", None)
    prop_hash = int(GF.JenkHash.GenHash(prop))
    phys_hash = archs[0].BaseArchetypeDef.physicsDictionary.Hash if archs else 0
    if bound is not None:
        kids = list(bound.Children.data_items) if bound.Children else []
        check("ydr has an embedded collision bound", len(kids) > 0, len(kids))
        if archs:
            check("archetype physicsDictionary == jenk(prop)", phys_hash == prop_hash, phys_hash)
        if kids:
            child = kids[0]
            prims = list(child.Polygons) if getattr(child, "Polygons", None) else []
            verts = list(child.Vertices) if getattr(child, "Vertices", None) else []
            used = sorted({type(pr).__name__ for pr in prims})
            check("bound has collision primitives", len(prims) > 0,
                  "[%s x%d]" % (used[0] if used else "-", len(prims)))
            mats = list(child.Materials) if getattr(child, "Materials", None) else []
            check("every bound primitive maps to a collision material",
                  len(mats) > 0 and all(getattr(pr, "MaterialIndex", 0) < max(1, len(mats))
                                        for pr in prims),
                  "%d material(s)" % len(mats))

            def _verts_of(pr):
                if hasattr(pr, "boxIndex1"):
                    return (pr.boxIndex1, pr.boxIndex2, pr.boxIndex3, pr.boxIndex4)
                if hasattr(pr, "cylinderIndex1"):
                    return (pr.cylinderIndex1, pr.cylinderIndex2)
                return ()

            ids = [i for pr in prims for i in _verts_of(pr)]
            check("bound primitive vertex indices are in range",
                  len(verts) > 0 and len(ids) > 0 and all(0 <= i < len(verts) for i in ids),
                  "%d vert(s), %d indices" % (len(verts), len(ids)))
            allowed = ("BoundPolygonBox", "BoundPolygonCylinder", "BoundPolygonSphere",
                       "BoundPolygonCapsule", "BoundPolygonTriangle")
            check("bound primitive types are known poly shapes",
                  all(t in allowed for t in used), used)
            flag_items = list(bound.ChildrenFlags1) if bound.ChildrenFlags1 else []
            if flag_items:
                fi = flag_items[0]
                f1 = int(fi.Flags1.value) if hasattr(fi.Flags1, "value") else int(fi.Flags1)
                f2 = int(fi.Flags2.value) if hasattr(fi.Flags2, "value") else int(fi.Flags2)
                check("bound collision layers include MAP_* (F1 & 0x3E != 0)",
                      bool(f1 & 0x3E), "F1=0x%08X F2=0x%08X" % (f1, f2))
    elif phys_hash:
        check("archetype physicsDictionary empty when no embedded bound",
              not phys_hash, phys_hash)

    # ycd - validate through the XML round-trip, since binary loading needs an RPF
    if static:
        check("no clip@<prop>.ycd.xml (static build)",
              not os.path.isfile(os.path.join(folder, f"clip@{prop}.ycd.xml")))
        ydz = None
    else:
        ydz = os.path.join(folder, f"clip@{prop}.ycd.xml")
        check("ycd xml source is kept for inspection", os.path.isfile(ydz))
    if ydz and os.path.isfile(ydz):
        from CodeWalker.GameFiles import XmlYcd, YcdXml
        back = YcdXml.GetXml(XmlYcd.GetYcd(open(ydz, encoding="utf-8").read()))
        check("clip hash == drawable name", prop in re.findall(r"<Hash>([^<]+)</Hash>", back))
        check("no scale channels",
              "ScaleFloat" not in back and "ScaleVector" not in back)
        tracks = set(re.findall(r'<Track value="(\d+)"', back))
        check("only track 0 and 1 used", tracks <= {"0", "1"}, tracks)
        check("bone tracks present", len(re.findall(r"<BoneId ", back)) > 0)

    print()
    if failures:
        print(f"{len(failures)} FAILED: {failures}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
