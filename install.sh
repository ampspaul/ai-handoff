#!/bin/sh
# ai-handoff installer
# Usage (local):  sh install.sh [--profile <python|nodejs|react|typescript|java|csharp|rust|generic>] [--editor <claude-code|cursor|codex>]
# Usage (remote): curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/main/install.sh | sh

set -e

REPO_RAW="https://raw.githubusercontent.com/ampspaul/ai-handoff/main"
DEST_REVIEW=".claude/review"

# ── helpers ───────────────────────────────────────────────────────────────────

info()  { echo "  $1"; }
ok()    { echo "✓ $1"; }
warn()  { echo "! $1"; }
abort() { echo "✗ $1"; exit 1; }

SCRIPT_DIR=""
if [ -n "$0" ] && [ "$0" != "sh" ] && [ -f "$(dirname "$0")/src/review_gate.py" ]; then
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
fi

fetch_file() {
  SRC="$1"; DEST="$2"
  if [ -n "$SCRIPT_DIR" ]; then
    cp "$SCRIPT_DIR/$SRC" "$DEST"
  else
    curl -fsSL "$REPO_RAW/$SRC" -o "$DEST"
  fi
}

# ── checks ────────────────────────────────────────────────────────────────────

if [ ! -d ".git" ]; then
  abort "Run this from your repo root (where .git lives)."
fi

if ! command -v python3 >/dev/null 2>&1; then
  abort "python3 is required but not found."
fi

# ── parse args ────────────────────────────────────────────────────────────────

PROFILE=""
EDITOR=""
while [ $# -gt 0 ]; do
  case "$1" in
    --profile) PROFILE="$2"; shift 2 ;;
    --editor)  EDITOR="$2";  shift 2 ;;
    *) shift ;;
  esac
done

# ── auto-detect editor ────────────────────────────────────────────────────────

if [ -z "$EDITOR" ]; then
  if [ -d ".cursor" ] || [ "$TERM_PROGRAM" = "cursor" ]; then
    EDITOR="cursor"
  elif [ -n "$CODEX" ] || [ -d ".codex" ]; then
    EDITOR="codex"
  else
    EDITOR="claude-code"
  fi
fi

if [ "$EDITOR" != "claude-code" ] && [ "$EDITOR" != "cursor" ] && [ "$EDITOR" != "codex" ]; then
  abort "Unknown editor '$EDITOR'. Choose from: claude-code, cursor, codex"
fi

if [ "$EDITOR" = "cursor" ] || [ "$EDITOR" = "codex" ]; then
  DEST_REVIEW=".ai-handoff"
else
  DEST_REVIEW=".claude/review"
fi

if [ "$EDITOR" = "cursor" ]; then
  DEST_COMMANDS=".cursor/rules"
elif [ "$EDITOR" = "codex" ]; then
  DEST_COMMANDS=""  # Codex uses AGENTS.md at repo root — no DEST_COMMANDS directory
else
  DEST_COMMANDS=".claude/commands"
fi

# ── auto-detect stack ─────────────────────────────────────────────────────────

