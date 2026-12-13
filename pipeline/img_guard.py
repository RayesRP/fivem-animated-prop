#!/usr/bin/env python3
"""PreToolUse hook: refuse a Read of a big image inside the prop workspace.

Registered in ~/.claude/settings.json on matcher "Read". Measured cost on this
setup is ~0.93 context tokens per byte of the source image - a 490 KB render is
~456k tokens, and it is re-sent on every turn after. Two of them end a session,
which is exactly what happened in the rys_ikanlegendary sessions.

Deny only when ALL of: the tool is Read, the target is an image, it is over the
limit, and it lives under C:\\proppropan. Anything else - every other project,
every non-image file, every small preview - passes straight through.

Fails open on every error path: a broken guard must never wedge a session.

Deny is the structured-JSON form on stdout, exit 0, so the reason reaches the
model as a tool error and it can fix itself in the same turn.
"""
import json
import os
import sys

ROOT = r"c:\proppropan"           # workspace this guards; matched case-insensitively
LIMIT = 80 * 1024                 # keep in step with preview.py
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".exr"}
PREVIEW = r"C:/Users/Rayes/.claude/skills/fivem-animated-prop/preview.py"


def decide(payload):
    """Return the deny reason, or None to allow."""
    if payload.get("tool_name") != "Read":
        return None
    path = (payload.get("tool_input") or {}).get("file_path")
    if not isinstance(path, str) or not path:
        return None

    norm = os.path.normcase(os.path.abspath(path))
    if not norm.startswith(ROOT + os.sep):
        return None
    if os.path.splitext(norm)[1] not in IMAGES:
        return None

    size = os.path.getsize(path)
    if size <= LIMIT:
        return None

    kb = size // 1024
    return (
        f"Blocked: {os.path.basename(path)} is {kb} KB - reading it would add "
        f"~{int(size * 0.93)} context tokens and every later turn re-sends it.\n"
        f"Same picture, ~1% of the cost:\n"
        f'  python "{PREVIEW}" "{path}"\n'
        f"then Read the _prev.jpg it prints. Add more paths to get one "
        f"contact sheet instead of one image per render.\n"
        f"(Viewport shots: call get_viewport_screenshot with max_size=320.)"
    )


def main():
    try:
        reason = decide(json.load(sys.stdin))
    except Exception:
        return 0                    # fail open
    if reason:
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
