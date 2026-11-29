#!/usr/bin/env python3
"""
PreToolUse hook for Bash — intercepts git commit and runs the review gate.
Outputs blocking JSON if review is required; exits 0 silently otherwise.
"""
import json
import re
import subprocess
import sys

data = json.load(sys.stdin)
cmd = data.get("tool_input", {}).get("command", "")

# Block mark --mode quiz without a session token (prevents Claude self-certifying).
if re.search(r"review_gate\.py\s+mark", cmd) and "--mode quiz" in cmd and "--token" not in cmd:
    out = {
        "continue": False,
        "stopReason": (
            "mark --mode quiz requires --token. "
            "Run `python3 .claude/review/review_gate.py start-quiz` first "
            "and pass its token to mark."
        ),
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "quiz mark requires a session token from start-quiz",
        },
    }
    print(json.dumps(out))
    sys.exit(0)

if not re.search(r"\bgit(?:\s+(?:-[a-zA-Z](?:\s+\S+)?|--[a-z][\w-]*))*\s+commit\b", cmd):
    sys.exit(0)

if "[skip-review]" in cmd:
    sys.exit(0)

result = subprocess.run(
    ["python3", ".claude/review/review_gate.py", "status"],
    capture_output=True,
    text=True,
)
if result.returncode != 0:
    sys.exit(0)

try:
    status = json.loads(result.stdout)
except json.JSONDecodeError:
    sys.exit(0)

if status.get("would_allow_commit"):
    sys.exit(0)

out = {
    "continue": False,
    "stopReason": "Review required before committing. Run /ai-handoff in Claude Code first.",
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": "Review required. Run /ai-handoff first.",
        "additionalContext": (
            "REVIEW GATE BLOCKED: The staged changes require a review before committing. "
            "Please run /ai-handoff to complete the review, then retry the commit."
        ),
    },
}
print(json.dumps(out))
