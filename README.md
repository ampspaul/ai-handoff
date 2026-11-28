# ai-handoff

A Claude Code skill that ensures developers understand every AI-written change before it enters the repository.

When Claude tries to `git commit`, a hook intercepts it, checks the size and risk of the staged diff, and — if review is required — runs an interactive quiz: explain the change, ask 3–5 targeted questions, record answers. The commit is only allowed once the developer has demonstrated understanding.

## Why this exists

As AI writes more and more of the code that ships, there is a real risk that developers become approvers rather than owners — merging changes they did not fully understand. This tool addresses that gap.

It is **not a code review tool**. Code review is about quality, correctness, and team standards. This is about something more fundamental: does the developer who is committing this code actually understand what it does?

The name `ai-handoff` captures the moment this tool guards — when AI-written code transfers ownership to the developer. You cannot commit it until you can explain it.

---

**Other names considered, and what they each capture:**

*Focused on understanding and comprehension*
- `ai-commit-understood` — "I understood what the AI wrote before committing"
- `explain-before-commit` — what it literally does, step by step
- `grok-before-commit` — informal; "grok" means to understand something so thoroughly it becomes part of you
- `understood` — minimal; the whole point in one word

*Focused on the AI-to-human handoff*
- `ai-handoff-gate` — AI wrote it, now the developer takes ownership ← **this became the repo name**
- `ai-ownership-check` — the developer is claiming ownership of AI-generated code
- `claim-your-code` — you cannot commit it until you own it

*Focused on the comprehension quiz aspect*
- `commit-quiz` — simple and accurate
- `code-literacy-gate` — the developer proves they can read what the AI wrote
- `comprehension-gate` — neutral, enterprise-friendly

The theme across all of them: this is about **developer understanding**, not code quality. Your CI pipeline already checks quality. This checks ownership.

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
