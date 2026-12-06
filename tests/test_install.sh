#!/bin/sh
# Integration test for install.sh / uninstall.sh.
# Creates a temp git repo, installs ai-handoff, exercises the hook, then uninstalls.
# Run from the ai-handoff repo root: sh tests/test_install.sh

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMPDIR="/tmp/ai-handoff-test-$$"
PASS=0
FAIL=0

pass() { echo "✓ $1"; PASS=$((PASS + 1)); }
fail() { echo "✗ FAIL: $1"; FAIL=$((FAIL + 1)); }

# Note: use "$@" (not eval) so special characters like # are preserved.
assert_true() {
  label="$1"; shift
  if "$@" >/dev/null 2>&1; then
    pass "$label"
  else
    fail "$label"
  fi
}

assert_false() {
  label="$1"; shift
  if "$@" >/dev/null 2>&1; then
    fail "$label"
  else
    pass "$label"
  fi
}

cleanup() {
  cd /
  rm -rf "$TMPDIR"
}
trap cleanup EXIT

echo "── Setting up temp repo in $TMPDIR ──"
mkdir -p "$TMPDIR"
cd "$TMPDIR"
git init -q
git config user.email "test@example.com"
git config user.name "Test"

# ── Install ───────────────────────────────────────────────────────────────────

echo ""
echo "── Installing (profile: generic) ──"
if sh "$REPO_DIR/install.sh" --profile generic >/dev/null 2>&1; then
  echo "Install complete."
else
  fail "install.sh returned non-zero"
  echo "Aborting: install failed."
  exit 1
fi

# 1. commit-msg hook exists and contains our gate marker
assert_true  "commit-msg hook created" test -f ".git/hooks/commit-msg"
assert_true  "commit-msg hook has ai-handoff gate" \
  grep -qE 'ai-handoff gate' .git/hooks/commit-msg

# 2. settings.json has both hook commands
assert_true  "settings.json has git_commit_hook" grep -q "git_commit_hook.py" .claude/settings.json
assert_true  "settings.json has gh_pr_hook"      grep -q "gh_pr_hook.py"      .claude/settings.json

# 3. .gitignore has log.jsonl
assert_true  "gitignore has log.jsonl"            grep -q "log.jsonl" .gitignore

# 4. commit-msg hook is valid shell syntax
assert_true  "commit-msg hook passes sh -n"       sh -n .git/hooks/commit-msg

# ── Large change requires review ──────────────────────────────────────────────

echo ""
echo "── Testing gate: large change ──"
printf '%s\n' $(seq 1 25) > bigfile.txt
git add bigfile.txt

STATUS=$(python3 .claude/review/review_gate.py status 2>/dev/null)
if echo "$STATUS" | python3 -c "
import sys, json
d = json.load(sys.stdin)
sys.exit(0 if not d.get('would_allow_commit') else 1)
" 2>/dev/null; then
  pass "large change (25 lines) requires review"
else
  fail "large change (25 lines) requires review"
fi

# ── [skip-review] commit passes ───────────────────────────────────────────────

echo ""
echo "── Testing skip-review commit ──"
if git commit -m "[skip-review] test skip" >/dev/null 2>&1; then
  pass "skip-review commit succeeds"
else
  fail "skip-review commit succeeds"
fi

# ── Small change passes ───────────────────────────────────────────────────────

echo ""
echo "── Testing small change ──"
echo "one line" > small.txt
git add small.txt

STATUS=$(python3 .claude/review/review_gate.py status 2>/dev/null)
if echo "$STATUS" | python3 -c "
import sys, json
d = json.load(sys.stdin)
sys.exit(0 if d.get('would_allow_commit') and d.get('reason') == 'small change' else 1)
" 2>/dev/null; then
  pass "1-line change is small change (would_allow_commit: true)"
else
  fail "1-line change is small change (would_allow_commit: true)"
fi

# ── Pre-commit migration ──────────────────────────────────────────────────────

echo ""
echo "── Testing pre-commit migration ──"

# Case 1: pre-commit entirely ours → should be deleted
mkdir -p .git/hooks
cat > .git/hooks/pre-commit <<'HOOKEOF'
#!/bin/sh
# ai-handoff gate — installed by install.sh
if true; then
  echo "review required"
  exit 1
