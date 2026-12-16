# fivem-animated-prop

Agent skill for building FiveM / GTA V props with Sollumz, headless. `SKILL.md` is canonical; this
file is the short form for sessions that only load project memory.

## Install

```
git clone https://github.com/RayesRP/fivem-animated-prop.git ~/.claude/skills/fivem-animated-prop
```

Claude Code reads the `name` and `description` frontmatter in `SKILL.md` and loads the skill when a
prop task matches. For a single project, clone into `.claude/skills/fivem-animated-prop`.

## Run it

```bash
python scripts/fivem_prop_cli.py status
python scripts/fivem_prop_cli.py build --blend <prop>_sollumz.blend --prop <prop>
python scripts/fivem_prop_cli.py verify --dir <prop>/export --prop <prop>
python scripts/fivem_prop_cli.py collision --blend <prop>_sollumz.blend --prop <prop> --set collision=true
```

Collision: `--set collision=true` (or a dict: `mode`, `max_boxes`, `obb`,
`smart_cylinder`, `filter_redundant`, `material`, `flags`) adds an AutoCol-style
embedded bound to any build, and `collision` re-exports a finished prop with it.
The archetype `physicsDictionary` must equal the drawable name and `flags` must be
`world`, or the game ignores the bound / drops the prop through the map.

Needs Blender + the Sollumz extension, .NET 8, a Python with `pythonnet` + `Pillow`, and
`CodeWalker.Core.dll` in `.cwlibs/`.

## Non-negotiable rules

Clip `hash` is the drawable name and the clip `name` is `pack:/<drawable>` with no `.clip`
suffix; `clipDictionary` is `clip@<drawable>`; archetype flags are **524800** animated and **0**
static, never flag18 Dynamic; `Trans*` bone flags only on bones that carry location keys; never
`transform_apply` the armature; exactly one root bone; at most 4 bone influences per vertex;
everything ships binary; every mesh needs a white `Color 1` vertex colour.

Never read a render directly — run `python scripts/fivem_prop_cli.py preview --images <png>` and
read the JPEG it prints. A raw 900x420 render is ~456k context tokens.
