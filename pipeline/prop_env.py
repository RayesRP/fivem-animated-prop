"""Headless-safe context overrides and environment guards for the plugin pipeline.

The Claude Code skill this plugin vendors (`~/.claude/skills/fivem-animated-prop`)
ran inside a live Blender GUI, where ``bpy.context.window_manager.windows[0]``
and a ``VIEW_3D`` area always exist. DeepSeek Harness launches Blender with
``--background``, where the windows collection is empty and there is no area.
This module is the single place the pipeline asks for a GUI context; every
operator it drives has been verified on Blender 5.1.2 + Sollumz 2.8.2 with the
minimal override returned here.

Rules proven by probe runs (do not "fix"):
- Normal startup (no ``--factory-startup``, no ``wm.read_factory_settings``) is
  required: Sollumz registers itself from user preferences only then.
- ``temp_override(scene=..., view_layer=...)`` is enough for ``mode_set``,
  Sollumz material conversion, archetype creation and export operators.
"""
from __future__ import annotations

import addon_utils
import bpy


def override() -> dict:
    """The best context override available in this Blender process.

    GUI mode: window + VIEW_3D area + scene + view layer (as the upstream skill
    used). Background mode: scene + view layer + active object only.
    """
    windows = bpy.context.window_manager.windows
    if windows:
        win = windows[0]
        base = dict(window=win, scene=bpy.context.scene,
                    view_layer=bpy.context.view_layer)
        area = next((a for a in win.screen.areas if a.type == "VIEW_3D"), None)
        if area is not None:
            base["area"] = area
        return base
    return dict(scene=bpy.context.scene, view_layer=bpy.context.view_layer)


def ensure_sollumz() -> None:
    """Raise early with a clear message when Sollumz is not registered.

    With normal headless startup Sollumz auto-registers from user prefs
    (``bpy.ops.sollumz`` exists and Object carries ``sollum_type``). If it does
    not, try to enable it explicitly; only then fail.
    """
    if hasattr(bpy.ops, "sollumz"):
        return
    try:
        ok = addon_utils.enable("bl_ext.user_default.sollumz")
    except Exception:
        ok = None
    if ok and hasattr(bpy.ops, "sollumz"):
        return
    raise RuntimeError(
        "Sollumz is not registered in this headless Blender. Run WITHOUT "
        "--factory-startup so user preferences (and the Sollumz extension) load.")


def quiet_noisy_addons() -> None:
    """Tame user add-ons that misbehave in background mode.

    ``blendpresence`` calls ``gpu.platform.renderer_get()`` at import time and
    prints a traceback on every headless run. It is harmless (exit code stays
    0), but disable it when possible to keep output clean.
    """
    try:
        if "blendpresence" in bpy.context.preferences.addons:
            addon_utils.disable("blendpresence", default_set=False)
    except Exception:
        pass


def clean_scene() -> None:
    """Delete every object in the scene (never factory-reset the preferences)."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)