---
name: ai-handoff
description: Use before committing code that Claude wrote or changed, when the developer asks to commit, ship or finish a change, or when the commit hook says "REVIEW REQUIRED". Runs tests and scan, explains the change, asks the developer a few short questions, then records the review so the commit is allowed.
---

# Review Before Commit

Goal: the developer understands every AI-written change before it enters the repository. Be a calm senior colleague, not an examiner. Keep every message short.

The gate script lives at `.claude/review/review_gate.py` in the project. If it is missing, tell the developer the review kit is not installed in this repo and stop. Do not write a marker file by hand.

## 0. Check what needs review

Run `python3 .claude/review/review_gate.py status`.

- `would_allow_commit: true` with reason "small change" or "no changes": say so in one line and let the commit go ahead. No quiz.
- `would_allow_commit: true` with reason "reviewed": already done. Go ahead.
- Otherwise continue. Note `files`, `lines`, `risky_files` and `max_questions`.

## 1. Run, test, scan

Use `build_cmd`, `test_cmd` and `scan_cmd` from the status output. If one is empty, find the project's own command (package.json scripts, Makefile, pyproject, CLAUDE.md). Ask the developer once if it is unclear, and suggest saving it in `.claude/review/config.json`.

- Run the build and tests. If new logic has no test, write one and run it.
- Run the scan (linter, type check, security scan).
- If anything fails, fix it first or tell the developer plainly what is failing. Do not start the questions until tests pass and no high-severity scan finding is open.

## 2. Read the diff and explain the change

**Before writing the explanation**, run `git diff --cached` and read the full output. Every question you ask and every answer you grade must be anchored to this diff — not to your memory of what you wrote. If the diff is large, read the changed files at the relevant lines too.

Write 300–500 words, in plain words, under four labels:

- **What changed:** one or two sentences.
- **Files:** the files that changed, one short phrase each.
- **Impact:** what behaves differently, and what else could be affected.
- **Why:** the reason for this approach, and one alternative you did not choose.

Mention test and scan results in one line.

## 3. Ask the questions

**Before asking the first question**, run:

```
python3 .claude/review/review_gate.py start-quiz
```

Parse the JSON output and store the `token` value. You will pass it to `mark` in step 4. The token expires in 10 minutes; if the review runs long, re-run `start-quiz` and use the new token.

Number of questions: 3 for under 100 changed lines, 4 for 100 to 300, 5 above that. Never more than `max_questions`. If `risky_files` is not empty, make at least one question about that risk.

Ask **one question at a time** and wait for the answer.

Good questions make the developer reason about the code:
- What happens if this input is empty or null?
- Which test would fail if we removed this line?
- Why does this run before that, and what breaks if the order changes?
- What could go wrong in production with this change?
- Why this approach and not the alternative?

Avoid questions about syntax or trivia, yes/no questions, and anything the explanation you just wrote already answers word for word. Point to a specific file and line so the question is concrete.

**Grading:** the goal is not to match a specific expected answer. The goal is to verify that the developer's mental model is consistent with what the diff actually does. Ask yourself: could someone who read and understood this diff have given this answer?

- An answer that correctly describes intent, behavior, or consequence is correct — even if it uses different words or a different level of abstraction than the code.
- An answer is wrong only if it contradicts what the code actually does.
- A partly right answer gets credit for the part that is consistent with the diff.

Then:

- **Correct:** one short confirmation, next question.
- **Wrong or unsure:** do not just give the answer. Give one hint and let them try again. If they are still stuck or say "just tell me", explain it clearly and then ask a simpler follow-up on the same point to check it landed.

Never shame a wrong answer. Never reveal the answer before they try, unless they ask.

## 4. Record the review

The review passes when every question has been answered correctly, with help if needed. A low first-try score does not block the commit. The point is that the developer understood.

Build the `--qa` string: one line per exchange, format `Q: <question> | A: <developer's answer>`, joined with ` || `. Example:
`Q: What breaks if this returns null? | A: The map call throws || Q: Why debounce here? | A: Prevents duplicate API calls on rapid input`

Build the `--explanation` string: the four-label summary from step 2 collapsed to one line, e.g.:
`What changed: added debounce to search input. Files: SearchBar.tsx. Impact: fewer API calls. Why: user kept triggering on every keystroke; alternative was throttle but debounce fits better here.`

Run (use the token you saved from `start-quiz` in step 3):

```
python3 .claude/review/review_gate.py mark \
  --mode quiz \
  --token <token from start-quiz> \
  --score <first-try correct>/<total> \
  --summary "<one line about the change>" \
  --explanation "<collapsed explanation>" \
  --qa "<Q: ... | A: ... || Q: ... | A: ...>"
```

**Then update the PR description** (if the branch has an open PR):

1. Run `gh pr view --json number,body 2>/dev/null` — if it returns a PR, proceed.
2. Build the block below. Then look at the existing body:
   - If it already contains `## AI Handoff Reviews` (or `## AI Code Review`): locate the `---` separator immediately before that heading and truncate the body there, then append the block.
   - If neither section exists: append the block to the existing body.
   Never add a second `## AI Handoff Reviews` section.

```
---

## AI Handoff Reviews

**What changed:** <what changed line>
**Files:** <files line>
**Impact:** <impact line>
**Why:** <why line>

**Tests/Scan:** <one-line result from step 1>

### Q&A

**Q1:** <question text>
> <developer's answer> ✓

**Q2:** <question text>
> <developer's answer> ✓

**Score:** <N>/<total> first-try correct · Reviewed <timestamp>
```

3. Run `gh pr edit <number> --body "<updated body>"` to write it back.

If there is no open PR yet, skip the PR update — the review is still recorded in `.claude/review/log.jsonl`.

Then tell the developer the commit is allowed and run it if they asked you to. Only record a pass after the developer has actually answered. Never record one on your own.

## Skipping

**Quick commits** — if the developer adds `[skip-review]` to their commit message, the hook bypasses the gate entirely. No quiz, no override needed. The tag is visible in git history. Use this for typo fixes, formatting, quick check-ins.

Example: `git commit -m "[skip-review] fix button label typo"`

**Emergency override** — if the developer says they want to skip without changing the commit message, ask for a one-line reason, then run:

`python3 .claude/review/review_gate.py mark --mode override --reason "<their reason>"`

Do not suggest skipping yourself, and do not argue. Overrides are logged in `.claude/review/log.jsonl`.

## If the code changes during review

If you edit code after the explanation, the fingerprint changes and the old review no longer counts. Run `start-quiz` again to get a new token bound to the updated diff, re-run steps 1 and 2, ask a question about the new part, then record the review again. Calling `mark` with the old token will be rejected with a "staged changes changed" error.

## Style

- Plain, simple English. No lectures.
- Short messages. One idea each.
- Be encouraging when the answer is right. Be patient when it is not.