if [ -z "$PROFILE" ]; then
  if [ -f "pyproject.toml" ] || [ -f "setup.py" ] || [ -f "setup.cfg" ]; then
    DETECTED="python"
  elif [ -f "pom.xml" ] || [ -f "build.gradle" ] || [ -f "build.gradle.kts" ]; then
    DETECTED="java"
  elif [ -f "Cargo.toml" ]; then
    DETECTED="rust"
  elif ls ./*.csproj 2>/dev/null | head -1 | grep -q .; then
    DETECTED="csharp"
  elif [ -f "package.json" ]; then
    HAS_REACT=0; HAS_TS=0
    if grep -q '"react"' package.json 2>/dev/null; then HAS_REACT=1; fi
    if [ -f "tsconfig.json" ] || grep -q '"typescript"' package.json 2>/dev/null; then HAS_TS=1; fi
    if [ "$HAS_REACT" = "1" ]; then DETECTED="react"
    elif [ "$HAS_TS" = "1" ]; then DETECTED="typescript"
    else DETECTED="nodejs"; fi
  else
    DETECTED="generic"
  fi

  printf "Detected stack: %s. Use this profile? [Y/n] " "$DETECTED"
  read -r CONFIRM </dev/tty
  if [ "$CONFIRM" = "n" ] || [ "$CONFIRM" = "N" ]; then
    printf "Profile (python/nodejs/react/typescript/java/csharp/rust/generic): "
    read -r PROFILE </dev/tty
  else
    PROFILE="$DETECTED"
  fi
fi

VALID_PROFILES="python nodejs react typescript java csharp rust generic"
PROFILE_OK=0
for p in $VALID_PROFILES; do [ "$PROFILE" = "$p" ] && PROFILE_OK=1; done
if [ "$PROFILE_OK" = "0" ]; then
  abort "Unknown profile '$PROFILE'. Choose from: $VALID_PROFILES"
fi

echo ""
echo "Installing ai-handoff (editor: $EDITOR, profile: $PROFILE)"
echo "────────────────────────────────────────────────────"

# ── copy core files ───────────────────────────────────────────────────────────

mkdir -p "$DEST_REVIEW"
[ -n "$DEST_COMMANDS" ] && mkdir -p "$DEST_COMMANDS"

fetch_file "src/review_gate.py"     "$DEST_REVIEW/review_gate.py"
fetch_file "src/git_commit_hook.py" "$DEST_REVIEW/git_commit_hook.py"
fetch_file "src/gh_pr_hook.py"      "$DEST_REVIEW/gh_pr_hook.py"
fetch_file "src/ci_check.py"        "$DEST_REVIEW/ci_check.py"
chmod +x "$DEST_REVIEW/review_gate.py" "$DEST_REVIEW/ci_check.py"
ok "Copied core files to $DEST_REVIEW/"

if [ "$EDITOR" = "cursor" ]; then
  fetch_file "commands/ai-handoff-cursor.md" "$DEST_COMMANDS/ai-handoff.md"
  ok "Installed Cursor rules file to $DEST_COMMANDS/ai-handoff.md"
elif [ "$EDITOR" = "codex" ]; then
  # Append a guarded block to AGENTS.md so Codex follows the review protocol.
  # HTML comment markers are invisible in rendered output but let uninstall.sh strip the block.
  AGENTS_FILE="AGENTS.md"
  if grep -q "ai-handoff start" "$AGENTS_FILE" 2>/dev/null; then
    warn "AGENTS.md already has ai-handoff block — skipping"
  else
    TMP_RULES=$(mktemp)
    fetch_file "commands/ai-handoff-codex.md" "$TMP_RULES"
    if [ ! -f "$AGENTS_FILE" ]; then
      printf '<!-- ai-handoff start -->\n\n' > "$AGENTS_FILE"
      cat "$TMP_RULES" >> "$AGENTS_FILE"
      printf '\n<!-- ai-handoff end -->\n' >> "$AGENTS_FILE"
      ok "Created AGENTS.md with ai-handoff instructions"
    else
      printf '\n<!-- ai-handoff start -->\n\n' >> "$AGENTS_FILE"
      cat "$TMP_RULES" >> "$AGENTS_FILE"
      printf '\n<!-- ai-handoff end -->\n' >> "$AGENTS_FILE"
      ok "Appended ai-handoff block to AGENTS.md"
    fi
    rm -f "$TMP_RULES"
  fi
else
  fetch_file "commands/ai-handoff-claude.md" "$DEST_COMMANDS/ai-handoff.md"
  ok "Installed slash command to $DEST_COMMANDS/ai-handoff.md"
fi

# ── write config (merge profile into defaults, never overwrite existing) ──────

CONFIG="$DEST_REVIEW/config.json"
if [ -f "$CONFIG" ]; then
  warn "config.json already exists — skipping (keeping your customizations)"
else
  TMP_DEFAULT=$(mktemp); TMP_PROFILE=$(mktemp)
  fetch_file "src/config.default.json"      "$TMP_DEFAULT"
  fetch_file "src/profiles/${PROFILE}.json" "$TMP_PROFILE"

  python3 - "$TMP_DEFAULT" "$TMP_PROFILE" "$CONFIG" <<'PYEOF'
import json, sys
default = json.load(open(sys.argv[1]))
profile = json.load(open(sys.argv[2]))
merged  = {**default, **profile}
with open(sys.argv[3], "w") as f:
    json.dump(merged, f, indent=2)
    f.write("\n")
PYEOF

  rm -f "$TMP_DEFAULT" "$TMP_PROFILE"
  ok "Created $CONFIG (profile: $PROFILE)"
fi

# ── merge PreToolUse hooks into .claude/settings.json (Claude Code only) ──────

if [ "$EDITOR" = "claude-code" ]; then
  SETTINGS=".claude/settings.json"
  COMMIT_HOOK_CMD="cd \"\$(git rev-parse --show-toplevel 2>/dev/null || echo .)\" && python3 .claude/review/git_commit_hook.py"
  PR_HOOK_CMD="cd \"\$(git rev-parse --show-toplevel 2>/dev/null || echo .)\" && python3 .claude/review/gh_pr_hook.py"

  _merge_hook() {
    local sfile="$1" hcmd="$2"
    python3 - "$sfile" "$hcmd" <<'PYEOF'
import json, sys
path = sys.argv[1]; hook_cmd = sys.argv[2]
with open(path) as f: d = json.load(f)
for block in d.get("hooks", {}).get("PreToolUse", []):
    for h in block.get("hooks", []):
        if hook_cmd in h.get("command", ""): sys.exit(0)
new_block = {"matcher": "Bash", "hooks": [{"type": "command", "command": hook_cmd, "timeout": 15}]}
d.setdefault("hooks", {}).setdefault("PreToolUse", []).append(new_block)
with open(path, "w") as f:
    json.dump(d, f, indent=2); f.write("\n")
PYEOF
  }

  if [ -f "$SETTINGS" ]; then
    _merge_hook "$SETTINGS" "$COMMIT_HOOK_CMD"
    _merge_hook "$SETTINGS" "$PR_HOOK_CMD"
    ok "Merged PreToolUse hooks into $SETTINGS"
  else
    mkdir -p "$(dirname "$SETTINGS")"
    python3 - "$SETTINGS" "$COMMIT_HOOK_CMD" "$PR_HOOK_CMD" <<'PYEOF'
import json, sys
path, cmd1, cmd2 = sys.argv[1], sys.argv[2], sys.argv[3]
d = {"hooks": {"PreToolUse": [
    {"matcher": "Bash", "hooks": [{"type": "command", "command": cmd1, "timeout": 15}]},
    {"matcher": "Bash", "hooks": [{"type": "command", "command": cmd2, "timeout": 15}]},
]}}
with open(path, "w") as f:
    json.dump(d, f, indent=2); f.write("\n")
PYEOF
    ok "Created $SETTINGS with PreToolUse hooks"
  fi
fi

# ── install commit-msg hook ───────────────────────────────────────────────────

COMMIT_MSG_HOOK=".git/hooks/commit-msg"
PRE_COMMIT_HOOK=".git/hooks/pre-commit"

# Migrate: strip ai-handoff gate block from pre-commit wherever it appears.
if [ -f "$PRE_COMMIT_HOOK" ] && grep -qE 'ai-handoff gate|Review-Before-Commit gate' \
   "$PRE_COMMIT_HOOK" 2>/dev/null; then
  _MIGRATE_TMP="${PRE_COMMIT_HOOK}.migrate.$$"
  _HAS_END_MARKER=0
  grep -qE '^# end ai-handoff gate' "$PRE_COMMIT_HOOK" 2>/dev/null && _HAS_END_MARKER=1
  awk -v has_end="$_HAS_END_MARKER" '
    /^# ai-handoff gate/           { in_block=1; next }
    /^# Review-Before-Commit gate/ { in_block=1; next }
    in_block && /^# end ai-handoff gate$/ { in_block=0; next }
    in_block && /^fi$/ && !has_end { in_block=0; next }
    !in_block { print }
  ' "$PRE_COMMIT_HOOK" > "$_MIGRATE_TMP"
  _REMAINING=$(grep -v '^\s*$' "$_MIGRATE_TMP" | grep -v '^#!/' | wc -l | tr -d ' ')
  if [ "$_REMAINING" = "0" ]; then
    rm -f "$PRE_COMMIT_HOOK" "$_MIGRATE_TMP"
    ok "Removed legacy pre-commit gate (migrated to commit-msg)"
  else
    mv "$_MIGRATE_TMP" "$PRE_COMMIT_HOOK"
    ok "Stripped ai-handoff gate block from pre-commit (kept other hook content)"
  fi
fi

if [ -f "$COMMIT_MSG_HOOK" ] && grep -q 'ai-handoff gate' "$COMMIT_MSG_HOOK" 2>/dev/null; then
  warn "commit-msg hook already installed — skipping"
else
  if [ ! -f "$COMMIT_MSG_HOOK" ]; then
    echo "#!/bin/sh" > "$COMMIT_MSG_HOOK"
    chmod +x "$COMMIT_MSG_HOOK"
  fi

  cat >> "$COMMIT_MSG_HOOK" <<'HOOK_BODY'

# ai-handoff gate — installed by ai-handoff/install.sh
# Supports both install paths: .ai-handoff/ (Cursor) and .claude/review/ (Claude Code)
_RBC_GATE=""
if [ -f ".ai-handoff/review_gate.py" ]; then
  _RBC_GATE=".ai-handoff/review_gate.py"
elif [ -f ".claude/review/review_gate.py" ]; then
  _RBC_GATE=".claude/review/review_gate.py"
fi
if [ -n "$_RBC_GATE" ]; then
  if [ "${GIT_SKIP_REVIEW:-}" = "1" ]; then
    true
  else
    # $1 is the commit-msg file — read the actual message being committed
    _RBC_MSG=$(cat "$1" 2>/dev/null || true)
    if echo "$_RBC_MSG" | grep -q '\[skip-review\]'; then
      python3 "$_RBC_GATE" log-skip --message "$_RBC_MSG" 2>/dev/null || true
    else
      _RBC_STATUS=$(python3 "$_RBC_GATE" status 2>/dev/null)
      _RBC_ALLOW=$(echo "$_RBC_STATUS" | python3 -c "
import sys, json
d = json.load(sys.stdin)
print('yes' if d.get('would_allow_commit') else 'no')
" 2>/dev/null)
      if [ "$_RBC_ALLOW" = "no" ]; then
        echo ""
        echo "┌──────────────────────────────────────────────────────────────┐"
        echo "│  REVIEW REQUIRED                                              │"
        echo "│                                                               │"
        echo "│  Claude Code: run /ai-handoff, then commit.                  │"
        echo "│  Cursor/Codex: let the AI agent run the review, then commit. │"
        echo "│  Or: git commit -m \"[skip-review] <message>\"               │"
        echo "│                                                               │"
        echo "│  Emergency override:                                          │"
        echo "│    python3 \"$_RBC_GATE\" mark \\                             │"
        echo "│      --mode override --reason \"<your reason>\"              │"
        echo "└──────────────────────────────────────────────────────────────┘"
        echo ""
        exit 1
      fi
    fi
  fi
fi
# end ai-handoff gate
HOOK_BODY

  ok "Appended ai-handoff gate to $COMMIT_MSG_HOOK"
fi

# ── update .gitignore ─────────────────────────────────────────────────────────

for entry in "$DEST_REVIEW/log.jsonl" "$DEST_REVIEW/.last_review.json" \
             "$DEST_REVIEW/.quiz_session.json" "$DEST_REVIEW/branches/"; do
  if ! grep -qF "$entry" .gitignore 2>/dev/null; then
    echo "$entry" >> .gitignore
  fi
done
ok "Updated .gitignore"

# ── done ──────────────────────────────────────────────────────────────────────

echo ""
echo "────────────────────────────────────────────────────"
echo "✓ ai-handoff installed (editor: $EDITOR)"
echo ""
echo "  Customize thresholds:  edit $CONFIG"
echo "  Skip a commit:         git commit -m \"[skip-review] message\""
echo "  Manual override:       python3 $DEST_REVIEW/review_gate.py mark --mode override --reason \"...\""
echo ""
if [ "$EDITOR" = "cursor" ]; then
  echo "  Cursor: the AI agent will follow .cursor/rules/ai-handoff.md automatically."
  echo "  The git hook blocks commits at the shell level if no review is recorded."
elif [ "$EDITOR" = "codex" ]; then
  echo "  Codex: the AI agent will follow the ai-handoff block in AGENTS.md automatically."
  echo "  The git hook blocks commits at the shell level if no review is recorded."
else
  echo "  Reload Claude Code (or open /hooks) to activate the PreToolUse hooks."
fi
echo ""
echo "  Optional CI check (copy to your repo):"
echo "    curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/main/.github/workflows/ai-handoff-check.yml \\"
echo "      -o .github/workflows/ai-handoff-check.yml"
echo ""
