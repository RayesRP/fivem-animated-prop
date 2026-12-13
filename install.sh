#!/usr/bin/env sh
set -eu

SRC=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if [ "$#" -gt 0 ]; then
    TARGETS="$*"
else
    TARGETS="$HOME/.agents/skills/fivem-animated-prop $HOME/.claude/skills/fivem-animated-prop $HOME/.codex/skills/fivem-animated-prop"
fi

for TARGET in $TARGETS; do
    if [ "$TARGET" = "$SRC" ]; then
        echo "skip (this is the source): $TARGET"
        continue
    fi
    KEEP=""
    if [ -d "$TARGET/.cwlibs" ]; then
        KEEP="yes"
        echo "keeping existing .cwlibs in $TARGET"
    fi
    mkdir -p "$(dirname "$TARGET")"
    if [ -n "$KEEP" ]; then
        find "$TARGET" -mindepth 1 -maxdepth 1 ! -name '.cwlibs' -exec rm -rf {} +
    else
        rm -rf "$TARGET"
        mkdir -p "$TARGET"
    fi
    mkdir -p "$TARGET"
    ( cd "$SRC" && tar -cf - \
        --exclude=.git --exclude=.github --exclude=install.ps1 --exclude=install.sh \
        . ) | ( cd "$TARGET" && tar -xf - --exclude='./.cwlibs' 2>/dev/null || tar -xf - )
    echo "installed: $TARGET"
done

echo
echo "Codex has no skill loader. If ~/.codex/AGENTS.md does not already reference the skill, add:"
echo "  When a task involves a FiveM or GTA V prop, Sollumz, YDR/YTYP/YCD or .blend files, read ~/.codex/skills/fivem-animated-prop/SKILL.md before acting."
