# ai-handoff

A Claude Code skill that ensures developers understand every AI-written change before it enters the repository.

When Claude tries to `git commit`, a hook intercepts it, checks the size and risk of the staged diff, and — if review is required — runs an interactive quiz: explain the change, ask 3–5 targeted questions, record answers. The commit is only allowed once the developer has demonstrated understanding.

## Why ai-handoff exists

AI is writing code faster than developers can understand it. That is not a complaint — it is the point. But somewhere in that speed, something quietly breaks.

A developer asks Claude to implement a feature. Claude writes 400 lines across six files, explains what it did in a paragraph, and asks: "Want me to commit this?" The developer skims the summary, says yes, and the code ships. The tests pass. The PR gets approved. Nobody catches that the developer could not have explained what the new middleware actually does, or what would happen if the token expired mid-request, or why the retry logic runs before the cache check.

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

## How it works

```
Claude runs: git commit -m "..."
      ↓
PreToolUse hook fires → review_gate.py status
      ↓
Large diff or risky files?
  No  → commit passes through
  Yes → Claude denied, told to run /ai-handoff
      ↓
/ai-handoff skill:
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

## Requirements

- Python 3.9+
- Claude Code CLI
- `gh` CLI (optional — for PR description updates)
- Git repo

## Install

**One-liner:**
```bash
curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/main/install.sh | sh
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

```bash
curl -fsSL https://raw.githubusercontent.com/ampspaul/ai-handoff/main/uninstall.sh | sh
```

Or from a local clone:
```bash
sh ../ai-handoff/uninstall.sh
```

## Customize

Edit `.claude/review/config.json` in your repo after installing:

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

```
your-repo/
├── .claude/
│   ├── commands/
│   │   └── ai-handoff.md   ← slash command skill
│   ├── review/
│   │   ├── review_gate.py            ← gate script
│   │   ├── git_commit_hook.py        ← PreToolUse hook script
│   │   └── config.json               ← your customizable config
│   └── settings.json                 ← PreToolUse hook registration (merged)
└── .git/hooks/pre-commit             ← gate block appended (not replaced)
```

Files added to `.gitignore` automatically:
- `.claude/review/log.jsonl` — local audit log
- `.claude/review/.last_review.json` — review state cache

## Safe to install alongside existing hooks

- **`.claude/settings.json`** — the installer merges the new hook entry; existing hooks are preserved.
- **`.git/hooks/pre-commit`** — the installer appends a guarded block; it never replaces an existing hook.
- **`.claude/commands/`** — each skill is a separate file; no naming conflicts unless you already have `ai-handoff.md`.

## PR description updates

After each completed review, the skill appends a block to the open PR description (if one exists):

```markdown
## AI Code Review

**What changed:** ...
**Files:** ...
**Impact:** ...
**Why:** ...

**Tests/Scan:** 42 passed · scan clean

### Q&A
**Q1:** What happens if the token is null here?
> The middleware returns 401 before reaching the handler ✓

**Score:** 3/3 first-try correct · Reviewed 2026-11-28
```

## Audit log

Every review is appended to `.claude/review/log.jsonl` (gitignored). Each entry includes timestamp, fingerprint, files, lines changed, score, explanation, and full Q&A.
