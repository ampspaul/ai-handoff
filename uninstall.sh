#!/bin/sh
# Review-Before-Commit uninstaller — removes everything install.sh added.
# Usage: sh uninstall.sh

set -e

ok()   { echo "✓ $1"; }
info() { echo "  $1"; }

if [ ! -d ".git" ]; then
  echo "✗ Run this from your repo root (where .git lives)."
  exit 1
fi

echo "Uninstalling ai-handoff"
echo "──────────────────────────────────"

# ── remove core files ─────────────────────────────────────────────────────────

for f in \
  ".claude/review/review_gate.py" \
  ".claude/review/git_commit_hook.py" \
  ".claude/review/gh_pr_hook.py" \
  ".claude/review/config.json" \
  ".claude/review/log.jsonl" \
  ".claude/review/.last_review.json" \
  ".claude/commands/ai-handoff.md"
do
  if [ -f "$f" ]; then
    rm "$f"
    ok "Removed $f"
  fi
done

# Remove branches dir and .claude/review/ if now empty
if [ -d ".claude/review/branches" ]; then
  rm -rf ".claude/review/branches"
  ok "Removed .claude/review/branches/"
fi
if [ -d ".claude/review" ] && [ -z "$(ls -A .claude/review)" ]; then
  rmdir ".claude/review"
  ok "Removed .claude/review/"
fi

# ── remove PreToolUse hook from .claude/settings.json ────────────────────────

SETTINGS=".claude/settings.json"
HOOK_CMD="python3 .claude/review/git_commit_hook.py"

if [ -f "$SETTINGS" ]; then
  python3 - "$SETTINGS" "$HOOK_CMD" <<'PYEOF'
import json, sys
path     = sys.argv[1]
hook_cmd = sys.argv[2]
with open(path) as f:
    d = json.load(f)
pre = d.get("hooks", {}).get("PreToolUse", [])
filtered = [
    b for b in pre
    if not any(hook_cmd in h.get("command", "") for h in b.get("hooks", []))
]
if filtered:
    d["hooks"]["PreToolUse"] = filtered
elif "PreToolUse" in d.get("hooks", {}):
    del d["hooks"]["PreToolUse"]
if not d.get("hooks"):
    d.pop("hooks", None)
# Remove file entirely if now empty
if not d or d == {}:
    import os; os.remove(path)
    print("removed")
else:
    with open(path, "w") as f:
        json.dump(d, f, indent=2)
        f.write("\n")
    print("updated")
PYEOF
  ok "Removed PreToolUse hook from $SETTINGS"
fi

# ── remove ai-handoff block from .git/hooks/pre-commit ─────────────

HOOK_FILE=".git/hooks/pre-commit"
MARKER="# ai-handoff gate"

if [ -f "$HOOK_FILE" ] && grep -q "$MARKER" "$HOOK_FILE"; then
  python3 - "$HOOK_FILE" "$MARKER" <<'PYEOF'
import sys
path   = sys.argv[1]
marker = sys.argv[2]
lines  = open(path).readlines()
out, skip = [], False
for line in lines:
    if marker in line:
        skip = True
    if skip and line.strip() == "fi":
        skip = False
        continue
    if not skip:
        out.append(line)
# If only the shebang remains, remove the file
content = "".join(out).strip()
if content in ("", "#!/bin/sh"):
    import os; os.remove(path)
else:
    with open(path, "w") as f:
        f.write("".join(out))
PYEOF
  ok "Removed gate block from $HOOK_FILE"
fi

# ── remove .gitignore entries ─────────────────────────────────────────────────

GITIGNORE=".gitignore"
if [ -f "$GITIGNORE" ]; then
  python3 - "$GITIGNORE" <<'PYEOF'
import sys
path  = sys.argv[1]
lines = open(path).readlines()
remove = {".claude/review/log.jsonl\n", ".claude/review/.last_review.json\n", ".claude/review/branches/\n"}
out = [l for l in lines if l not in remove]
with open(path, "w") as f:
    f.writelines(out)
PYEOF
  ok "Cleaned .gitignore"
fi

echo ""
echo "──────────────────────────────────"
echo "✓ ai-handoff uninstalled"
echo ""
