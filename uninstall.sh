#!/bin/sh
# ai-handoff uninstaller — removes everything install.sh added.
# Usage (local):  sh uninstall.sh
# Usage (remote): curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/master/uninstall.sh | sh

set -e

COMMIT_MSG_HOOK=".git/hooks/commit-msg"
PRE_COMMIT_HOOK=".git/hooks/pre-commit"
SETTINGS=".claude/settings.json"
DEST_REVIEW=".claude/review"
DEST_COMMANDS=".claude/commands"

if [ ! -d ".git" ]; then
  echo "✗ Run this from your repo root (where .git lives)."
  exit 1
fi

# Remove ai-handoff gate block from a hook file.
# New format: bounded by "# ai-handoff gate" / "# end ai-handoff gate".
# Legacy format (pre-commit): bounded by "# Review-Before-Commit gate" / unindented "fi".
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
  # New format: start marker → end marker; legacy: start marker → unindented fi.
  # Use fi as sentinel only for legacy hooks without the # end marker.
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

# Remove both hook entries from .claude/settings.json
if [ -f "$SETTINGS" ]; then
  python3 << 'PYEOF'
import json, sys
from pathlib import Path

p = Path(".claude/settings.json")
with p.open() as f:
    settings = json.load(f)

# Match by substring so cwd-prefix wrappers are also removed.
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

# Remove installed files
if [ -d "$DEST_REVIEW" ]; then
  rm -f "$DEST_REVIEW/review_gate.py" \
        "$DEST_REVIEW/git_commit_hook.py" \
        "$DEST_REVIEW/gh_pr_hook.py" \
        "$DEST_REVIEW/ci_check.py"
  echo "✓ Removed core files from $DEST_REVIEW/"
fi

if [ -f "$DEST_COMMANDS/ai-handoff.md" ]; then
  rm -f "$DEST_COMMANDS/ai-handoff.md"
  echo "✓ Removed $DEST_COMMANDS/ai-handoff.md"
fi

echo ""
echo "Done. Run 'sh install.sh' (or the one-liner) to reinstall."
