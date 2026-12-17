# fivem-animated-prop

Agent skill for building FiveM / GTA V props with **Sollumz** — model the prop first in the user's
live Blender with the [`blender-skills`](https://github.com/EL4CTEO/blender-skills) pack
(BlenderMCP / EL4CTEO live bridge), then convert the scene headlessly. Animated props get a rig, a
skeletal clip (YCD) and embedded emissive textures; static props get a drawable and an archetype.
Any prop can also ship an automatic **embedded collision** bound (AutoCol-style boxes and
cylinders, inside the YDR - no `.ybn`). Everything ships as binary RSC7 the game accepts on the
first try.

Every value encoded in this skill was verified against props that demonstrably animate on a live
server (`rz_alien_fish`, `rz_mountfish`, `cathwalk`, `watermelon`).

---

## What is in here

| Path | Purpose |
|---|---|
| `SKILL.md` | The skill: rules, phases, troubleshooting, quick reference |
| `scripts/fivem_prop_cli.py` | Entry point — every command goes through it |
| `scripts/fivem_prop_driver.py` | Blender side: runs inside `blender --background` |
| `pipeline/` | The actual Sollumz pipeline (build, rig, verify, DDS, ped clips, auto collision) |
| `reference/` | Trimmed XML from props that animate on a live server + annotated README + `blender-skills-index.md` (all 28 EL4CTEO skills router) |
| `reference/blender-skills-index.md` | Cheap 28-skill router: load only the specialists a prop's stages need |
| `AGENTS.md`, `CLAUDE.md` | Bridges for AGENTS.md runtimes and Claude Code |
| `install.ps1`, `install.sh` | Copies the skill into every agent home |

## Requirements

- **BlenderMCP** connected to the live Blender GUI for Phase 0 live modelling
- **[`EL4CTEO/blender-skills`](https://github.com/EL4CTEO/blender-skills) pack** installed at
  `~/.claude/skills/` (28 skills + tools):

  ```powershell
  git clone https://github.com/EL4CTEO/blender-skills.git "$env:TEMP\blender-skills"
  & "$env:TEMP\blender-skills\install\install.ps1" -Agent claude,agents -Scope user
  ```

  Start at `blender-core/SKILL.md`.

- **Blender 4.2+ with the Sollumz extension** installed and enabled (Sollumz 2.8.x verified)
- **.NET 8 runtime** (CodeWalker)
- **Python with `pythonnet` and `Pillow`** — `pip install pythonnet pillow`
- **CodeWalker.Core.dll** (+ its dependencies) in `.cwlibs/` beside `SKILL.md`

The CLI auto-detects Blender under `C:\Program Files\Blender Foundation` and on `PATH`, and
picks the first Python that can import `pythonnet` and `PIL`. Override with `--blender`,
`--python`, `--cwlib`, or the environment variables `FIVEM_PROP_BLENDER`, `FIVEM_PROP_PYTHON`,
`FIVEM_PROP_CWLIB_DIR`.

## Commands

```bash
python scripts/fivem_prop_cli.py status            # Blender, Sollumz, pythonnet, CodeWalker

python scripts/fivem_prop_cli.py build --blend <prop>_sollumz.blend --prop <prop>
python scripts/fivem_prop_cli.py build-static --blend <prop>_sollumz.blend --prop <prop>
python scripts/fivem_prop_cli.py rig --blend <prop>_sollumz.blend --prop <prop> --preview <prop>/_look/side.png
python scripts/fivem_prop_cli.py collision --blend <prop>_sollumz.blend --prop <prop> --config collision.json

python scripts/fivem_prop_cli.py verify --dir <prop>/export --prop <prop>
python scripts/fivem_prop_cli.py verify --dir <prop>/export --prop <prop> --static
python scripts/fivem_prop_cli.py ycd-to-binary --in <prop>/export/clip@<prop>.ycd.xml
python scripts/fivem_prop_cli.py preview --images <prop>/_look/_axis.png
python scripts/fivem_prop_cli.py import --asset model.ydr --save <prop>/<prop>_sollumz.blend
```

Build flags: `--set key=value` for any `_build.json` key, `--config file.json` to merge a whole
file, `--use-existing` to start from the `_build.json` beside the blend, `--out` / `--tex-dir` to
relocate the export and texture folders, `--scratch` to build on a copy under
`.fivem_scratch/<prop>` so the project stays untouched.

## Download (no git)

| Asset | What it is |
|---|---|
| [fivem-animated-prop-skill-1.0.0.zip](https://github.com/RayesRP/fivem-animated-prop/releases/download/v1.0.0/fivem-animated-prop-skill-1.0.0.zip) | The whole skill — `SKILL.md`, `scripts/`, `pipeline/`, `reference/`, agent bridges, installers |
| [fivem-codewalker-cwlibs.zip](https://github.com/RayesRP/fivem-animated-prop/releases/download/v1.0.0/fivem-codewalker-cwlibs.zip) | CodeWalker runtime (`CodeWalker.Core.dll`, FreeImage, nvtt, SharpDX, TeximpNet) for the YCD conversion and the verify gate |

```
unzip fivem-animated-prop-skill-1.0.0.zip -d ~/.agents/skills/fivem-animated-prop
unzip fivem-codewalker-cwlibs.zip      -d ~/.agents/skills/fivem-animated-prop/.cwlibs
```

Release page: [v1.0.0](https://github.com/RayesRP/fivem-animated-prop/releases/tag/v1.0.0)

## Install

Windows:

```powershell
git clone https://github.com/RayesRP/fivem-animated-prop.git "$env:TEMP\fivem-animated-prop"
& "$env:TEMP\fivem-animated-prop\install.ps1"
```

macOS / Linux:

```sh
git clone https://github.com/RayesRP/fivem-animated-prop.git /tmp/fivem-animated-prop
sh /tmp/fivem-animated-prop/install.sh
```

Targets: `~/.agents/skills/fivem-animated-prop` (DeepSeek Harness and other `.agents` runtimes),
`~/.claude/skills/fivem-animated-prop` (Claude Code), `~/.codex/skills/fivem-animated-prop`
(Codex). A `.cwlibs/` folder already present in the source tree is copied along, and an existing
`.cwlibs/` in the target is preserved.

**Codex** has no skill loader; it reads `AGENTS.md`. Add one line to `~/.codex/AGENTS.md`:

```markdown
When a task involves a FiveM or GTA V prop, Sollumz, YDR/YTYP/YCD or .blend files, read
~/.codex/skills/fivem-animated-prop/SKILL.md before acting.
```

## The rules that matter

| Rule | Why |
|---|---|
| Clip `hash` = drawable name, never `<name>_anim` | the game looks the clip up by drawable name |
| Clip `name` = `pack:/<drawable>`, no `.clip` suffix | verified against working props; the Cfx docs are wrong for props |
| `clipDictionary` = `clip@<drawable>` | matches its shipped ytyp |
| Archetype flags **524800** animated / **0** static | never flag18 Dynamic — no working prop sets it |
| `Trans*` bone flags only on bones with location keys | excess Trans flags stopped a 177-bone rig from animating |
| Never `transform_apply` on the armature | rescales rest pose but not the action, limbs fly apart |
| Exactly **one** root bone | Sollumz asserts a single root |
| Max **4** bone influences per vertex, renormalised | surplus is silently dropped, weights sum < 1, prop sits at rest pose |
| Binary only: `.ydr`, `.ytyp`, `.ycd` | Sollumz writes YCD only as XML — convert it |
| White `Color 1` vertex colour on every mesh | white + emissive shader = the prop glows at night |

Full workflow, phases and troubleshooting: [SKILL.md](SKILL.md).

## License

MIT.