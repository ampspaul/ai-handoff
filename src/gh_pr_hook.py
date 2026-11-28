#!/usr/bin/env python3
"""
PreToolUse hook for Bash — intercepts `gh pr create` and `gh pr edit`,
runs branch-summary, and injects all accumulated reviews into
additionalContext so Claude appends them to the PR description.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

data = json.load(sys.stdin)
cmd  = data.get("tool_input", {}).get("command", "")

if not re.search(r"\bgh\s+pr\s+(create|edit)\b", cmd):
    sys.exit(0)

gate = Path(".claude/review/review_gate.py")
if not gate.exists():
    sys.exit(0)

result = subprocess.run(
    ["python3", str(gate), "branch-summary"],
    capture_output=True,
    text=True,
)
if result.returncode != 0:
    sys.exit(0)

try:
    summary = json.loads(result.stdout)
except json.JSONDecodeError:
    sys.exit(0)

count    = summary.get("count", 0)
markdown = summary.get("markdown", "")
branch   = summary.get("branch", "")

if count == 0 or not markdown:
    sys.exit(0)

out = {
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "additionalContext": (
            f"BRANCH REVIEWS FOUND: Branch '{branch}' has {count} ai-handoff "
            f"review{'s' if count > 1 else ''} recorded across {count} "
            f"commit{'s' if count > 1 else ''}. "
            f"You MUST append the following markdown block verbatim to the PR "
            f"description (the --body argument) before creating or editing the PR. "
            f"Do not summarise or shorten it.\n\n"
            f"{markdown}"
        ),
    }
}
print(json.dumps(out))
