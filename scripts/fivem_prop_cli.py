#!/usr/bin/env python3
"""Command line entry point for the fivem-animated-prop skill.

Replaces the Node runner and the DSH tool wrappers with a plain CLI, so the whole
Sollumz pipeline works from any agent runtime that can run a shell command.

Blender-side work goes through scripts/fivem_prop_driver.py; the smaller steps
(ycd conversion, binary verification, preview downscale) are plain Python and run
against a Python that has pythonnet + Pillow.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
PIPELINE_DIR = SKILL_ROOT / "pipeline"
DRIVER = SKILL_ROOT / "scripts" / "fivem_prop_driver.py"
MAGIC_EXTS = {".ydr", ".ytyp", ".ycd", ".yft", ".ybn", ".ymap", ".ytd"}
DEFAULT_TIMEOUT_MS = 600000
DEFAULT_MAX_OUTPUT = 40000


def clip(text, limit):
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    tail = limit - head
    omitted = len(text) - limit
    return text[:head] + "\n... <" + str(omitted) + " characters omitted> ...\n" + text[-tail:]


def find_blender(explicit):
    if explicit:
        return explicit
    env = os.environ.get("FIVEM_PROP_BLENDER", "").strip()
    if env:
        return env
    if os.name == "nt":
        base = Path("C:/Program Files/Blender Foundation")
        if base.is_dir():
            installs = [d for d in base.iterdir() if d.is_dir() and d.name.startswith("Blender")]
            for directory in sorted(installs, key=lambda d: d.name, reverse=True):
                exe = directory / "blender.exe"
                if exe.is_file():
                    return str(exe)
    found = shutil.which("blender")
    if found:
        return found
    raise SystemExit(
        "blender not found. Install Blender with the Sollumz extension, or set "
        "FIVEM_PROP_BLENDER=/path/to/blender."
    )


def _can_import(python, modules):
    try:
        result = subprocess.run(
            [python, "-c", "import " + ",".join(modules)],
            capture_output=True, timeout=30, text=True,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def find_python(explicit, need_pythonnet=False):
    if explicit:
        return explicit
    env = os.environ.get("FIVEM_PROP_PYTHON", "").strip()
    if env:
        return env
    want = ["pythonnet", "PIL"] if need_pythonnet else ["PIL"]
    for candidate in [sys.executable, "python", "python3"]:
        if candidate and _can_import(candidate, want):
            return candidate
    raise SystemExit(
        "no Python with " + " + ".join(want) + " found. Install them with "
        "pip install pythonnet pillow, or set FIVEM_PROP_PYTHON=/path/to/python."
    )


def find_cwlib(explicit):
    """Folder holding CodeWalker.Core.dll and its dependencies."""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("FIVEM_PROP_CWLIB_DIR", "").strip()
    if env:
        candidates.append(Path(env))
    candidates.append(SKILL_ROOT / ".cwlibs")
    candidates.append(SKILL_ROOT / "reference" / ".cwlibs")
    for candidate in candidates:
        if (candidate / "CodeWalker.Core.dll").is_file():
            return str(candidate)
    return None


def run_process(command, timeout_ms, env=None):
    limit = DEFAULT_MAX_OUTPUT
    try:
        completed = subprocess.run(
            command, capture_output=True, timeout=timeout_ms / 1000.0,
            env=env, text=True, errors="replace",
        )
    except subprocess.TimeoutExpired as error:
        captured = clip((str(error.stdout or "") + "\n" + str(error.stderr or "")).strip(), limit)
        raise SystemExit(Path(command[0]).name + " timed out after " + str(timeout_ms) + " ms\n" + captured)
    log = clip((completed.stdout or "") + "\n" + (completed.stderr or ""), limit).strip()
    return completed.returncode, log


def run_blender_job(op, job, args):
    blender = find_blender(args.blender)
    cwlib = find_cwlib(args.cwlib)
    work = Path(tempfile.mkdtemp(prefix="fivem-prop-"))
    try:
        full = dict(job)
        full["op"] = op
        full["pipelineDir"] = str(PIPELINE_DIR)
        if cwlib:
            full["cwlibDir"] = cwlib
        if job.get("configObject") is not None:
            cfg_path = work / "config.json"
            cfg_path.write_text(json.dumps(job["configObject"]), encoding="utf-8")
            full["configJson"] = str(cfg_path)
            full.pop("configObject", None)
        result_path = work / "result.json"
        full["outResult"] = str(result_path)
        job_path = work / "job.json"
        job_path.write_text(json.dumps(full), encoding="utf-8")

        command = [blender]
        if job.get("blend"):
            command.append(str(job["blend"]))
        command += [
            "--background", "--disable-autoexec", "--python-exit-code", "1",
            "--python", str(DRIVER), "--", "--job", str(job_path),
        ]
        code, log = run_process(command, args.timeout_ms)
        if not result_path.is_file():
            raise SystemExit("Blender produced no driver result (exit " + str(code) + ").\n" + log)
        driver = json.loads(result_path.read_text(encoding="utf-8"))
        driver["code"] = code
        driver["log"] = log
        return driver
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_pipeline_script(script, argv, args, need_pythonnet):
    python = find_python(args.python, need_pythonnet=need_pythonnet)
    env = dict(os.environ)
    cwlib = find_cwlib(args.cwlib)
    if cwlib:
        env["FIVEM_PROP_CWLIB_DIR"] = cwlib
    env["FIVEM_PROP_PIPELINE_DIR"] = str(PIPELINE_DIR)
    return run_process([python, str(PIPELINE_DIR / script), *argv], args.timeout_ms, env)


def list_artifacts(directory, limit=300):
    found = []
    for path in sorted(directory.rglob("*")):
        if len(found) >= limit:
            break
        if not path.is_file():
            continue
        magic = None
        if path.suffix.lower() in MAGIC_EXTS:
            try:
                with path.open("rb") as handle:
                    raw = handle.read(8)
                magic = "".join(chr(b) if 32 <= b <= 126 else "?" for b in raw)
            except OSError:
                magic = None
        found.append({"path": str(path), "bytes": path.stat().st_size, "magic": magic})
    return found


def parse_build_log(log):
    highlights = {}

    def grab(key, pattern, names, cast=float):
        match = re.search(pattern, log)
        if match:
            highlights[key] = {name: cast(value) for name, value in zip(names, match.groups())}

    grab("headCues",
         r"head cues:\s*low\s+width ([0-9.]+) density ([0-9.]+)/u\s+high\s+width ([0-9.]+) density ([0-9.]+)/u",
         ["lowWidth", "lowDensity", "highWidth", "highDensity"])
    grab("skinCap", r"skin: (\d+)/(\d+) verts had >4 influences", ["capped", "total"], int)
    grab("maxDisplacement",
         r"max displacement 0->(\d+): ([0-9.]+) \(([0-9.]+)% of body\)",
         ["frame", "amount", "pct"])
    match = re.search(r"keyframe counts per curve: (\[[^\]]*\])", log)
    if match:
        highlights["keyframeCounts"] = match.group(1)
    match = re.search(r"archetype (\S+): flags (\d+)", log)
    if match:
        highlights["archetype"] = {"prop": match.group(1), "flags": int(match.group(2))}
    match = re.search(r"clip hash: (\S+) \| name: (\S+) \| duration: ([0-9.]+)", log)
    if match:
        highlights["clip"] = {"hash": match.group(1), "name": match.group(2),
                              "duration": float(match.group(3))}
    grab("endMotion", r"end motion: head ([0-9.]+) vs tail ([0-9.]+) \(([0-9]+)% of tail\)",
         ["head", "tail", "pct"])
    grab("skinCompression",
         r"skin: (\d+)/(\d+) verts \(([0-9.]+)%\) compress >15% at f(\d+)",
         ["verts", "total", "pct", "frame"])
    warnings = []
    for marker in (
        "WARNING: the HEAD moves more than the tail",
        "WARNING: keyframe counts are not uniform",
        "WARNING: scale curves were present",
        "WARNING: much of the mesh pinches on the bend",
    ):
        if marker in log:
            warnings.append(marker.replace("WARNING: ", ""))
    if warnings:
        highlights["warnings"] = warnings
    return highlights


def emit(value):
    print(json.dumps(value, indent=2))


def parse_sets(pairs):
    overrides = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise SystemExit("--set expects key=value, got " + repr(pair))
        key, raw = pair.split("=", 1)
        try:
            overrides[key.strip()] = json.loads(raw)
        except json.JSONDecodeError:
            overrides[key.strip()] = raw
    return overrides


def build_config(args, blend):
    base = {}
    if args.use_existing:
        existing = blend.parent / "_build.json"
        if not existing.is_file():
            raise SystemExit(str(existing) + " does not exist")
        base = json.loads(existing.read_text(encoding="utf-8"))
    config = dict(base)
    config.update(parse_sets(args.set))
    config["prop"] = args.prop
    config["blend"] = str(blend)

    out_dir = Path(args.out or config.get("out") or "export")
    if not out_dir.is_absolute():
        out_dir = blend.parent / out_dir
    config["out"] = str(out_dir)

    tex = args.tex_dir if args.tex_dir is not None else config.get("tex_dir")
    if tex:
        tex_dir = Path(tex)
        if not tex_dir.is_absolute():
            tex_dir = blend.parent / tex_dir
        config["tex_dir"] = str(tex_dir)
    else:
        default_tex = blend.parent / "textures"
        if default_tex.is_dir():
            config["tex_dir"] = str(default_tex)
        else:
            config.pop("tex_dir", None)
    return config


def prepare_scratch(config, root):
    directory = root / config["prop"]
    directory.mkdir(parents=True, exist_ok=True)
    blend_copy = directory / Path(config["blend"]).name
    shutil.copyfile(config["blend"], blend_copy)
    rewritten = dict(config)
    rewritten["blend"] = str(blend_copy)
    rewritten["out"] = str(directory / "export")
    rewritten["scratch"] = str(directory)
    tex_dir = config.get("tex_dir")
    if tex_dir and Path(tex_dir).is_dir():
        tex_copy = directory / "textures"
        tex_copy.mkdir(parents=True, exist_ok=True)
        for entry in Path(tex_dir).iterdir():
            if entry.is_file():
                shutil.copyfile(entry, tex_copy / entry.name)
        rewritten["tex_dir"] = str(tex_copy)
    return rewritten


def require_prop(args):
    if not args.prop or not args.prop.strip():
        raise SystemExit("--prop is required (the drawable / archetype / clip name)")
    return args.prop.strip()


def require_blend(args):
    blend = Path(args.blend)
    if not blend.is_file():
        raise SystemExit("--blend does not exist: " + str(blend))
    if blend.suffix.lower() != ".blend":
        raise SystemExit("--blend must be a .blend file")
    return blend.resolve()


def cmd_status(args):
    driver = run_blender_job("status", {}, args)
    try:
        python = find_python(args.python, need_pythonnet=True)
        python_data = {"executable": python, "pythonnet": True, "pillow": True}
    except SystemExit as error:
        python_data = {"executable": None, "error": str(error)}
    emit({
        "available": bool(driver.get("ok")) and python_data.get("executable") is not None,
        "blender": driver.get("data") or {},
        "python": python_data,
        "cwlib": find_cwlib(args.cwlib) or "",
        "skillRoot": str(SKILL_ROOT),
        "log": driver.get("log", ""),
    })
    return 0 if driver.get("ok") else 1


def cmd_import(args):
    job = {"importPath": str(Path(args.asset).resolve())}
    if args.save:
        job["savePath"] = str(Path(args.save).resolve())
    driver = run_blender_job("import", job, args)
    if not driver.get("ok"):
        raise SystemExit("import failed: " + str(driver.get("error")) + "\n"
                         + str(driver.get("traceback", "")) + "\n" + str(driver.get("log", "")))
    emit({"imported": driver.get("data"), "log": driver.get("log", "")})
    return 0


def build_op(args, op):
    prop = require_prop(args)
    blend = require_blend(args)
    config = build_config(args, blend)
    if args.scratch:
        root = Path(args.scratch_root).resolve() if args.scratch_root else Path.cwd() / ".fivem_scratch"
        config = prepare_scratch(config, root)
    driver = run_blender_job(op, {"blend": config["blend"], "configObject": config}, args)
    if not driver.get("ok"):
        raise SystemExit(op + " failed: " + str(driver.get("error")) + "\n"
                         + str(driver.get("traceback", "")) + "\n" + str(driver.get("log", "")))
    out_dir = Path(config["out"])
    ycd_note = "static build (no clip)"
    if op == "build":
        ycd_xml = out_dir / ("clip@" + prop + ".ycd.xml")
        ycd_note = "no clip written by the build"
        if ycd_xml.is_file():
            code, log = run_pipeline_script(
                "ycd_to_binary.py",
                [str(ycd_xml), str(out_dir / ("clip@" + prop + ".ycd"))],
                args, need_pythonnet=True,
            )
            ycd_note = ("ycd converted to binary" if code == 0
                        else "ycd conversion failed (exit " + str(code) + ")\n" + log)
    emit({
        "prop": prop,
        "outDir": str(out_dir),
        "ycd": ycd_note,
        "highlights": parse_build_log(driver.get("log", "")),
        "artifacts": list_artifacts(out_dir) if out_dir.is_dir() else [],
        "log": driver.get("log", ""),
    })
    return 0


def cmd_collision(args):
    """Add or replace the AutoCol embedded collision on a finished prop blend."""
    prop = require_prop(args)
    blend = require_blend(args)
    config = build_config(args, blend)
    if not config.get("collision"):
        raise SystemExit("collision: config needs a truthy 'collision' key, e.g. "
                         "--set collision=true or --set 'collision={\"mode\":\"auto\"}'")
    if args.scratch:
        root = Path(args.scratch_root).resolve() if args.scratch_root else Path.cwd() / ".fivem_scratch"
        config = prepare_scratch(config, root)
    driver = run_blender_job("collision", {"blend": config["blend"], "configObject": config}, args)
    if not driver.get("ok"):
        raise SystemExit("collision failed: " + str(driver.get("error")) + "\n"
                         + str(driver.get("traceback", "")) + "\n" + str(driver.get("log", "")))
    log = driver.get("log", "")
    highlights = parse_build_log(log)
    match = re.search(r"collision: (\d+) primitives \((\d+) box, (\d+) cylinder\)", log)
    if match:
        highlights["primitives"] = {"total": int(match.group(1)), "boxes": int(match.group(2)),
                                    "cylinders": int(match.group(3))}
    match = re.search(r"collision: fitted (\d+) box", log)
    if match:
        highlights["fitted"] = int(match.group(1))
    match = re.search(r"redundant filter kept (\d+) of (\d+)", log)
    if match:
        highlights["redundantFilter"] = {"kept": int(match.group(1)), "before": int(match.group(2))}
    match = re.search(r"physics_dictionary: '?([^|\n']*)", log)
    if match:
        highlights["physicsDictionary"] = match.group(1).strip()
    out_dir = Path(config["out"])
    emit({
        "prop": prop,
        "outDir": str(out_dir),
        "highlights": highlights,
        "artifacts": list_artifacts(out_dir) if out_dir.is_dir() else [],
        "log": log,
    })
    return 0


def cmd_build(args):
    return build_op(args, "build")


def cmd_build_static(args):
    return build_op(args, "build_static")


def cmd_rig(args):
    prop = require_prop(args)
    blend = require_blend(args)
    job = {"blend": str(blend), "prop": prop}
    if args.save:
        job["savePath"] = str(Path(args.save).resolve())
    if args.preview:
        job["preview"] = str(Path(args.preview).resolve())
    if args.set or args.use_existing:
        config = build_config(args, blend)
        config.pop("out", None)
        job["configObject"] = config
    driver = run_blender_job("rig", job, args)
    if not driver.get("ok"):
        raise SystemExit("rig failed: " + str(driver.get("error")) + "\n"
                         + str(driver.get("traceback", "")) + "\n" + str(driver.get("log", "")))
    emit({
        "prop": prop,
        "data": driver.get("data"),
        "highlights": parse_build_log(driver.get("log", "")),
        "log": driver.get("log", ""),
    })
    return 0


def cmd_ycd(args):
    src = Path(args.input)
    if not src.is_file():
        raise SystemExit("input does not exist: " + str(src))
    dst = Path(args.out) if args.out else src.with_suffix("")
    code, log = run_pipeline_script(
        "ycd_to_binary.py", [str(src), str(dst)], args, need_pythonnet=True,
    )
    if code != 0:
        raise SystemExit("ycd_to_binary failed (exit " + str(code) + ")\n" + log)
    emit({"out": str(dst), "bytes": dst.stat().st_size if dst.is_file() else 0, "log": log})
    return 0


def cmd_verify(args):
    folder = Path(args.dir)
    if not folder.is_dir():
        raise SystemExit("--dir does not exist: " + str(folder))
    argv = [str(folder.resolve()), args.prop]
    if args.static:
        argv.append("--static")
    code, log = run_pipeline_script("verify_prop.py", argv, args, need_pythonnet=True)
    failures = [line[5:].strip() for line in log.splitlines() if line.startswith("FAIL ")]
    emit({"passed": "all checks passed" in log, "failures": failures, "summary": log})
    return 0 if code == 0 else 1


def cmd_preview(args):
    images = [str(Path(image).resolve()) for image in args.images]
    for image in images:
        if not Path(image).is_file():
            raise SystemExit("image does not exist: " + image)
    argv = list(images)
    if args.max and args.max != 512:
        argv += ["--max", str(args.max)]
    if args.out:
        argv += ["--out", str(Path(args.out).resolve())]
    code, log = run_pipeline_script("preview.py", argv, args, need_pythonnet=False)
    if code != 0:
        raise SystemExit("preview failed (exit " + str(code) + ")\n" + log)
    match = re.search(r"^(\S+)\s+(\d+) KB", log, re.MULTILINE)
    out_path = args.out or (match.group(1) if match else "")
    size = Path(out_path).stat().st_size if out_path and Path(out_path).is_file() else 0
    emit({"out": out_path, "bytes": size, "log": log})
    return 0


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--blender", help="Blender executable; defaults to FIVEM_PROP_BLENDER or auto-detect")
    common.add_argument("--python", help="Python with pythonnet+Pillow; defaults to FIVEM_PROP_PYTHON")
    common.add_argument("--cwlib", help="Folder with CodeWalker.Core.dll; defaults to FIVEM_PROP_CWLIB_DIR or .cwlibs")
    common.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS, dest="timeout_ms",
                        help="per-call budget in milliseconds (default 600000)")

    build_opts = argparse.ArgumentParser(add_help=False)
    build_opts.add_argument("--blend", required=True, help="source .blend")
    build_opts.add_argument("--prop", required=True, help="drawable / archetype / clip name")
    build_opts.add_argument("--config", dest="config_file", help="JSON file merged over _build.json")
    build_opts.add_argument("--set", action="append", metavar="KEY=VALUE",
                            help="override one _build.json key; repeatable")
    build_opts.add_argument("--out", help="export folder (default: _build.json out, else export/)")
    build_opts.add_argument("--tex-dir", dest="tex_dir",
                            help="texture folder (default: textures/ beside the blend)")
    build_opts.add_argument("--use-existing", action="store_true", dest="use_existing",
                            help="start from the _build.json beside the blend")
    build_opts.add_argument("--scratch", action="store_true",
                            help="build on a copy under .fivem_scratch/<prop> so the project stays untouched")
    build_opts.add_argument("--scratch-root", dest="scratch_root",
                            help="scratch root (default: ./.fivem_scratch)")

    parser = argparse.ArgumentParser(
        prog="fivem_prop_cli.py",
        description="FiveM prop pipeline: Sollumz to YDR + YTYP (+ YCD), headless.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("status", parents=[common], help="check Blender, Sollumz, pythonnet, CodeWalker")

    import_parser = subparsers.add_parser("import", parents=[common], help="import a GTA V asset into a .blend")
    import_parser.add_argument("--asset", required=True, help=".ydr/.ydd/.yft/.ybn/.ytyp to import")
    import_parser.add_argument("--save", help="output .blend")

    subparsers.add_parser("build", parents=[common, build_opts], help="animated prop: YDR + YTYP + YCD")
    subparsers.add_parser("build-static", parents=[common, build_opts], help="static prop: YDR + YTYP")
    subparsers.add_parser("collision", parents=[common, build_opts],
                          help="add/replace AutoCol embedded collision on a _sollumz.blend and re-export")

    rig_parser = subparsers.add_parser("rig", parents=[common, build_opts], help="rig/skin/animate iteration")
    rig_parser.add_argument("--save", help="output .blend")
    rig_parser.add_argument("--preview", help="side-view render PNG")

    ycd_parser = subparsers.add_parser("ycd-to-binary", parents=[common], help=".ycd.xml to binary .ycd")
    ycd_parser.add_argument("--in", dest="input", required=True, help="clip@prop.ycd.xml")
    ycd_parser.add_argument("--out", help="binary .ycd path")

    verify_parser = subparsers.add_parser("verify", parents=[common], help="acceptance gate over the binaries")
    verify_parser.add_argument("--dir", required=True, help="export folder")
    verify_parser.add_argument("--prop", required=True, help="prop name")
    verify_parser.add_argument("--static", action="store_true", help="static build (no YCD expected)")

    preview_parser = subparsers.add_parser("preview", parents=[common], help="downscale renders before reading them")
    preview_parser.add_argument("--images", nargs="+", required=True, help="render PNGs")
    preview_parser.add_argument("--max", type=int, default=512, help="longest side in px (default 512)")
    preview_parser.add_argument("--out", help="output JPEG path")
    return parser


COMMANDS = {
    "status": cmd_status,
    "import": cmd_import,
    "build": cmd_build,
    "build-static": cmd_build_static,
    "collision": cmd_collision,
    "rig": cmd_rig,
    "ycd-to-binary": cmd_ycd,
    "verify": cmd_verify,
    "preview": cmd_preview,
}


def main(argv=None):
    args = build_parser().parse_args(argv)
    if getattr(args, "config_file", None):
        extra = json.loads(Path(args.config_file).read_text(encoding="utf-8"))
        args.set = [key + "=" + json.dumps(value) for key, value in extra.items()] + (args.set or [])
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
