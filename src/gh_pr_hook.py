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

count          = summary.get("count", 0)
skip_count     = summary.get("skip_count", 0)
override_count = summary.get("override_count", 0)
markdown       = summary.get("markdown", "")
branch         = summary.get("branch", "")

if (count == 0 and skip_count == 0 and override_count == 0) or not markdown:
    sys.exit(0)

parts = []
if count:
    parts.append(f"{count} ai-handoff review{'s' if count != 1 else ''}")
if skip_count:
    parts.append(f"{skip_count} skipped commit{'s' if skip_count != 1 else ''}")
if override_count:
    parts.append(f"{override_count} emergency override{'s' if override_count != 1 else ''}")
summary_line = " and ".join(parts)

out = {
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "additionalContext": (
            f"BRANCH REVIEWS FOUND: Branch '{branch}' has {summary_line} recorded. "
            f"You MUST include the following markdown block verbatim in the PR "
            f"description (the --body argument). "
            f"If the existing body already contains a section starting with "
            f"'## AI Handoff Reviews', replace that section (from the '---' "
            f"separator immediately before the heading through the end of the body) "
            f"with the block below. If no such section exists, append the block. "
            f"Never add a second '## AI Handoff Reviews' section. "
            f"Do not summarise or shorten the block.\n\n"
            f"{markdown}"
        ),
    }
}
print(json.dumps(out))
