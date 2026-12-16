# fivem-animated-prop — agent bridge

This repository is an agent skill for building FiveM / GTA V props with Sollumz, headless.
`SKILL.md` is the source of truth: rules, build phases, troubleshooting.

Trigger it for anything that touches a prop: `_sollumz.blend`, `_build.json`, Sollumz,
`.ydr`/`.ytyp`/`.ycd`, a prop that spawns but does not animate, a static weapon/sign/structure
prop, or importing an existing GTA V model.

## Run it

```bash
python scripts/fivem_prop_cli.py status
python scripts/fivem_prop_cli.py build --blend <prop>_sollumz.blend --prop <prop>
python scripts/fivem_prop_cli.py verify --dir <prop>/export --prop <prop>
python scripts/fivem_prop_cli.py collision --blend <prop>_sollumz.blend --prop <prop> --set collision=true
```

Requirements: Blender with the Sollumz extension, .NET 8, a Python with `pythonnet` + `Pillow`,
and `CodeWalker.Core.dll` in `.cwlibs/`. Every path can be overridden with `--blender`,
`--python`, `--cwlib` or `FIVEM_PROP_BLENDER` / `FIVEM_PROP_PYTHON` / `FIVEM_PROP_CWLIB_DIR`.

## Non-negotiable rules

| Rule | Why |
|---|---|
| Clip `hash` = drawable name, never `<name>_anim` | the game looks the clip up by drawable name |
| Clip `name` = `pack:/<drawable>`, no `.clip` suffix | the Cfx docs are wrong for props |
| `clipDictionary` = `clip@<drawable>` | matches the shipped ytyp |
| Archetype flags **524800** animated / **0** static | never flag18 Dynamic |
| `Trans*` bone flags only on bones with location keys | excess flags stop a rig from animating |
| Never `transform_apply` on the armature | limbs fly apart |
| Exactly one root bone | Sollumz asserts a single root |
| Max 4 bone influences per vertex | surplus is dropped and the prop sits at rest pose |
| Binary only: `.ydr`, `.ytyp`, `.ycd` | Sollumz writes YCD only as XML |
| White `Color 1` vertex colour on every mesh | white + emissive = glow at night |
| Embedded collision needs `physicsDictionary` = drawable name and `flags: world` | the bound is ignored, or the prop falls through the map |
| Never read a render directly — run `preview` first | a raw 900x420 PNG is ~456k context tokens |

## Working on this repository

`SKILL.md` is canonical; `AGENTS.md` and `CLAUDE.md` are thin bridges, not copies. `pipeline/`
holds the Sollumz scripts, `scripts/fivem_prop_cli.py` is the only entry point, and
`scripts/fivem_prop_driver.py` runs inside Blender. When a rule changes, edit `SKILL.md` first.