fi
# end ai-handoff gate
HOOKEOF
chmod +x .git/hooks/pre-commit
sh "$REPO_DIR/install.sh" --profile generic >/dev/null 2>&1 || true
assert_false "pre-commit entirely ours: deleted after migration" test -f ".git/hooks/pre-commit"

# Case 2: pre-commit with our block plus other content → keep other, strip ours
cat > .git/hooks/pre-commit <<'HOOKEOF'
#!/bin/sh
# user existing hook
echo "running linter"

# ai-handoff gate — installed by install.sh
if true; then
  exit 1
fi
# end ai-handoff gate

echo "lint done"
HOOKEOF
chmod +x .git/hooks/pre-commit
sh "$REPO_DIR/install.sh" --profile generic >/dev/null 2>&1 || true
if [ -f ".git/hooks/pre-commit" ]; then
  if grep -q "running linter" .git/hooks/pre-commit && \
     grep -q "lint done"      .git/hooks/pre-commit && \
     ! grep -qE "ai-handoff gate" .git/hooks/pre-commit; then
    pass "pre-commit with other content: gate stripped, rest kept"
  else
    fail "pre-commit with other content: gate stripped, rest kept"
  fi
  assert_true "stripped pre-commit passes sh -n" sh -n .git/hooks/pre-commit
else
  fail "pre-commit with other content: hook file should still exist"
fi

# Case 3: no pre-commit → none created by install
rm -f .git/hooks/pre-commit
sh "$REPO_DIR/install.sh" --profile generic >/dev/null 2>&1 || true
assert_false "no pre-commit: install doesn't create one" test -f ".git/hooks/pre-commit"

# ── Uninstall ─────────────────────────────────────────────────────────────────

echo ""
echo "── Uninstalling ──"
sh "$REPO_DIR/uninstall.sh" >/dev/null 2>&1 || true

assert_false "review_gate.py removed"     test -f ".claude/review/review_gate.py"
assert_false "git_commit_hook.py removed" test -f ".claude/review/git_commit_hook.py"

if [ -f ".git/hooks/commit-msg" ]; then
  assert_false "commit-msg hook no longer has ai-handoff gate" \
    grep -qE "ai-handoff gate" .git/hooks/commit-msg
else
  pass "commit-msg hook removed entirely"
fi

# ── Cursor install ────────────────────────────────────────────────────────────

echo ""
echo "── Testing Cursor install (--editor cursor) ──"

CURSOR_TMPDIR="/tmp/ai-handoff-cursor-test-$$"
mkdir -p "$CURSOR_TMPDIR"
cd "$CURSOR_TMPDIR"
git init -q
git config user.email "test@example.com"
git config user.name "Test"

# Simulate a Cursor project by creating .cursor/ directory
mkdir -p .cursor

if sh "$REPO_DIR/install.sh" --profile generic --editor cursor >/dev/null 2>&1; then
  echo "Cursor install complete."
else
  fail "cursor install.sh returned non-zero"
fi

# 1. Scripts installed to .ai-handoff/ not .claude/review/
assert_true  "cursor: review_gate.py in .ai-handoff/"     test -f ".ai-handoff/review_gate.py"
assert_true  "cursor: config.json in .ai-handoff/"        test -f ".ai-handoff/config.json"
assert_false "cursor: no .claude/review/ created"         test -d ".claude/review"

# 2. Rules file installed to .cursor/rules/
assert_true  "cursor: .cursor/rules/ai-handoff.md exists" test -f ".cursor/rules/ai-handoff.md"
assert_false "cursor: no .claude/commands/ created"       test -d ".claude/commands"

# 3. No .claude/settings.json (PreToolUse hooks not for Cursor)
assert_false "cursor: no .claude/settings.json created"   test -f ".claude/settings.json"

# 4. commit-msg hook created and valid
assert_true  "cursor: commit-msg hook created"            test -f ".git/hooks/commit-msg"
assert_true  "cursor: commit-msg hook has ai-handoff gate" \
  grep -qE 'ai-handoff gate' .git/hooks/commit-msg
assert_true  "cursor: commit-msg hook passes sh -n"       sh -n .git/hooks/commit-msg

