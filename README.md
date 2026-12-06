# ai-handoff

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

A tool for Claude Code, Cursor and Codex that ensures developers understand every AI-written change before it enters the repository.

When the AI tries to `git commit`, a hook intercepts it, checks the size and risk of the staged diff, and — if review is required — runs an interactive quiz: explain the change, ask 3–5 targeted questions, record answers. The commit is only allowed once the developer has demonstrated understanding.

## Why ai-handoff exists

AI is writing code faster than developers can understand it. That is not a complaint — it is the point. But somewhere in that speed, something quietly breaks.

A developer asks an AI to implement a feature. The AI writes 400 lines across six files, explains what it did in a paragraph, and asks: "Want me to commit this?" The developer skims the summary, says yes, and the code ships. The tests pass. The PR gets approved. Nobody catches that the developer could not have explained what the new middleware actually does, or what would happen if the token expired mid-request, or why the retry logic runs before the cache check.

That is the gap `ai-handoff` fills.

**The problem is not the code. The problem is ownership.**

When a developer commits code, they are not just saving a file — they are claiming ownership of it. They are saying: *I understand what this does, I stand behind it, and I can maintain it.* That contract exists whether the code was written by a human or an AI. But AI makes it easy to skip it.

`ai-handoff` is the moment when AI-written code transfers to the developer. It works like this:

- Before any commit, the developer has to show they understood what the AI wrote — not just that they read the summary, but step by step, that they can reason about the actual behavior.
- The AI explains the change in plain language: what changed, what files, what the impact is, and why this approach over the alternative.
- Then it asks questions. Not trivia — questions that require the developer to think. What breaks if this input is null? Which test covers this path? What could go wrong in production?
- Only after the developer has worked through those questions is the commit allowed.

**This is not code review.**

Code review checks quality, correctness, and team standards. Your CI pipeline, your linters, your reviewers — they already do that. `ai-handoff` is not competing with any of those. It is doing something they cannot: verifying that the person committing the code actually read it.

The developer is claiming ownership of AI-generated code. `ai-handoff` makes that claim real. You cannot commit it until you own it — and you do not own it until you can explain it.

The simplest version of this idea: *I understood what the AI wrote before committing.* That sentence is the entire purpose of this tool.

## What this does and doesn't guarantee

**What it does:**
- Prompts the developer to explain the change and answer questions before every large or risky commit.
- Records that a quiz happened (token, timestamp, score, Q&A) in a local audit log and in the PR description.
- Blocks accidental commits when no review has been recorded for the current diff.

**What it cannot do:**
- Prove that a human actually understood anything. The AI asks the questions, grades the answers, and records the result. A cooperative but inattentive developer, or a non-compliant model, can produce a passing score without genuine understanding.
- Prevent a motivated bypass. `git commit --no-verify`, `GIT_SKIP_REVIEW=1`, direct edits to `.claude/review/.last_review.json`, or removing the hook entirely all sidestep the local gates.
- Match fingerprints in the CI check to specific commits. The fingerprints in the PR description come from staged-diff hashes at review time, not from commit SHAs, so the CI check can only verify that *a* review record exists — not that it covers *this* commit.

**What reviewers can rely on:**
- CI is the only check that runs outside the developer's machine. It verifies that an `## AI Handoff Reviews` block with a fingerprint marker is present in the PR. Even that is a record-exists check, not a proof of understanding.

## How it works

**Claude Code**
```
AI runs: git commit -m "..."
      ↓
PreToolUse hook fires → review_gate.py status
      ↓
Large diff or risky files?
  No  → commit passes through
  Yes → AI denied, told to run /ai-handoff
      ↓
/ai-handoff skill:
  1. Run tests + scan
  2. Explain the change (what/files/impact/why)
  3. Ask 3–5 questions, one at a time
  4. Record review → update PR description
      ↓
Next git commit → passes through
```

**Cursor**
```
AI runs: git commit -m "..."
      ↓
commit-msg git hook fires → review_gate.py status
      ↓
Large diff or risky files?
  No  → commit passes through
  Yes → commit blocked at shell level
      ↓
AI agent follows .cursor/rules/ai-handoff.md:
  1. Run tests + scan
  2. Explain the change (what/files/impact/why)
  3. Ask 3–5 questions, one at a time
  4. Record review → update PR description
      ↓
Next git commit → passes through
```

**Codex**
```
AI runs: git commit -m "..."
      ↓
commit-msg git hook fires → review_gate.py status
      ↓
Large diff or risky files?
  No  → commit passes through
  Yes → commit blocked at shell level
      ↓
AI agent follows AGENTS.md ai-handoff section:
  1. Run tests + scan
  2. Explain the change (what/files/impact/why)
  3. Ask 3–5 questions, one at a time
  4. Record review → update PR description
      ↓
Next git commit → passes through
```

