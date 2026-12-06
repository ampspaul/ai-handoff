#!/bin/sh
# ai-handoff uninstaller — removes everything install.sh added.
# Usage (local):  sh uninstall.sh [--editor <claude-code|cursor|codex>]
# Usage (remote): curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/main/uninstall.sh | sh

set -e

COMMIT_MSG_HOOK=".git/hooks/commit-msg"
PRE_COMMIT_HOOK=".git/hooks/pre-commit"
SETTINGS=".claude/settings.json"

if [ ! -d ".git" ]; then
  echo "✗ Run this from your repo root (where .git lives)."
  exit 1
fi

# ── parse args + auto-detect editor ──────────────────────────────────────────

EDITOR=""
while [ $# -gt 0 ]; do
  case "$1" in
    --editor) EDITOR="$2"; shift 2 ;;
    *) shift ;;
  esac
done

if [ -z "$EDITOR" ]; then
  if [ -d ".cursor" ] || [ "$TERM_PROGRAM" = "cursor" ]; then
    EDITOR="cursor"
  elif [ -n "$CODEX" ] || [ -d ".codex" ]; then
    EDITOR="codex"
  else
    EDITOR="claude-code"
  fi
fi

if [ "$EDITOR" = "cursor" ] || [ "$EDITOR" = "codex" ]; then
  DEST_REVIEW=".ai-handoff"
else
  DEST_REVIEW=".claude/review"
fi

if [ "$EDITOR" = "cursor" ]; then
  DEST_COMMANDS=".cursor/rules"
elif [ "$EDITOR" = "codex" ]; then
  DEST_COMMANDS=""
else
  DEST_COMMANDS=".claude/commands"
fi

# ── remove git hooks ──────────────────────────────────────────────────────────

# Remove ai-handoff gate block from a hook file.
remove_gate_block() {
  hook="$1"
  if [ ! -f "$hook" ]; then return; fi

  if ! grep -qE 'ai-handoff gate|Review-Before-Commit gate' "$hook" 2>/dev/null; then
    return
  fi

  # If the file is entirely ours (our marker in first 3 lines), just remove it.
  if head -3 "$hook" | grep -qE 'ai-handoff gate|Review-Before-Commit gate'; then
    rm -f "$hook"
    echo "✓ Removed $hook"
    return
  fi

  # Strip our block from an existing hook that had ours appended.
  tmpfile="${hook}.tmp.$$"
  _has_end=0
  grep -qE '^# end ai-handoff gate' "$hook" 2>/dev/null && _has_end=1
  awk -v has_end="$_has_end" '
    /^# ai-handoff gate/           { in_block=1; next }
    /^# Review-Before-Commit gate/ { in_block=1; next }
    in_block && /^# end ai-handoff gate$/ { in_block=0; next }
    in_block && /^fi$/ && !has_end { in_block=0; next }
    !in_block { print }
  ' "$hook" > "$tmpfile" && mv "$tmpfile" "$hook"
  echo "✓ Removed ai-handoff gate block from $hook"
}

remove_gate_block "$COMMIT_MSG_HOOK"
remove_gate_block "$PRE_COMMIT_HOOK"

# ── remove PreToolUse hooks from .claude/settings.json (Claude Code only) ─────

if [ "$EDITOR" = "claude-code" ] && [ -f "$SETTINGS" ]; then
  python3 << 'PYEOF'
import json, sys
from pathlib import Path

p = Path(".claude/settings.json")
with p.open() as f:
    settings = json.load(f)

to_remove_substrings = [
    "git_commit_hook.py",
    "gh_pr_hook.py",
]

pre = settings.get("hooks", {}).get("PreToolUse", [])
pre = [
    entry for entry in pre
    if not any(
        any(sub in h.get("command", "") for sub in to_remove_substrings)
        for h in entry.get("hooks", [])
    )
]

if "hooks" in settings:
    if pre:
        settings["hooks"]["PreToolUse"] = pre
    elif "PreToolUse" in settings["hooks"]:
        del settings["hooks"]["PreToolUse"]
    if not settings["hooks"]:
        del settings["hooks"]

with p.open("w") as f:
    json.dump(settings, f, indent=2)
    f.write("\n")

print("✓ Removed hook entries from .claude/settings.json")
PYEOF
fi

# ── remove installed files ────────────────────────────────────────────────────

if [ -d "$DEST_REVIEW" ]; then
  rm -f "$DEST_REVIEW/review_gate.py" \
        "$DEST_REVIEW/git_commit_hook.py" \
        "$DEST_REVIEW/gh_pr_hook.py" \
        "$DEST_REVIEW/ci_check.py"
  echo "✓ Removed core files from $DEST_REVIEW/"
fi

if [ "$EDITOR" = "codex" ]; then
  # Strip the guarded block from AGENTS.md; delete the file if only our content remains.
  AGENTS_FILE="AGENTS.md"
  if [ -f "$AGENTS_FILE" ] && grep -q "ai-handoff start" "$AGENTS_FILE" 2>/dev/null; then
    _TMP="${AGENTS_FILE}.uninstall.$$"
    awk '
      /<!-- ai-handoff start -->/ { in_block=1; next }
      /<!-- ai-handoff end -->/   { in_block=0; next }
      !in_block { print }
    ' "$AGENTS_FILE" > "$_TMP"
    _REMAINING=$(grep -v '^\s*$' "$_TMP" | wc -l | tr -d ' ')
    if [ "$_REMAINING" = "0" ]; then
      rm -f "$AGENTS_FILE" "$_TMP"
      echo "✓ Removed AGENTS.md (only contained ai-handoff content)"
    else
      mv "$_TMP" "$AGENTS_FILE"
      echo "✓ Stripped ai-handoff block from AGENTS.md"
    fi
  fi
elif [ -n "$DEST_COMMANDS" ] && [ -f "$DEST_COMMANDS/ai-handoff.md" ]; then
  rm -f "$DEST_COMMANDS/ai-handoff.md"
  echo "✓ Removed $DEST_COMMANDS/ai-handoff.md"
fi

echo ""
echo "Done. Run 'sh install.sh' (or the one-liner) to reinstall."
