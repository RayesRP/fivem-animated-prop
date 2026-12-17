---
name: fivem-animated-prop
description: Build a FiveM/GTA V prop with Sollumz, headless from the command line — model it first in live Blender via blender-skills (BlenderMCP), then convert to animated (rig, skeletal YCD, embedded emissive textures, YDR + YTYP + YCD) or static (YDR + YTYP), plus GTA V asset import, YCD binary conversion and binary verification. Use when the user asks to make a prop, an animated prop, a prop that spins/wiggles/moves in-game, a static weapon/sign/structure prop, import an existing GTA V model for editing, or fix a prop that spawns but does not animate.
---

# FiveM Prop (Sollumz → YDR + YTYP + [YCD])

Produces binary RSC7 files that make a prop spawn — and animate, when it has a
clip. Every value below was verified against props that demonstrably animate on a
live server (`rz_alien_fish`, `rz_mountfish`, `cathwalk`, `watermelon`).

**Two stages, in this order:**

1. **Phase 0 — model it in live Blender first**, using the `blender-skills` pack
   (BlenderMCP), not the headless build scripts.
2. **Phases 1-9 — convert that scene into prop binaries** with the headless
   pipeline below (rig/rig_static, animation, materials, clip, archetype, export,
   verify).

Static props (no rig, no clip, archetype flags **0**) use `build_static.py`; see
"Static props" below.

## Prerequisites