**Skip a commit** (quick fixes, typos): add `[skip-review]` to the message:
```bash
git commit -m "[skip-review] fix button label typo"
```
The bypass is logged automatically — the commit message, files changed, and timestamp are recorded in the branch audit trail and appear in the PR description under **Skipped Commits**. Skips are visible to reviewers; they are not silent.

## Requirements

- Python 3.9+
- Claude Code CLI, Cursor, or Codex CLI
- `gh` CLI (optional — for PR description updates and CI check)
- Git repo

## Install

**Same one-liner for Claude Code, Cursor, and Codex — editor is auto-detected:**
```bash
curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/main/install.sh \
  -o /tmp/ai-handoff-install.sh && sh /tmp/ai-handoff-install.sh
```

The installer detects your editor from the `.cursor/` directory, `TERM_PROGRAM` environment variable, or `CODEX` environment variable and installs the right files automatically.

**Force a specific editor:**
```bash
sh install.sh --editor cursor      # force Cursor
sh install.sh --editor codex       # force Codex
sh install.sh --editor claude-code # force Claude Code
```

**Or clone and run locally:**
```bash
git clone https://github.com/ampspaul/ai-handoff
cd your-project
sh ../ai-handoff/install.sh
```

**With an explicit language profile:**
```bash
sh install.sh --profile react   # python | nodejs | react | typescript | java | csharp | rust | generic
```

If no profile is given, the installer auto-detects your stack from files in the repo root and asks you to confirm. For JavaScript repos it looks inside `package.json` to distinguish React, TypeScript, and plain Node.

## Uninstall

Same command for both editors — editor is auto-detected:
```bash
curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/main/uninstall.sh \
  -o /tmp/ai-handoff-uninstall.sh && sh /tmp/ai-handoff-uninstall.sh
```

Or from a local clone:
```bash
sh ../ai-handoff/uninstall.sh
```

**Force a specific editor:**
```bash
sh uninstall.sh --editor cursor
sh uninstall.sh --editor claude-code
```

## Customize

Works the same for both editors. Edit the config in your repo after installing:
- **Claude Code:** `.claude/review/config.json`
- **Cursor:** `.ai-handoff/config.json`

```json
{
  "small_change_lines": 20,
  "build_cmd": "",
  "test_cmd": "pytest -x -q --tb=short",
  "scan_cmd": "ruff check src/",
  "risky_patterns": [
    "auth", "billing", "payment", "secret", "token", "password",
    "migration", "security", "middleware", "stripe", "jwt",
    "your-custom-pattern"
  ]
}
```

| Field | Description |
|---|---|
| `small_change_lines` | Diffs at or under this line count skip review (unless risky files) |
| `build_cmd` | Build command to run before the quiz — leave blank to skip |
| `test_cmd` | Test command — leave blank to skip |
| `scan_cmd` | Lint/security scan — leave blank to skip |
| `risky_patterns` | Substrings matched against changed file paths — always requires review |
| `excluded_files` | Glob patterns excluded from line counts only (lockfiles, `*.min.js`, `dist/*`, etc.) — they still appear in the fingerprint, so changing them after `start-quiz` invalidates the session token |

## Language profiles

The installer sets `test_cmd` and `scan_cmd` for your stack:

| Profile | Auto-detected when | test_cmd | scan_cmd |
|---|---|---|---|
| `python` | `pyproject.toml` / `setup.py` | `pytest -x -q --tb=short` | `ruff check src/` |
| `react` | `package.json` contains `"react"` | `npm test -- --watchAll=false` | `eslint src/ --ext .js,.jsx,.ts,.tsx` |
| `typescript` | `tsconfig.json` present | `npm test -- --passWithNoTests` | `eslint src/ --ext .ts,.tsx` |
| `nodejs` | `package.json` (no React/TS) | `npm test` | `npx eslint src/` |
| `java` | `pom.xml` / `build.gradle` | `mvn test -q` | `mvn checkstyle:check` |
| `rust` | `Cargo.toml` | `cargo test` | `cargo clippy -- -D warnings` |
| `csharp` | `*.csproj` | `dotnet test -q` | `dotnet build /p:TreatWarningsAsErrors=true` |
| `generic` | nothing matched | _(empty)_ | _(empty)_ |

You can always change these in `config.json` after install.

## What gets installed

**Claude Code**
```
your-repo/
├── .claude/
│   ├── commands/
│   │   └── ai-handoff.md             ← slash command skill (/ai-handoff)
│   ├── review/
│   │   ├── review_gate.py            ← gate script
│   │   ├── git_commit_hook.py        ← PreToolUse hook (blocks commits without review)
│   │   ├── gh_pr_hook.py             ← PreToolUse hook (injects review block into PRs)
│   │   ├── ci_check.py               ← CI check script
│   │   └── config.json               ← your customizable config
│   └── settings.json                 ← PreToolUse hook registrations (merged, not replaced)
└── .git/hooks/commit-msg             ← gate block appended (not replaced)
```

