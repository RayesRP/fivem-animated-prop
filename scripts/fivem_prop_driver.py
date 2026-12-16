"""Headless Blender driver for the fivem-animated-prop DSH plugin.

Launched by the plugin's Node runner as::

    blender <blend> --background --python-exit-code 1 \\
        --python <this file> -- --job <job.json>

``job.json`` (all paths absolute; written by lib/pipeline.js):

    {
      "op": "build" | "build_static" | "rig" | "import" | "status",
      "pipelineDir":   "<plugin>/pipeline",
      "cwlibDir":      "<folder with CodeWalker.Core.dll>",     // optional
      "configJson":    "<_build.json contract path>",           // build/rig/static
      "blend":         "<input .blend>",                        // build/rig/static
      "prop":          "<drawable name>",                       // rig/import
      "savePath":      "<out .blend>",                          // rig/import
      "preview":       "<out .png>",                            // rig, optional
      "importPath":    "<.ydr/.yft/.ybn/.ymap/.ydd/.ytd>",      // import
      "outResult":     "<result.json path>"
    }

The driver prints a bounded human-readable log (returned to the agent) and
writes ``result.json`` with ``{ok, op, error?, traceback?, data?}``. Its own
exit code is 0 on success, 1 on failure (matching --python-exit-code 1).
"""
import argparse
import json
import math
import os
import sys
import traceback


def _load_job():
    # Blender keeps its own options plus a literal `--` marker in sys.argv;
    # arguments to the driver come after that marker (mirrors dsh-blender).
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    args = ap.parse_args(argv)
    with open(args.job, encoding="utf-8") as fh:
        return json.load(fh)


def _setup_environment(job):
    pipeline_dir = job.get("pipelineDir")
    if pipeline_dir:
        pipeline_dir = os.path.abspath(pipeline_dir)
        os.environ["FIVEM_PROP_PIPELINE_DIR"] = pipeline_dir
        if pipeline_dir not in sys.path:
            sys.path.insert(0, pipeline_dir)
    if job.get("cwlibDir"):
        os.environ["FIVEM_PROP_CWLIB_DIR"] = os.path.abspath(job["cwlibDir"])
    cfg_path = job.get("configJson")
    if cfg_path and os.path.isfile(cfg_path):
        os.environ["FIVEM_PROP_JSON"] = cfg_path
    return pipeline_dir


def _open_blend(job):
    blend = job.get("blend")
    if not blend:
        return
    import bpy
    if os.path.abspath(bpy.data.filepath) != os.path.abspath(blend):
        bpy.ops.wm.open_mainfile(filepath=blend)


def _op_status(job, result):
    import bpy
    data = {"blenderVersion": bpy.app.version_string,
            "sollumzRegistered": hasattr(bpy.ops, "sollumz")}
    try:
        import bl_ext.user_default.sollumz as _sz
        data["sollumzModule"] = getattr(_sz, "__version__", "") or ""
    except Exception:
        pass
    manifest = os.path.join(
        bpy.utils.user_resource("EXTENSIONS"), "user_default", "sollumz",
        "blender_manifest.toml")
    if os.path.isfile(manifest):
        import re
        m = re.search(r'^version\s*=\s*"([^"]+)"', open(manifest, encoding="utf-8").read(),
                      re.M)
        data["sollumzVersion"] = m.group(1) if m else ""
    result["data"] = data
    result["ok"] = True


def _op_import(job, result):
    import bpy
    import prop_env
    prop_env.clean_scene()
    path = os.path.abspath(job["importPath"])
    ext = os.path.splitext(path)[1].lower()
    # Sollumz 2.8.x imports through the file-handler operator sollumz.import_assets
    # (native binary import; no per-type import_ydr/import_ybn operators any more).
    supported = {".ydr", ".ydd", ".yft", ".ybn", ".ytyp"}
    if ext not in supported:
        raise RuntimeError(f"unsupported GTA V asset extension {ext!r}; "
                           f"Sollumz import_assets supports: {sorted(supported)}")
    with bpy.context.temp_override(**prop_env.override()):
        bpy.ops.sollumz.import_assets(
            directory=os.path.dirname(path),
            files=[{"name": os.path.basename(path)}])
    imported = [o.name for o in bpy.data.objects if o.name != "Scene"][:500]
    result["data"] = {"imported": imported, "count": len(imported),
                      "source": path, "operator": "sollumz.import_assets"}
    if job.get("savePath"):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(job["savePath"]))
        result["data"]["saved"] = os.path.abspath(job["savePath"])
    result["ok"] = True