- Blender 5.x + Sollumz 2.8.x (extension, lives in
  `%APPDATA%\Blender Foundation\Blender\5.1\extensions\user_default\sollumz\`)
- BlenderMCP connected to the user's **live Blender GUI** (socket on
  `localhost:9876`) — Phase 0 builds the model in the window the user is looking
  at — or Blender run headless (`--background`, no `--factory-startup`)
- **`blender-skills` pack installed for Phase 0** — 28 modelling/production
  skills plus their live bridge and headless tools from
  [EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills). Install
  once:

  ```powershell
  git clone https://github.com/EL4CTEO/blender-skills.git "$env:TEMP\blender-skills"
  & "$env:TEMP\blender-skills\install\install.ps1" -Agent claude,agents -Scope user
  ```

  Start at `~/.claude/skills/blender-core/SKILL.md`; each skill lives at
  `~/.claude/skills/<name>/SKILL.md`. If missing at runtime, install it before
  starting Phase 0 rather than improvising the model.
- CodeWalker.Core.dll for the YCD binary step — **already shipped in
  `.cwlibs/` beside this skill**; override with `$FIVEM_PROP_CWLIB_DIR` (or
  `$CWLIB_DIR`) only if you need a different build
- Source: a rigged mesh (armature + skinned meshes) with an action, or a model
  you will rig yourself

## Phase 0 — Model directly in the user's live Blender first (`blender-skills`)

Every prop is authored in the user's open Blender window, inspected in the
viewport, and only then converted by the headless pipeline. The user must see
the model change in Blender while it is being built — not only after the build.

**Always load first (cheap, once per prop):** read
`~/.claude/skills/blender-core/SKILL.md` and this skill's
`reference/blender-skills-index.md` (the 28-skill router).

Specialist `SKILL.md` files are loaded **on demand**: open one only when its
stage is actually reached (or when a problem in that domain appears). Do not
preload all 28 docs, and do not read a specialist you are skipping this prop.

| Stage — read its skill when this stage starts | Load these blender-skills |
|---|---|
| Blockout, modelling, topology, sculpting | `blender-core` → `blender-hardsurface-modeling`, `blender-sculpting`, `blender-retopology-uv` |
| Transforms, units, collections | `blender-scene-setup` |
| UVs | `blender-retopology-uv` |
| Materials, textures, bakes | `blender-pbr-materials`, `blender-texture-baking` |
| Rig, bones, skin weights | `blender-character-rigging` |
| Keyframes, animation, loops | `blender-animation` |
| Look-dev, lighting, renders, camera | `blender-lighting-lookdev`, `blender-rendering`, `blender-camera-framing`, `blender-compositing` |
| QA, export, optimisation, automation | `blender-asset-qa`, `blender-export-pipelines`, `blender-game-optimization`, `blender-pipeline-automation` |
| FX, weather, simulation, procedural | `blender-weather-fx`, `blender-simulation`, `blender-geometry-nodes`, `blender-environment-kits`, `blender-stylized-npr` |

Rarely relevant for a prop: `blender-clothing`, `blender-hair-grooming`,
`blender-video-editing`, `blender-gaussian-splats`, `blender-facial-shapekeys`,
`blender-addon-development` — load only if the job actually needs them.

**Efficiency rules (keep prop turnaround fast):**

- Read only the router + `blender-core` at the start; open each specialist
  `SKILL.md` just-in-time when that stage is reached. Never preload all 28.
  Skip any specialist whose stage this prop does not have.
- Work in one live-Blender pass (model -> UV -> material -> rig -> animation ->
  viewport check), save once, then run the headless conversion once. Do not
  redo the model for a numeric tweak — use `_build.json` overrides.
- Preview with `preview.py` on one contact sheet; never `Read` raw render PNGs.
- Finish QA with `blender-asset-qa` + `blender-export-pipelines` plus this
  skill's `verify_prop.py` gate; do not repeat the same checks twice.

2. **Edit the user's live Blender GUI through BlenderMCP** (the addon's
   `execute_blender_code` or the EL4CTEO live bridge). Work on the file that is
   already open and leave each result visible in its viewport. Do not do
   modelling, UV, texturing or rigging work as a throwaway offline script, and
   do not run headless `--background` Blender for the model itself.

   - **Never leave the user's window on the wrong file.** `wm.open_mainfile`
     replaces the GUI's session and discards unsaved edits. Do not reopen
     another `.blend` for diagnostics after saving; run diagnostics in a
     separate headless process or on a temporary copy instead.
   - If the open session has unsaved edits the user cares about, save a copy
     through Blender before switching files.
   - Use EL4CTEO's naming, transform, UV, material and topology conventions.
     Keep the scene at real-world prop scale with transforms applied on meshes;
     the armature itself is never `transform_apply`'d (Phase 1).

3. **Inspect before converting.** Use `preview.py` for any render — the
   blender-skills' own screenshot/render steps do not override the rule below.
   Leave the Blender viewport on the finished prop so the user sees the model.

4. **Save the scene** as `<prop>_sollumz.blend` beside its `_build.json` and
   textures, then continue with Phase 1. The prop's folder is the only place its
   source blend, config, textures, export and renders live.

A prop that is already done in Blender (user saved it, or Phase 0 is complete)
skips straight to Phase 1 — then Phases 1-9 take the blend to shipped binaries.

## The three failures this skill prevents

1. **Prop spawns but never moves.** Cause: clip `Hash` ≠ drawable name. The game
   looks up the clip by the drawable's name.
2. **Rigid, then broken.** Cause: `Trans*` bone flags set on bones that have no
   location keys, plus expecting `apply_transforms` to fix scale.
3. **Does not glow at night.** Cause: vertex colour not white, or a shader
   without `emissiveMultiplier`. Both are required.

## Always work from these scripts

Never write a new per-prop script. The skill owns the tooling; a prop owns only a
`_build.json` next to its blend. Phase 0 is driven through BlenderMCP with the
`blender-skills` pack; Phases 1-9 run through the scripts below.

Run the whole pipeline with one command. The CLI resolves Blender, the Python that
has pythonnet + Pillow, and the CodeWalker folder, then drives `pipeline/build_prop.py`
inside headless Blender and converts the clip to binary on the way out:

```bash
python scripts/fivem_prop_cli.py build --blend <prop>_sollumz.blend --prop <prop> \
    --set frame_end=159 --set shader=emissive.sps
```

Add `--scratch` to build on a copy under `.fivem_scratch/<prop>` so the project stays
untouched, and `--set key=value` for any `_build.json` key.

| script | where it runs | what it does |
|---|---|---|
| `build_prop.py` | inside Blender | animated pipeline: bake, flags, drawable, materials, clip, archetype, export |
| `build_static.py` | inside Blender | static pipeline: drawable + archetype flags 0 + embedded DDS → YDR + YTYP, no rig/clip |
| `prop_env.py` | imported by both | headless-safe context override + Sollumz registration guard |
| `rig_static.py` | inside Blender, imported by `build_prop.py` | builds a skeleton + swim loop for a mesh that shipped **without** a rig; also `limbs` (Phase 1c) and `bell` |
| `ycd_to_binary.py` | plain `python` | `.ycd.xml` → binary `.ycd` via CodeWalker |
| `verify_prop.py` | plain `python` | reads the **binaries** back and checks every rule below; add `--static` for a static build |
| `preview.py` | plain `python` | downscales a render before you look at it — **always use this**, never `Read` a render directly |
| `img_guard.py` | hook, automatic | refuses a `Read` of an image over 80 KB under `C:\proppropan` |
| `build_ped.py` | inside Blender | **ped** clips: bake an IK control rig onto a GTAV skeleton, write a multi-clip `.ycd` (no YDR/YTYP) — see "Ped animations" |
| `resize_prop.py` | `blender -b <blend> -P` | scale a rigged prop without breaking skin or animation (vertex + rest bone + pose location keys); `--scale` / `--height` |
| `validate_prop.py` | `blender -b <blend> -P` | the 7 mandatory modelling rules (solid geometry, opaque, UV, single object, loose) |
| `dds_encode.py` | plain `python` | PNG/JPEG → real DXT5 DDS, pure python (Blender 5.1 can no longer write DDS) |
| `dds_opaque.py` | plain `python` | force a DXT5 DDS fully opaque, colour blocks untouched |
| `make_normal_from_diffuse.py` | plain `python` | derive a normal map from a diffuse (Sobel) when the source ships none |

```bash
python <skill>/ycd_to_binary.py export/clip@<prop>.ycd.xml
python <skill>/verify_prop.py export <prop>            # animated
python <skill>/verify_prop.py export <prop> --static   # static
```

## Where files live

One pipeline folder, one folder per prop. Nothing else.

```
<skill>/                          <- the ONLY pipeline location (this repository)
    SKILL.md
    scripts/fivem_prop_cli.py     the entry point every command goes through
    scripts/fivem_prop_driver.py  Blender side: runs inside --background
    pipeline/                     build_prop.py build_static.py rig_static.py prop_env.py
                                  ycd_to_binary.py verify_prop.py preview.py img_guard.py
                                  resize_prop.py validate_prop.py dds_encode.py dds_opaque.py
                                  make_normal_from_diffuse.py build_ped.py
    .cwlibs/                      CodeWalker.Core.dll + deps (not in git)
    reference/                    server-verified XML + annotated README

<prop>/                           <- one folder per prop
    <prop>_sollumz.blend          the source the build opens
    _build.json                   the build contract
    textures/                     source maps
    export/                       shipped YDR + YTYP + YCD
    _look/                        renders for preview.py — delete when done
```

Rules that keep it that way:

- **Never create a new pipeline script per prop.** If a step is missing, add it
  to the skill folder, not to the prop.
- **Never write scratch scripts to the workspace root.** A throwaway probe goes
  in `<prop>/` next to the blend and dies with it.
- **Never write renders to a shared root `_look/`.** Render into `<prop>/_look/`
  and run `preview.py` on it; the PNGs can be deleted once you have looked.
- **Rebuild in place.** A prop folder that already has `_build.json` + a
  `_sollumz.blend` is rebuilt from those, not from a `_v7_final_final` copy.

`build_prop.py` reads its config from `_build.json` in the blend's folder (or
`$FIVEM_PROP_JSON`), so the script itself is never edited:

```json
{
  "prop": "rys_ikanpokemon",
  "frame_end": 159,
  "shader": "emissive.sps",
  "tex_dir": "textures",
  "out": "export",
  "col_dds": "poke_col.dds"
}
```

When `rig_static.py` builds the skeleton, these keys shape it: `bones`, `cycles`,
`wave`, `amp`, `ramp`, `fins`, `jaw`, `limbs`, `bell`, and **`head`** (`"low"` /
`"high"`) — see Phase 1a. `weight_floor` shapes the skinning — see Phase 1b.
Full list: `bones`, `cycles`, `wave`, `amp`, `ramp`, `weight_floor`, `head`,
`head_hold`, `fins`, `fin_amp`, `fin_cycles`, `jaw`, `jaw_amp`, `bites`,
`limbs`, `limb_y`, `limb_spread`, `limb_drop`, `limb_amp`, `limb_cycles`,
`bell`, `bell_z`, `bell_len`, `bell_amp`, `bell_cycles`, `frame_end`, `fps`.
Batch entries may set any of them per prop (`batch` in `_build.json`).

The shader decides which texture nodes exist: `emissive.sps` takes a
`DiffuseSampler` only, `normal_spec_emissive.sps` takes `BumpSampler` +
`SpecSampler` too. Diffuse / normal / roughness DDS files are picked out of
`tex_dir` by suffix (`_col`, `_nor`, `_rou`); override with `col_dds` / `nor_dds`
/ `spec_dds` when a pack is named unusually.

## Reference files

`reference/` holds trimmed XML from props that **animate on a live server**, plus
an annotated README naming every element and attribute. Read
`reference/README.md` before checking any output, and diff a new file against the
matching reference:

| file | compare against |
|---|---|
| `reference/working.ytyp.xml` | an archetype this skill produced |
| `reference/alien_fish.ytyp.xml` | a server-verified archetype |
| `reference/working.ydr.head.xml` | drawable bounds, texture dict, shaders, bones |
| `reference/working.ydr.geometry.xml` | vertex layout incl. `Colour0` |
| `reference/working.ycd.xml` | clip / animation / bone ids / sequence |

A `hash_XXXXXXXX` where the reference shows a name is **normal**, not a defect -
CodeWalker writes the hash when the string is not in its name table. Resolve it
with `jenk()` (table of common shader hashes is in the reference README).

## Looking at the model — never `Read` a render

A 900×420 Blender render is ~490 KB. Read directly that is **~456k context
tokens**, and it is re-sent on every turn after: two of them end the session.
Every prop session before this rule was added died this way. The text of the
scripts, the Blender output, the Bash output — all of that together is under 2%
of a session's context. Renders are the entire cost.

```bash
python <skill>/preview.py <prop>/_look/_axis.png    # -> <prop>/_look/_prev.jpg, ~9 KB
python <skill>/preview.py <prop>/_look/*.png        # -> <prop>/_look/_sheet.jpg, ~31 KB
```

Then `Read` the `_prev.jpg` / `_sheet.jpg` it prints. Same picture, **~1% of the
cost**. Three or more paths collapse into one contact sheet, so looking at every
fish in a batch costs one image instead of five. Call it again after every render
— it overwrites in place, so stale previews are never read.

Same rule for textures, UV layouts, alpha checks and side-by-side comparisons.

**Viewport:** `mcp__blender__get_viewport_screenshot` must be called with
`max_size: 320`. Its default of 1000 returns ~573k base64 characters — **~403k
tokens for one screenshot**. Never call it without `max_size`.

An `img_guard.py` hook (registered in `~/.claude/settings.json` on the `Read`
tool) refuses any image over 80 KB under `C:\proppropan`. If you see that
refusal, you skipped `preview.py` — run it and read the JPEG.

## Non-negotiable rules

| Rule | Why |
|---|---|
| Clip `hash` = **drawable name**, not `<name>_anim` | game looks up the clip by drawable name |
| Clip `name` = `pack:/<drawable>`, **no `.clip` suffix** | verified against working props; the Cfx docs' `.clip` suffix is wrong for props |
| `clipDictionary` = `clip@<drawable>` | verified: `jenk("clip@rz_alien_fish")` matches its shipped ytyp |
| Archetype flags = **524800** (flag10 HasAnim + flag20 AutoStartAnim); static props = **0** | matches `watermelon`; never set flag18 Dynamic — no working prop sets it |
| `Trans*` bone flags **only** on bones with location keys | working props set `Rot` only; excess Trans flags stopped a 177-bone rig from animating |
| Never `Ctrl+A` / `transform_apply` on the armature | rescales the rest pose but not the action → limbs fly apart |
| Exactly **one** root bone | Sollumz asserts `len(bones_by_parent[-1]) == 1`; glTF rigs often import as several islands |
| Everything binary: `.ydr`, `.ytyp`, `.ycd` | Sollumz writes YCD only as XML; convert it |
| Max **4 bone influences** per vertex, renormalised | GTA's vertex format carries 4+4; surplus is dropped, weights sum <1, prop sits at rest pose |

## Collision (`collision_only.py`, AutoCol port)

Any prop can ship an **embedded collision bound** inside its YDR - no `.ybn`.
The generator is a headless numpy port of
[ScarfaceMLO/auto_box_collider](https://github.com/ScarfaceMLO/auto_box_collider)
(`pipeline/collision_math.py` + `pipeline/collision_auto.py`).

```bash
# static build with collision
python scripts/fivem_prop_cli.py build-static --blend <prop>_sollumz.blend --prop <prop> \
  --set collision=true
# animated build with tuned collision
python scripts/fivem_prop_cli.py build --blend <prop>_sollumz.blend --prop <prop> \
  --set 'collision={"mode":"kmeans","max_boxes":6}'
# add/replace collision on a finished prop and re-export (rig + textures kept)
python scripts/fivem_prop_cli.py collision --blend <prop>_sollumz.blend --prop <prop> \
  --config collision.json
```

`"collision": true` uses the defaults below; a dict tunes it:

```json
"collision": {
  "mode": "auto",            // auto | part | kmeans | single
  "max_boxes": 6,            // kmeans clusters
  "obb": true,               // PCA OBB per part (AABB if not >10% tighter)
  "smart_cylinder": true,    // tall square-footprint parts become poly cylinders
  "filter_redundant": true,  // drop boxes fully inside a larger box
  "filter_eps": 0.07,        // containment tolerance (m)
  "material": null,          // collision mat name/index; null = auto-detect -> DEFAULT
  "auto_material": true,     // detect from source material/texture names
  "padding": 0.0,            // metres added to every half extent
  "min_half_extent": 0.005,  // floor on half extents
  "weld": 0.0001,            // weld tolerance before loose-part split
  "angle_deg": 40,           // kmeans normal-region-growing angle
  "prefix": "COL_",          // primitive object name prefix
  "flags": "world"           // world (F1=0x3E, F2=0xFFFFFEFF) | default | none
}
```

What it builds - an embedded bound, exported inside the YDR:

```
<drawable>                     sollumz_drawable (empty or armature)
  <prop>.col                   sollumz_bound_composite
    Bound GeometryBVH          sollumz_bound_geometrybvh   (collision layers)
      COL_01                   sollumz_bound_poly_box      (one collision material)
      COL_02                   sollumz_bound_poly_cylinder
```

| mode | use it for |
|---|---|
| `part` | meshes with distinct chunks (chair legs + seat); one box per loose island |
| `kmeans` | one complex solid (organic shapes); normal-region growing + K-means |
| `single` | a quick one-OBB proxy |
| `auto` | `part` when the mesh has at most `max_boxes` real islands, else `kmeans` |

Rules that make the bound work in game:

| Rule | Why |
|---|---|
| archetype `physicsDictionary` = **drawable name** | without it the embedded bound is ignored |
| one collision material per poly shape | zero or 2+ materials makes Sollumz drop the whole BVH |
| `flags: "world"` (F1 = 0x3E, F2 = 0xFFFFFEFF) | the default preset alone omits the MAP_* layers, so the prop falls through the ground |
| placement lives on each primitive, parents stay at identity | Sollumz exports `transform^-1 @ parent_inverse @ matrix_world` per child |
| poly boxes = unit cube scaled by full extents; poly cylinders = real-size mesh, scale 1 | Sollumz reads the box corners from the local bound box, and the cylinder radius/height from the unscaled mesh |

Speed: pure numpy, no DLL and no GUI. Fitting 8 loose parts takes ~0.1 s; a
20-mesh animated prop gets 30 primitives in ~1.7 s. `verify` gates the result
(bound present, physics dictionary, primitive types, materials, vertex indices,
MAP_* layers).

## Static props (`build_static.py`)

For props that do not animate — weapons, signs, structures. Same config
contract, same vehicle, different script:

```bash
python scripts/fivem_prop_cli.py build-static --blend <prop>_sollumz.blend --prop <prop>
```

Differences from the animated build:

| | animated | static |
|---|---|---|
| drawable | the armature | a fresh empty named `<prop>`, or the single armature if one exists (rigged weapon with an idle pose) |
| rig / bake | yes | none |
| clip dictionary | yes | none |
| archetype flags | 524800 | **0** |
| files | YDR + YTYP + YCD | YDR + YTYP |
| verify | `verify_prop.py export <prop>` | `verify_prop.py export <prop> --static` |

Everything else — embedded DDS, white `Color 1`, `UVMap 0`, shader choice,
`_build.json` keys — is the animated pipeline reused. It `exec`s
`build_prop.py` with its trailing `main()` stripped, so the two can never drift;
if that assert trips, `build_prop.py`'s tail changed.

## Ped animations (`build_ped.py`)

A ped is not a prop. The model already exists in GTA, so a ped ships **only the
`.ycd`** — no YDR, no YTYP, no archetype. `build_prop.py` is the wrong tool: it
would export the ped as a fragment and write an archetype nothing uses.

The other difference is the rig. Animations authored for a ped are normally
driven by an **IK control rig** (`CTRL_*` bones with IK/COPY_ROTATION
constraints). GTA has no IK — it plays raw bone rotations. Export such a rig
directly and you ship `CTRL_L_Calf` tracks for a skeleton whose bones are named
`SKEL_L_Calf`: nothing plays.

`build_ped.py` bridges that. A control rig built for a GTAV skeleton carries
`MCH_SKEL_<bone>` bones whose rest pose is bit-identical to the ped's
`SKEL_<bone>` bone; the script verifies that, drives each ped bone from its MCH
twin with COPY_TRANSFORMS, and bakes with **visual keying** — the IK result
becomes plain per-bone rotation keys.

```json
// _ped.json beside the blend (or $FIVEM_PED_JSON)
{
  "ped":  "mp_m_freemode_01",
  "rig":  "CTRL_CSGO_BombRig",
  "dict": "c4_anim@rush",
  "clips": ["plant_c4", "defuse_loop"],   // action name on the rig -> clip name
  "out":  "export",
  "fps": 30
}
```

```bash
blender -b <blend> -P <skill>/build_ped.py
python <skill>/ycd_to_binary.py export/<dict>.ycd.xml
python <skill>/verify_prop.py export <dict> --ped
```

| check | ped |
|---|---|
| files | `<dict>.ycd` + `<dict>.ycd.xml` only |
| clip hash | equals the clip name (`plant_c4`, not `plant_c4_anim`) |
| clip name | `pack:/<clip>` |
| tracks | 0 and 1 only, no scale |
| duration | `(FrameCount - 1) / 30` |
| **root rotation** | identity — a rotating root flips the ped's heading |

### The root must not rotate

`SKEL_ROOT`'s rest matrix on a GTAV skeleton is `diag(-1,-1,1)` — the ped faces
`-Y`. Sollumz's clip writer converts every pose quaternion to bone space with
`quat.rotate(rest_rel_matrix)`, which is correct for all bones *except* the
root: multiplying a perfectly still root by that 180° rotation exports it as
`z=1, w=0`, and GTA applies it to the ped, so **the player's heading snaps
around every time the emote plays**. Toolchain-made ped clips ship the root as
identity; Sollumz's own import round-tripped back out does not.

`build_ped.py` fixes this after export (`neutralise_root`): it rewrites the
`(BoneId 0, Track 1)` channel of every clip to `StaticQuaternion 0,0,0,1`.
`verify_prop.py --ped` fails the build if a non-identity root ever comes back.

Do not "fix" this by counter-rotating the root in the source action — the bake
is already correct, only the export convention is wrong. Mover/heading motion
belongs to the game, not to an emote.

The script prints `[pos]` per clip — the largest pose-bone location in metres.
GTA peds are rotation-only, so a big number there means the bake captured a rest
offset rather than motion. The root (`SKEL_ROOT`) legitimately carries the
body's vertical bob, which is what the value reports.

**Baking is exact** — after the build, sample a few frames and compare the
ped's world-space bone heads against the rig's `MCH_SKEL_*` heads; they should
agree to well under a millimetre. Do this instead of eyeballing a render.

In game the clip is played by name:

```lua
TaskPlayAnim(ped, "c4_anim@rush", "plant_c4", 8.0, -8.0, -1, 49, 0, false, false, false)
```

Ship the `.ycd` inside a resource's `stream/` folder — that is the whole
resource; no ytyp entry, no manifest archetype, nothing else.

## Phase 1 — Scene preparation

Ask the user where they want the prop built. Work on a copy; never overwrite the
only copy of their blend. Put a `_build.json` beside the blend.

1. Confirm the source has an armature and its meshes are skinned:
   - each mesh has an `ARMATURE` modifier pointing at the armature
   - each mesh has vertex groups matching bone names
2. **Respect the user's scale.** If the armature object scale is not 1.0 and the
   model looks right in the viewport, leave it alone. Do not "fix" it.
3. Remove stray objects that are not part of the prop (unparented meshes with
   foreign materials). Sollumz ignores them, but they confuse later steps.
4. **Rebuilding a prop the user has since edited** (resized, moved, re-textured):
   set `blend` in `_build.json` to the `<prop>_sollumz.blend` the last build wrote,
   not the original source. That file already holds the single root and the Sollumz
   materials, and `build_prop.py` skips re-converting them - re-running the source
   would throw the user's edits away. The build reopens that file, so save in
   Blender first: unsaved changes are discarded and it says so.
5. **Collapse the rig to a single root.** A glTF rig arrives as several parentless
   bones; the export dies with a bare `AssertionError` rather than a message. Add
   one bone `root`, parent every old root to it, leave it static.

   An edit bone created at `head=(0,0,0)`, `tail=(0,0,0.1)`, `roll=0` has an
   identity rest matrix, so every re-parented root keeps its pose basis
   byte-for-byte — the action does **not** need re-keying, and the YCD needs no
   channel for the new root. Verify the identity before exporting.

## Phase 1a — Which end is the head (rig_static only)

The whole point of a fish rig is a still head and a waving tail. `rig_static`
puts its one static root bone at the head end and keys the wave toward the tail,
so a mis-detected head produces a rig that looks fine in the outliner, exports
cleanly, and waves its face in game. This is the one failure the build cannot
see on its own.

`_head_is_low_y` measures both ends of the Y span and picks the head from two
independent cues:

| cue | head end | why |
|---|---|---|
| vertex **density** (verts per unit Y) | denser | a long thin caudal fin can be half the bounding box and hold a tenth of the vertices — the sparse end is the tail |
| cross-section **width** (median slab) | wider | a fish tapers |

Density decides when the two disagree, because a flared caudal fin can be the
widest part of a fish but is almost always the sparsest. Both cues are printed
on every run:

```
head cues: low  width 1.445 density 804.98/u
           high width 0.445 density 107.54/u
```

**Check that output against the model.** No measurement is safe on every mesh —
a ray with a broad, dense fin at the back, a prop lying along X, a model whose
author modelled the tail forward all break it. When the cues disagree with what
the prop actually looks like, set it explicitly and stop guessing:

```json
{ "head": "low" }
```

`"low"` / `"high"` is the end of the **Y** axis, in world space. Confirm against
the model — render a side view and look at it through `preview.py`, never by
`Read`ing the PNG (see "Looking at the model" above).

The printed cues and the `end motion` line are the primary signal; the render is
only how you confirm them. When the numeric line already says the right end is
still, do not spend a screenshot re-checking it.

`build_one` then verifies the result rather than trusting it: it samples the
mesh at frame 0 and at the extreme of the wave, averages displacement over the
vertices in each end band, and warns when the head moved more than the tail,
naming the value to set.

## Phase 1b — Skinning must not squash the mesh

A prop that reads as *gepeng* / pinched when it swims is a skinning fault, not an
animation one. `skin()` weights every vertex against **every** bone (spine plus
fins) with a normalised inverse-distance falloff. Weighting to only the N nearest
bones tears the surface: two neighbouring vertices can pick disjoint bone pairs,
so a bend pulls them apart. Taking every bone guarantees neighbours share almost
all of their influence.

`weight_floor` (default **0.15**, world units) is the knob when a prop still
pinches — raise it to blend across more of the body, lower it toward rigid
binding on a very long thin one.

**Every vertex is capped to 4 influences and renormalised (`MAX_INFLUENCES`).**
This is not optional and not a quality knob. GTA's vertex format carries four
blend weights and four blend indices; a vertex with more influences exports with
the surplus silently dropped and the weights left summing to less than 1, so the
vertex is under-driven and the mesh sits near its rest pose. The symptom is
severe and misleading: **the prop spawns, the YCD is valid, the skeleton and the
clip agree, and the prop does not visibly move at all.** `skin()` prints how many
vertices needed the cap:

```
skin: 3862/3862 verts had >4 influences, capped to 4
```

Expect that line on every prop, because weighting against every bone genuinely
does exceed four influences everywhere. It is information, not a warning.

Fin bones are ordinary skinning candidates. They are parented to a spine bone
but pitched independently by `animate()`, so fin vertices weighted to the spine
are dragged along instead of flapping — the "hands" of a fish.

`build_one` prints a line per mesh and warns above 12%:

```
skin: 87/3862 verts (2.3%) compress >15% at f11 | 0 on fins
```

Some compression is correct and unavoidable: the *inside* of any bend must
shorten, and a strong tail sweep legitimately squashes the inner tail edge. Judge
the share, not a single vertex. If the warning fires, first raise
`weight_floor`; if one part is still dragged, give it its own bone (as `fins`
does) rather than softening the whole body.

Confirm visually with `preview.py` on a side-view render (see "Looking at the
model") — a smoothed bend and a still head are the things to look for.

## Phase 1c — Parts that should not follow the body: give them a bone

Softening the weights fixes tearing *within* the body, but a part that should
move on its own — an arm, a leg, a tentacle, a dangling limb — has nothing to
weight to, so `skin()` hands it to the spine and the body wave drags it. No
value of `weight_floor` fixes that; it needs a bone.

`limbs` adds mirrored pairs, one bone each, positioned by fraction of the body:

```json
{ "limbs": 2, "limb_y": 0.5, "limb_spread": 0.5, "limb_drop": 0.4,
  "limb_amp": 0.45, "limb_cycles": 1 }
```

| key | meaning |
|---|---|
| `limbs` | number of PAIRS (2 = four bones). **0 = off**, the default |
| `limb_y` | where the first pair sits, 0 = head end, 1 = tail end |
| `limb_spread` | half-span from the spine, as a fraction of body half-width |
| `limb_drop` | how far the tip falls below the spine, as a fraction of body span |
| `limb_amp` / `limb_cycles` | swing amplitude (radians) and beats per clip |

Pairs spread from `limb_y` to 0.8 of the span, so `limbs 2` puts one pair at
`limb_y` and one further back. Each pair is anchored to the nearest spine bone,
so it still rides the body wave. `skin()` weights `limb_*` automatically — no
extra step.

Tune it by looking: render two frames of the stroke and put them in one
`preview.py` call. If the limbs still look dragged rather than swung, move
`limb_spread` outward or raise `limb_amp`.

**The same move fixes any stubborn pinched spot.** When `check_skin` keeps
warning about one region after `weight_floor` is raised, give that region its own
bone instead of softening the whole body — a bone that follows the part is
cheaper than a weight that averages everything together.

Note the arms/legs still ship as rotation-only. `Trans*` flags and location
curves stay off, which is what keeps the YCD free of the channels that crash
CodeWalker (Phase 3).

## Phase 1d — Dome-shaped bodies: give the bell a bone

A horizontal spine chain models a **dome** as if it were a sausage lying across
it, so the dome shears sideways instead of pulsing. That is the jellyfish case:
measured on the kingjellyfish, `w->limb` over the bell (3473 verts) was
**0.0008** — the bell was untouched, held only by `spine_*` at mid-height.

`bell` adds one **vertical** bone up the dome's axis, driven by a slow pulse:

```json
{ "bell": true, "bell_z": 0.6, "bell_len": 0.4,
  "bell_amp": 0.12, "bell_cycles": 2 }
```

| key | meaning |
|---|---|
| `bell` | **off by default** |
| `bell_z` | where the bone starts, as a fraction of the Z span from the bottom (0.60 = the bell starts at 60% up, computed from the mesh's own Z range) |
| `bell_len` | how far up it reaches, same fraction of the Z span |
| `bell_amp` / `bell_cycles` | pulse amplitude (radians) and beats per clip — keep the count different from `cycles` so the bell does not lockstep with the tentacles |

`skin()` weights `bell_*` automatically, like `fins` / `limbs`. Verify with a
side render through `preview.py`: the bell should breathe in and out, not lean.

## Phase 2 — Animation (30 fps, integer frames)

RAGE reads animation at 30 fps. Source actions imported from glTF often run at
24 fps with sub-frame keys, which makes Sollumz's exporter emit hundreds of extra
keyframes.

```python
sc = bpy.context.scene
sc.render.fps = 30
sc.render.fps_base = 1.0
sc.frame_start = 0
sc.frame_end = N          # N frames -> duration = N / 30

# rebake so every frame gets a key
bpy.ops.nla.bake(frame_start=0, frame_end=N, step=1, only_selected=False,
                 visual_keying=True, use_current_action=True,
                 bake_types={'POSE'})

# then: drop scale curves (they crash CodeWalker), drop sub-frame keys, set LINEAR
```

Afterwards verify:
- keyframe count is uniform (e.g. every curve has `N+1` keys)
- **zero** `scale` fcurves — a glTF-imported action usually carries one per bone
- the mesh actually deforms — evaluate the mesh at frame 0 and frame N/2 and
  compare vertex positions. Expect displacement on the order of 5–15% of body
  length, not 0% and not multiples of body length. `build_prop.py` prints this
  percentage on every run.
- the action's frame range is now exactly `0 .. N`; duration and frame count are
  both derived from it, so a truncated range silently truncates the clip

## Phase 3 — Bone flags

Set `RotX/RotY/RotZ` on every bone. Add `TransX/TransY/TransZ` **only** on bones
that actually have a location fcurve with non-zero values.

```python
loc_bones = {fc.data_path.split('"')[1] for cb in channelbags(action)
             for fc in cb.fcurves
             if fc.data_path.endswith('.location')
             and max(abs(k.co[1]) for k in fc.keyframe_points) > 1e-6}

for b in arm.data.bones:
    b.bone_properties.flags.clear()
    names = ["RotX", "RotY", "RotZ"]
    if b.name in loc_bones:
        names += ["TransX", "TransY", "TransZ"]
    for n in names:
        b.bone_properties.flags.add().name = n
```

The root bone must be the only one with `parent is None`; Sollumz gives it tag 0
automatically.

## Phase 4 — Drawable structure

The armature object **is** the drawable. Meshes become drawable models.

```python
from bl_ext.user_default.sollumz.sollumz_properties import SollumType
from bl_ext.user_default.sollumz.tools.drawablehelper import convert_obj_to_model

arm.sollum_type = SollumType.DRAWABLE
for mesh in meshes:
    convert_obj_to_model(mesh)          # sets sz_lods HIGH
    mesh.name = f"{base}.model"
    mesh.parent = arm
```

Unparent the armature from any imported empty chain first, preserving its world
matrix — otherwise the drawable carries the empty's transform.

## Phase 5 — Textures (embedded, emissive)

Sollumz can write textures **into** the drawable, so no `.ytd` sidecar is needed.
Every working prop on the reference server ships embedded textures.

1. Auto-convert materials to a Sollumz shader, then **override the shader
   explicitly** — `autoconvertmaterials` picks the shader from the node names and
   can choose one without emissive support.

   **Shader choice: `emissive.sps`** (index 38). This is what the reference prop
   pack `prop_ikan` uses - 17 of its 23 drawables. It takes only a
   `DiffuseSampler` plus an `emissiveMultiplier` (default 1.1), so the model
   glows on its own without needing a light.

   | shader | textures | emissive? | used by |
   |---|---|---|---|
   | `default.sps` | Diffuse | no | 3 drawables in prop_ikan |
   | `normal.sps` | Diffuse + Bump | no | - |
   | **`emissive.sps`** | **Diffuse** | **yes (`emissiveMultiplier`)** | **17 of 23 in prop_ikan** |
   | `normal_spec.sps` | Diffuse + Bump + Spec | no | 4 in prop_ikan |
   | `normal_spec_emissive.sps` | Diffuse + Bump + Spec | yes | `rz_alien_fish` |

   Resolve a shader by hash when the printed name is opaque: `jenk("emissive.sps")`
   = `0x9D183303`, `jenk("normal_spec.sps")` = `0x14A780FD`.

2. Point every texture node at its **`.dds`** file, not the `.png`. Blender reads
   DXT5 DDS fine; export then measures 262144 B for a 512×512 DXT5 map.
3. Unpack any packed image, reload from the DDS, then re-pack — otherwise
   Sollumz warns "packed data is not in DDS format".
4. Set `node.texture_properties.embedded = True` on every texture node.
5. Fill `SpecSampler` too — emissive shaders expect it. A roughness map works.

Mesh UV layer must be named `UVMap 0` and a colour attribute `Color 1` must
exist, or Sollumz warns on every export.

### Vertex colour must be WHITE

**Every prop built with this skill gets a `Color 1` vertex colour attribute set
to RGB 255,255,255 (alpha 255) on every vertex, on every mesh.** This is a
standing requirement for this user's props, not an optional tweak.

**Why:** white vertex colour + an emissive shader is what makes a prop self-
illuminate and glow at night on their server. A dark or missing vertex colour
channel kills the glow even though the shader is correct.

```python
import bpy
ca = mesh.data.color_attributes.new(name="Color 1", type="BYTE_COLOR",
                                    domain="CORNER")
for i in range(len(ca.data)):
    ca.data[i].color = (1.0, 1.0, 1.0, 1.0)     # RGB 255,255,255 alpha 255
```

Use domain `CORNER` and type `BYTE_COLOR` - that is what the exporter writes into
the `Colour0` vertex attribute. On export the data block shows
`Colour0 255 255 255 255`; verify it that way rather than trusting the Blender side.

Set this on **every** mesh, before export. Do not skip it because a mesh already
has a colour attribute - check the values are white and rewrite them if not.

## Phase 6 — Clip dictionary

Hierarchy:

```
clip@<prop>                    (sollumz_clip_dictionary)
├── Animations                 (sollumz_animations)
│   └── <prop>                 (sollumz_animation)
└── Clips                      (sollumz_clips)
    └── <prop>                 (sollumz_clip)
```

| object | property | value |
|---|---|---|
| animation | `hash` | `<drawable name>` |
| animation | `action` | the baked action |
| animation | `target_id` | **armature data block** (`arm.data`) |
| animation | `target_id_type` | `ARMATURE` |
| clip | `hash` | `<drawable name>` |
| clip | `name` | `<drawable name>` (Sollumz prefixes `pack:/`) |
| clip | `duration` | `frame_count / 30` |
| clip | `animations[0]` | link to animation, `start_frame=0`, `end_frame=N` |

**Verify `target_id` resolves.** Sollumz's `get_data_obj()` walks
`bpy.data.objects` looking for `obj.data == target_id`. If the armature data
block was ever copied (`arm.data = arm.data.copy()`), `target_id` can point at an
orphaned datablock and export fails with:

```
AssertionError: The armature bone-map is required at this point
```

Fix by re-pointing `target_id` at the armature that is actually in the scene.

## Phase 7 — Archetype

- Archetype type `CBaseArchetypeDef` (Sollumz has no "Dynamic" type)
- `name`, `texture_dictionary`, `asset_name` = drawable name
- `clip_dictionary` = `clip@<drawable>`
- flags: set `flag10` and `flag20` only → `int(flags.total)` must read **524800**
- `lod_dist` 200 is the norm

## Phase 8 — Export

All three steps live in `build_prop.py`; run it whole.

The YDR and YTYP export as binary directly. The YCD **cannot** — Sollumz writes
only XML (`ycdexport.py` calls `clip_dict.write_xml`), so convert it with
`ycd_to_binary.py`, which calls CodeWalker's own writer (the same code path as
its GUI).

`export_ytyp_io` in NATIVE mode writes only the binary — no `.ytyp.xml` is
produced, so never make a checker depend on one.

## Phase 9 — Verify before shipping

`verify_prop.py <export-dir> <prop>` reads the **binary** files back with
CodeWalker and checks all of it. Add `--static` for a static build (flags 0, no
clip, no YCD). Expected values:

| check | animated | static |
|---|---|---|
| all magic | `RSC7` | `RSC7` |
| ytyp `flags` | `524800` | `0` |
| ytyp `clipDictionary` hash | `jenk("clip@<prop>")` | absent |
| ytyp `name` hash | `jenk("<prop>")` | `jenk("<prop>")` |
| ydr skeleton bones | matches the rig | 0 (empty drawable) or rigged |
| ydr textures | one Diffuse + Bump (+ Spec) per material, each embedded DXT1/DXT5 (512×512 DXT5 = 262144 B; a 2048×1024 DXT1 map is legitimate) | same |
| ydr shader hash | `jenk("emissive.sps")` = `0x9D183303` | any |
| ydr vertex colour | every geometry has `Colour0` = `255 255 255 255` | same |
| ycd clip hash / animation hash | `<prop>` | no YCD |
| ycd frame count | `N+1` | — |
| ycd duration | `N/30` | — |
| ycd bone tracks | at least one; only animated bones | — |
| ycd scale channels | **zero** | — |
| ycd tracks used | only 0 (bone position) and 1 (bone rotation) | — |

The Colour0 offset is computed from each geometry's actual vertex layout, so
skinned (BlendWeights/BlendIndices before Normal) and unskinned geometries are
both read correctly.


## Troubleshooting

| symptom | cause | fix |
|---|---|---|
| context hits ~500k in one session | a render PNG was `Read` directly, or `get_viewport_screenshot` was called without `max_size` | run `preview.py` and Read the JPEG; use `max_size: 320` |
| `Blocked: <file> is <N> KB` on a Read | `img_guard.py` refused an image over 80 KB under `C:\proppropan` | run the `preview.py` command it printed, then Read the `_prev.jpg` |
| prop spawns, never moves | clip hash ≠ drawable name | rename clip + animation hash to the drawable name |
| **prop spawns but does NOT move at all, though it moved before** | vertices carried >4 bone influences, so the exporter dropped the surplus and left weights summing <1 — the mesh sits at rest pose | `skin()` must cap to `MAX_INFLUENCES` (4) and renormalise; check the log line `N/M verts had >4 influences, capped to 4`. A valid YCD, matching skeleton and ARMATURE binding all pass while this is broken |
| **prop looks gepeng / pinched while swimming** | skinning tears at the bend — neighbours picking different bone pairs | raise `weight_floor` in `_build.json`, then rebuild; see Phase 1b |
| **a fin / limb is dragged instead of moving** | that part has no bone, or its vertices are weighted to the spine | set `limbs` (or `fins`); see Phase 1c — `skin()` already weights `fin_*` and `limb_*` automatic |
| `check_skin` warns about one region every rebuild | that region needs its own bone, not a softer weight | add a limb (Phase 1c) rather than raising `weight_floor` further |
| **prop waves its HEAD, tail stays stiff** | `rig_static` picked the wrong end as the head, so the static root landed on the tail | read the `head cues` line `build_prop.py` prints; if it disagrees with the model, set `"head": "low"` or `"high"` in `_build.json` and rebuild |
| export dies with a bare `AssertionError` in `szio/.../drawable.py`, `assert len(bones_by_parent[-1]) == 1` | rig has more than one root bone | add one static `root` above them (Phase 1 step 4) |
| `RuntimeError: unexpected flags 524800, expected 524800` | `arch.flags.total` is a **string** in Sollumz | compare `int(arch.flags.total)` |
| `bpy_prop_collection: attribute "clear" not found` on `color_attributes` | Blender has no `clear()` on that collection | `remove()` each attribute in a loop |
| `Operator bpy.ops.object.mode_set.poll() Context missing active object` | after `wm.open_mainfile` the active object belongs to a dead context | enter edit mode inside `temp_override` and `select_set` first |
| export fails: "armature bone-map is required" | `target_id` points at a copied/orphaned armature datablock | re-point `target_id` at the live armature |
| export aborts: "no Sollumz materials" | mesh has no Sollumz shader material | convert materials first |
| limbs fly apart after export | `transform_apply` was run on the armature | rebuild from a clean file; never apply scale to a rig |
| Sollumz warns "not in DDS format" | packed image still holds PNG bytes | unpack, reload from `.dds`, re-pack |
| animation truncated in CodeWalker | duration wrong or fps ≠ 30 | duration `= frame_count / 30`, fps 30 |
| YCD is tiny/empty | duplicate animation or clip objects | one animation and one clip only |
| `IndexError` on `window_manager.windows[0]` / no `VIEW_3D` area | script ran in headless `blender --background` with the old GUI-only `_override` | the installed scripts import `prop_env.override`; never redefine `_override` in a copy |
| `RuntimeError: Sollumz is not registered` | Blender ran with `--factory-startup` | run without it, Sollumz registers from user prefs; `prop_env.ensure_sollumz()` retries explicitly first |
| static prop: `unexpected static flags`, or a clip dict appears | ran `build_prop.py` instead of `build_static.py` | static builds use `build_static.py` and `verify_prop.py ... --static` |
| dome bell leans instead of pulsing | spine chain is driving a dome | set `bell` + `bell_z` / `bell_len` (Phase 1d) |
| **prop visibly reverses / stutters mid-spin** | quaternion sign flip: `mathutils` normalises to `w >= 0`, so an explicit 180° key is stored negated and LINEAR interpolation crosses the pole | key the spin on **every frame** from a continuous angle, or run `_unroll_quaternions` on the action — `build_prop.py` does the latter before bake. Check with: unwrap `2*atan2` over the YCD values and require 0 reversals |
| prop does not move at all, YCD has only `StaticQuaternion` | bone was keyed with **euler** — Sollumz's clip writer only understands quaternion channels | set the spinner bone `rotation_mode = "QUATERNION"` and key `rotation_quaternion` |
| spin goes end over end instead of turning on its vertical axis | euler keyed on the wrong local axis: a bone's local **Y** runs head→tail, so a bone pointing world +Z spins about world Z only via local **Y** | key `rotation_euler` component 1 (Y), or use a quaternion about `(0, 1, 0)` |
| **ped's heading flips / player turns around when an emote plays** | root bone rotates: `SKEL_ROOT` rest is `diag(-1,-1,1)` and Sollumz multiplies the still pose by it, shipping a 180° Z root | `build_ped.py` neutralises the root track after export; `verify_prop.py --ped` fails if it returns |
| ped clip missing entire limbs / only half the skeleton moves | animation baked with `only_selected` over just the mapped bones | `build_ped.py` selects every target bone before `nla.bake`; check the `[map]` count |

## Isolating a failure

When the prop still does not animate, build two throwaway props before touching
the real one. Both take minutes and split the problem cleanly:

1. **Cube, 1 bone, Z-spin 360° over 30 frames** through the same pipeline.
   - moves → the pipeline is correct; the fault is in the rig or action
   - still → the pipeline is wrong
2. **The real rig, action replaced by a single root-bone spin.**
   - moves → the rig is fine; the fault is in the original action
   - still → the rig cannot be exported as-is

Deploy each into its own folder under the props directory. Do not test by
overwriting the user's prop. Both are just another `_build.json` — no new script.

## Testing a rig change without wrecking a good export

While iterating on `amp`, `ramp`, `weight_floor` or `limbs`, copy the source blend
to a scratch folder and point `$FIVEM_PROP_JSON` at a `_build.json` there. The
existing `export/` stays untouched until the numbers and the render both look
right, and only then is the real prop rebuilt.

`rig_static` is imported by name, and Blender's Python keeps the **first** import
for the life of the process. After editing it, drop the cached module or the
build silently runs the old code — the symptoms are identical numbers and no
effect from a new config key:

```python
import sys
sys.modules.pop("rig_static", None)
```

Do this after every edit to `rig_static.py`, and again after `wm.open_mainfile`.