**Cursor**
```
your-repo/
├── .cursor/
│   └── rules/
│       └── ai-handoff.md             ← Cursor rules file (auto-applied by AI agent)
├── .ai-handoff/
│   ├── review_gate.py                ← gate script
│   ├── git_commit_hook.py            ← installed but not wired (no PreToolUse in Cursor)
│   ├── gh_pr_hook.py                 ← installed but not wired (no PreToolUse in Cursor)
│   ├── ci_check.py                   ← CI check script
│   └── config.json                   ← your customizable config
└── .git/hooks/commit-msg             ← gate block appended (primary enforcement in Cursor)
```

**Codex**
```
your-repo/
├── AGENTS.md                         ← ai-handoff block appended (guarded, not replaced)
├── .ai-handoff/
│   ├── review_gate.py                ← gate script
│   ├── git_commit_hook.py            ← installed but not wired (no PreToolUse in Codex)
│   ├── gh_pr_hook.py                 ← installed but not wired (no PreToolUse in Codex)
│   ├── ci_check.py                   ← CI check script
│   └── config.json                   ← your customizable config
└── .git/hooks/commit-msg             ← gate block appended (primary enforcement in Codex)
```

Files added to `.gitignore` automatically:

| | Claude Code | Cursor / Codex |
|---|---|---|
| Audit log | `.claude/review/log.jsonl` | `.ai-handoff/log.jsonl` |
| Review cache | `.claude/review/.last_review.json` | `.ai-handoff/.last_review.json` |
| Quiz token | `.claude/review/.quiz_session.json` | `.ai-handoff/.quiz_session.json` |
| Branch reviews | `.claude/review/branches/` | `.ai-handoff/branches/` |

## Safe to install alongside existing hooks

- **`.git/hooks/commit-msg`** — the installer appends a guarded block; it never replaces an existing hook. Uses `commit-msg` (not `pre-commit`) so it does not conflict with linters or formatters.
- **`.claude/settings.json`** (Claude Code only) — the installer merges the new hook entries; existing hooks are preserved.
- **`.claude/commands/`** (Claude Code) / **`.cursor/rules/`** (Cursor) — each skill is a separate file; no naming conflicts unless you already have `ai-handoff.md`.
- **`AGENTS.md`** (Codex) — the installer appends a guarded block between `<!-- ai-handoff start -->` and `<!-- ai-handoff end -->` markers; existing content is never touched. Uninstall strips only that block.

## CI check (optional)

Copy `.github/workflows/ai-handoff-check.yml` from this repo to yours. It runs on every PR and fails if any changed file matches a risky pattern but the PR description has no `## AI Handoff Reviews` section.

```bash
curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/main/.github/workflows/ai-handoff-check.yml \
  -o .github/workflows/ai-handoff-check.yml
```

## PR description updates

After each completed review, the skill updates the open PR description (replacing an existing section if present, appending if not):

```markdown
## AI Handoff Reviews

*2 commit reviews, 1 commit skipped with [skip-review] recorded on this branch before merging*

### Commit 1 — added debounce to search input

What changed: added debounce to search input. Files: SearchBar.tsx. Impact: fewer API calls. Why: user kept triggering on every keystroke; alternative was throttle but debounce fits better here.

**Q&A**

**Q1:** What happens if the debounce delay is set to 0?
> It fires on every keystroke — same as before the fix ✓

**Score:** 3/3 first-try correct · Reviewed 2026-11-28

### Skipped Commits

- **[skip-review] fix button label typo** · 1 file · 2026-11-28 · `[skip-review]`
```

## Audit log

Every review is appended to `log.jsonl` (gitignored) in the install directory:
- **Claude Code:** `.claude/review/log.jsonl`
- **Cursor:** `.ai-handoff/log.jsonl`

Each entry includes timestamp, fingerprint, files, lines changed, score, explanation, and full Q&A. `[skip-review]` bypasses are also logged with `"mode": "skip"` so the local trail is complete — nothing is silent.

## Testing

Run the Python unit tests:
```bash
python3 -m pytest -q tests/
```

Run the shell integration tests (creates temp git repos, installs, exercises the hook, uninstalls — covers both Claude Code and Cursor):
```bash
sh tests/test_install.sh
```

The integration test suite runs 35 assertions: 19 for Claude Code and 16 for Cursor, covering install paths, file locations, git hook behavior, gate enforcement, skip-review logging, rules file content, and uninstall cleanup.