def _exec_pipeline(job, script_name):
    pipeline_dir = _setup_environment(job)
    code = open(os.path.join(pipeline_dir, script_name), encoding="utf-8").read()
    g = {"__name__": "__main__",
         "__file__": os.path.join(pipeline_dir, script_name)}
    exec(compile(code, script_name, "exec"), g)


def _op_rig(job, result):
    import bpy
    import prop_env
    prop_env.ensure_sollumz()
    _open_blend(job)
    pipeline_dir = _setup_environment(job)

    for name in job.get("strays", []):
        obj = bpy.data.objects.get(name)
        if obj:
            bpy.data.objects.remove(obj, do_unlink=True)
    for obj in [o for o in bpy.data.objects
                if o.type in ("EMPTY", "LIGHT", "CAMERA")]:
        bpy.data.objects.remove(obj, do_unlink=True)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("rig: no mesh objects in the source blend")

    import rig_static
    cfg = rig_static._load_config()
    prop = job.get("prop") or cfg.get("prop")
    if not prop:
        raise RuntimeError("rig: job needs 'prop' or a config with 'prop'")
    meshes.sort(key=lambda o: o.name)
    arm = rig_static.build_one(cfg, meshes, prop)

    save_path = job.get("savePath")
    if save_path:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(save_path))
        result["data"] = {"riggedBlend": os.path.abspath(save_path),
                          "bones": len(arm.data.bones)}
    else:
        result["data"] = {"bones": len(arm.data.bones)}

    preview = job.get("preview")
    if preview:
        result["data"]["preview"] = os.path.abspath(preview)
        _render_side_view(arm, meshes, os.path.abspath(preview))
    result["ok"] = True


def _render_side_view(arm, meshes, out_path):
    """Cheap Cycles side view: frame the prop, one sun, low samples."""
    import bpy
    from mathutils import Vector as _V
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 16
    sc.render.resolution_x = 900
    sc.render.resolution_y = 420
    sc.render.film_transparent = False
    if sc.world is None or not sc.world.use_nodes:
        sc.world = bpy.data.worlds.new("preview_world")
    if sc.world.use_nodes:
        bg = next((n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND"), None)
        if bg:
            bg.inputs[0].default_value = (0.05, 0.06, 0.08, 1.0)
    if not any(o.type == "LIGHT" for o in sc.collection.objects):
        sun_data = bpy.data.lights.new("PreviewSun", "SUN")
        sun_data.energy = 4.0
        sun = bpy.data.objects.new("PreviewSun", sun_data)
        sc.collection.objects.link(sun)
        sun.rotation_euler = (math.radians(55), 0.0, math.radians(-35))

    pts = [_V(o.matrix_world @ v.co) for o in meshes for v in o.data.vertices]
    lo = _V((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = _V((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (lo + hi) / 2.0
    span = max((hi - lo).length, 1e-4)
    cam = next((o for o in sc.collection.objects if o.type == "CAMERA"), None)
    if cam is None:
        cam_data = bpy.data.cameras.new("PreviewCam")
        cam = bpy.data.objects.new("PreviewCam", cam_data)
        sc.collection.objects.link(cam)
    cam.location = _V((center.x + span * 1.4, center.y - span * 0.9, center.z + span * 0.35))
    cam.rotation_euler = (math.radians(8), 0.0, math.radians(95))  # roughly facing -X
    sc.camera = cam
    sc.render.filepath = out_path
    bpy.ops.render.render(write_still=True)


def main():
    job = _load_job()
    result = {"ok": False, "op": job.get("op", "build")}
    try:
        import bpy
        _setup_environment(job)
        import prop_env
        prop_env.quiet_noisy_addons()
        prop_env.ensure_sollumz()
        op = job.get("op", "build")
        if op == "status":
            _op_status(job, result)
        elif op == "import":
            _op_import(job, result)
        elif op == "build":
            _open_blend(job)
            _exec_pipeline(job, "build_prop.py")
            result["ok"] = True
        elif op == "build_static":
            _open_blend(job)
            _exec_pipeline(job, "build_static.py")
            result["ok"] = True
        elif op == "collision":
            _open_blend(job)
            _exec_pipeline(job, "collision_only.py")
            result["ok"] = True
        elif op == "rig":
            _op_rig(job, result)
        else:
            raise RuntimeError(f"unknown driver op: {op}")
    except SystemExit:
        raise
    except Exception as exc:
        result["ok"] = False
        result["error"] = str(exc)
        result["traceback"] = traceback.format_exc()
    finally:
        out_result = job.get("outResult")
        if out_result:
            with open(out_result, "w", encoding="utf-8") as fh:
                json.dump(result, fh)
    print("DRIVER_RESULT_OK" if result["ok"] else "DRIVER_RESULT_FAIL")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())