# 5. commit-msg hook detects .ai-handoff/ path
assert_true  "cursor: hook references .ai-handoff path" \
  grep -q '\.ai-handoff/review_gate\.py' .git/hooks/commit-msg

# 6. .gitignore uses .ai-handoff/ paths
assert_true  "cursor: gitignore has .ai-handoff/log.jsonl" \
  grep -q '\.ai-handoff/log\.jsonl' .gitignore
assert_false "cursor: gitignore does not have .claude/review paths" \
  grep -q '\.claude/review/log\.jsonl' .gitignore

# 7. Gate works with .ai-handoff/ scripts
printf '%s\n' $(seq 1 25) > bigfile.txt
git add bigfile.txt
STATUS=$(python3 .ai-handoff/review_gate.py status 2>/dev/null)
if echo "$STATUS" | python3 -c "
import sys, json
d = json.load(sys.stdin)
sys.exit(0 if not d.get('would_allow_commit') else 1)
" 2>/dev/null; then
  pass "cursor: large change requires review"
else
  fail "cursor: large change requires review"
fi

# 8. [skip-review] commit passes
if git commit -m "[skip-review] test cursor skip" >/dev/null 2>&1; then
  pass "cursor: skip-review commit succeeds"
else
  fail "cursor: skip-review commit succeeds"
fi

# 9. Cursor rules file has no .claude/ references (only .ai-handoff/)
if grep -q '\.claude/' .cursor/rules/ai-handoff.md 2>/dev/null; then
  fail "cursor: rules file contains .claude/ references"
else
  pass "cursor: rules file has no .claude/ references"
fi

# ── Cursor uninstall ───────────────────────────────────────────────────────────

echo ""
echo "── Uninstalling Cursor ──"
sh "$REPO_DIR/uninstall.sh" --editor cursor >/dev/null 2>&1 || true

assert_false "cursor: review_gate.py removed"           test -f ".ai-handoff/review_gate.py"
assert_false "cursor: git_commit_hook.py removed"       test -f ".ai-handoff/git_commit_hook.py"
assert_false "cursor: .cursor/rules/ai-handoff.md removed" test -f ".cursor/rules/ai-handoff.md"

if [ -f ".git/hooks/commit-msg" ]; then
  assert_false "cursor: commit-msg hook no longer has ai-handoff gate" \
    grep -qE "ai-handoff gate" .git/hooks/commit-msg
else
  pass "cursor: commit-msg hook removed entirely"
fi

rm -rf "$CURSOR_TMPDIR"
cd /

# ── Codex install ─────────────────────────────────────────────────────────────

echo ""
echo "── Testing Codex install (--editor codex) ──"

CODEX_TMPDIR="/tmp/ai-handoff-codex-test-$$"
mkdir -p "$CODEX_TMPDIR"
cd "$CODEX_TMPDIR"
git init -q
git config user.email "test@example.com"
git config user.name "Test"

if sh "$REPO_DIR/install.sh" --profile generic --editor codex >/dev/null 2>&1; then
  echo "Codex install complete."
else
  fail "codex install.sh returned non-zero"
fi

# 1. Scripts installed to .ai-handoff/ not .claude/review/
assert_true  "codex: review_gate.py in .ai-handoff/"     test -f ".ai-handoff/review_gate.py"
assert_true  "codex: config.json in .ai-handoff/"        test -f ".ai-handoff/config.json"
assert_false "codex: no .claude/review/ created"         test -d ".claude/review"

# 2. AGENTS.md created with ai-handoff block
assert_true  "codex: AGENTS.md created"                  test -f "AGENTS.md"
assert_true  "codex: AGENTS.md has ai-handoff start"     grep -q "ai-handoff start" AGENTS.md
assert_true  "codex: AGENTS.md has review instructions"  grep -q "review_gate.py" AGENTS.md
assert_false "codex: no .cursor/rules/ created"          test -d ".cursor/rules"

# 3. No .claude/settings.json (no PreToolUse hooks for Codex)
assert_false "codex: no .claude/settings.json created"   test -f ".claude/settings.json"

