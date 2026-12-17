# EL4CTEO blender-skills — 28-skill router for prop work

Read this once at the start of Phase 0. It is the cheap index of every skill in
the installed EL4CTEO pack (`~/.claude/skills/<name>/SKILL.md`).
This index is only for routing: do **not** open all 28 specialist `SKILL.md`
files up front. Open each specialist's file **on demand**, when its stage is
actually reached (or when a problem in that domain appears). A normal prop opens
4-7 specialist docs over the whole job, never all 28.

| Skill | Load when | Skip when |
|---|---|---|
| `blender-core` | Always — first file to read; inspect build, run tools, plan handoffs | never |
| `blender-scene-setup` | Before export: audit transforms, units, collections, links, libraries | never for a prop (quick check) |
| `blender-hardsurface-modeling` | Hard-surface / mechanical prop: bevel, boolean, normals stack | organic mesh only |
| `blender-sculpting` | Organic forms, multires detail | hard-surface / simple mesh |
| `blender-retopology-uv` | Retopo, unwrap, pack, texel density | UVs already good and no retopo needed |
| `blender-pbr-materials` | New materials, painted surfaces, wear, decals | material already authored and imported |
| `blender-texture-baking` | Bake normals, AO, curvature, IDs, packed maps | source already ships final maps |
| `blender-geometry-nodes` | Procedural modifiers / repeated detail from JSON | static hand-authored mesh |
| `blender-gaussian-splats` | PLY/SPZ scans, native 5.3 splats | normal mesh props (most props) |
| `blender-character-rigging` | Build rig, bind meshes, test joint deformation | unrigged or pre-rigged prop |
| `blender-facial-shapekeys` | Expression/viseme shape keys | props animated with bones only |
| `blender-animation` | Retarget, bake actions, test loop boundaries | static prop or action already baked |
| `blender-clothing` | Clothing fit, weight transfer, penetration | not a garment |
| `blender-hair-grooming` | Hair/fur cards or groom | not hair/fur |
| `blender-game-optimization` | Measure geometry/texture budgets, build/compare LODs | first-pass blockout |
| `blender-export-pipelines` | Export FBX/GLB/USD and verify imported mesh, skin, motion | only if the prop's own game export is not Sollumz |
| `blender-camera-framing` | Camera fit/audit, safe areas | no preview camera needed |
| `blender-lighting-lookdev` | Light setup, HDRI, turntable preview | no look-dev render needed |
| `blender-rendering` | Stills/sequences with EEVEE, Cycles or Workbench | no render needed |
| `blender-compositing` | Effect stack, plate, removable grade | no compositing pass |
| `blender-stylized-npr` | Cel bands, contours, ink, Grease Pencil line art | realistic/PBR-only prop |
| `blender-environment-kits` | Terrain, scatter prototypes, modular seams | standalone prop (not a kit) |
| `blender-weather-fx` | Sky, fog, precipitation, wet surfaces, lightning | no weather/environment effect |
| `blender-simulation` | Rigid body, cloth, fluids, caches | baked clip only (no simulation) |
| `blender-video-editing` | Clip editor, sound, camera solve | stills or mesh-only prop |
| `blender-addon-development` | Building/checking a Blender extension | normal prop job |
| `blender-pipeline-automation` | Batch folder conversion/audit with per-file JSON | single prop with the fivem CLI |
| `blender-asset-qa` | Always near the end: topology, UVs, weights, missing textures, multi-angle previews | never (final QA gate) |

## Typical prop sets

| Prop type | Load |
|---|---|
| Static mesh prop | `blender-core`, `blender-scene-setup`, `blender-hardsurface-modeling` or `blender-sculpting`, `blender-pbr-materials`, `blender-asset-qa` |
| Rigged + animated prop | above + `blender-character-rigging`, `blender-animation`, `blender-game-optimization` |
| Imported asset / existing textures | `blender-core`, `blender-scene-setup`, `blender-retopology-uv` (only if UVs need work), `blender-pbr-materials`, `blender-asset-qa` |
| FX / smoke / weather prop | `blender-core`, `blender-scene-setup`, `blender-geometry-nodes`, `blender-pbr-materials`, `blender-animation`, `blender-weather-fx`, `blender-asset-qa` |

## Efficiency rules

- Read this router and `blender-core` **once** per prop; then open a specialist
  `SKILL.md` lazily when its stage starts. A row whose "Skip when" matches is
  never opened.
- Work the model in one live-Blender pass (model -> UV -> material -> rig ->
  animation -> viewport check), save once, then run the headless conversion
  once. Do not rebuild the model between small parameter tweaks.
- Use `blender-asset-qa` + `blender-export-pipelines` as the final gate, plus
  this skill's own `verify_prop.py`; do not duplicate the same checks.
- Preview with `preview.py` (one contact sheet) — never `Read` a raw render.
