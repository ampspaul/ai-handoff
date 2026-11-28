#!/usr/bin/env python3
"""
PreToolUse hook for Bash — intercepts git commit and runs the review gate.
Outputs blocking JSON if review is required; exits 0 silently otherwise.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

data = json.load(sys.stdin)
cmd  = data.get("tool_input", {}).get("command", "")

if not re.search(r"\bgit\s+commit\b", cmd):
    sys.exit(0)

if "[skip-review]" in cmd:
    sys.exit(0)

gate = Path(".claude/review/review_gate.py")
if not gate.exists():
    sys.exit(0)

result = subprocess.run(
    ["python3", str(gate), "status"],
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
    "stopReason": "Review required before committing. Run /review-before-commit in Claude Code first.",
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": "Review required. Run /review-before-commit first.",
        "additionalContext": (
            "REVIEW GATE BLOCKED: The staged changes require a review before committing. "
            "Please run /review-before-commit to complete the review, then retry the commit."
        ),
    },
}
print(json.dumps(out))