# 4. commit-msg hook created and valid
assert_true  "codex: commit-msg hook created"            test -f ".git/hooks/commit-msg"
assert_true  "codex: commit-msg hook has ai-handoff gate" \
  grep -qE 'ai-handoff gate' .git/hooks/commit-msg
assert_true  "codex: commit-msg hook passes sh -n"       sh -n .git/hooks/commit-msg

# 5. commit-msg hook detects .ai-handoff/ path
assert_true  "codex: hook references .ai-handoff path" \
  grep -q '\.ai-handoff/review_gate\.py' .git/hooks/commit-msg

# 6. .gitignore uses .ai-handoff/ paths
assert_true  "codex: gitignore has .ai-handoff/log.jsonl" \
  grep -q '\.ai-handoff/log\.jsonl' .gitignore

# 7. Gate works with .ai-handoff/ scripts
printf '%s\n' $(seq 1 25) > bigfile.txt
git add bigfile.txt
STATUS=$(python3 .ai-handoff/review_gate.py status 2>/dev/null)
if echo "$STATUS" | python3 -c "
import sys, json
d = json.load(sys.stdin)
sys.exit(0 if not d.get('would_allow_commit') else 1)
" 2>/dev/null; then
  pass "codex: large change requires review"
else
  fail "codex: large change requires review"
fi

# 8. [skip-review] commit passes
if git commit -m "[skip-review] test codex skip" >/dev/null 2>&1; then
  pass "codex: skip-review commit succeeds"
else
  fail "codex: skip-review commit succeeds"
fi

# 9. Second install run is idempotent (no duplicate AGENTS.md block)
sh "$REPO_DIR/install.sh" --profile generic --editor codex >/dev/null 2>&1 || true
BLOCK_COUNT=$(grep -c "ai-handoff start" AGENTS.md 2>/dev/null || echo 0)
if [ "$BLOCK_COUNT" = "1" ]; then
  pass "codex: second install does not duplicate AGENTS.md block"
else
  fail "codex: second install does not duplicate AGENTS.md block"
fi

# ── Codex uninstall ────────────────────────────────────────────────────────────

echo ""
echo "── Uninstalling Codex ──"
sh "$REPO_DIR/uninstall.sh" --editor codex >/dev/null 2>&1 || true

assert_false "codex: review_gate.py removed"           test -f ".ai-handoff/review_gate.py"
assert_false "codex: git_commit_hook.py removed"       test -f ".ai-handoff/git_commit_hook.py"
assert_false "codex: AGENTS.md removed"                test -f "AGENTS.md"

if [ -f ".git/hooks/commit-msg" ]; then
  assert_false "codex: commit-msg hook no longer has ai-handoff gate" \
    grep -qE "ai-handoff gate" .git/hooks/commit-msg
else
  pass "codex: commit-msg hook removed entirely"
fi

# 10. AGENTS.md with pre-existing content: only our block is stripped
mkdir -p "$CODEX_TMPDIR/existing-agents"
cd "$CODEX_TMPDIR/existing-agents"
git init -q
git config user.email "test@example.com"
git config user.name "Test"
cat > AGENTS.md <<'EXISTINGEOF'
# Project Agents

These are project-level instructions for all AI agents.

EXISTINGEOF
sh "$REPO_DIR/install.sh" --profile generic --editor codex >/dev/null 2>&1 || true
assert_true  "codex-existing: AGENTS.md still has original content" \
  grep -q "Project Agents" AGENTS.md
assert_true  "codex-existing: AGENTS.md has ai-handoff block" \
  grep -q "ai-handoff start" AGENTS.md
sh "$REPO_DIR/uninstall.sh" --editor codex >/dev/null 2>&1 || true
assert_true  "codex-existing: uninstall keeps original content" \
  grep -q "Project Agents" AGENTS.md
assert_false "codex-existing: uninstall removes ai-handoff block" \
  grep -q "ai-handoff start" AGENTS.md
assert_true  "codex-existing: AGENTS.md not deleted (had other content)" \
  test -f "AGENTS.md"

rm -rf "$CODEX_TMPDIR"
cd /

# ── Summary ───────────────────────────────────────────────────────────────────

echo ""
echo "────────────────────────────────────"
echo "Results: $PASS passed, $FAIL failed"

[ "$FAIL" = "0" ]
