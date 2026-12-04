#!/usr/bin/env python3
"""
PreToolUse hook for Bash — intercepts git commit and runs the review gate.
Outputs a blocking JSON dict if review is required; exits 0 silently otherwise.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys

_GIT_COMMIT_RE = re.compile(
    r"\bgit(?:\s+(?:-[a-zA-Z](?:\s+\S+)?|--[a-z][\w-]*))*\s+commit\b"
)

# Best-effort: a determined user can bypass these checks directly.
_PROTECTED_REVIEW_FILES = [
    ".claude/review/.last_review.json",
    ".claude/review/.quiz_session.json",
    ".claude/review/config.json",
]
_DANGEROUS_OP_RE = re.compile(r"\b(?:rm|mv|cp|tee|sed)\b|>>?")


def _has_nonempty_reason(cmd: str) -> bool:
    """Return True if --reason is present with a non-empty value."""
    # --reason "some text" or --reason 'some text'
    if re.search(r"""--reason\s+(["\'])([^"']+)\1""", cmd):
        return True
    # --reason bareword (no surrounding quotes)
    if re.search(r"--reason\s+(?!['\"])\S+", cmd):
        return True
    return False


def _is_gate_tamper(cmd: str) -> bool:
    """Return True if the command appears to tamper with ai-handoff gate files."""
    for path in _PROTECTED_REVIEW_FILES:
        if path in cmd and _DANGEROUS_OP_RE.search(cmd):
            return True
    if ".claude/settings.json" in cmd and _DANGEROUS_OP_RE.search(cmd) and \
       re.search(r"hooks|PreToolUse", cmd):
        return True
    return False


def _deny(reason: str, detail: str, context: str = "") -> dict:
    out: dict = {
        "continue": False,
        "stopReason": reason,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": detail,
        },
    }
    if context:
        out["hookSpecificOutput"]["additionalContext"] = context
    return out


def check_command(cmd: str, gate_status_fn=None) -> dict | None:
    """
    Analyze cmd and return a denial dict if the command should be blocked, or None to allow.
    gate_status_fn: optional callable returning a parsed review_gate status dict (for testing).
    """
    # Block tampering with gate files.
    if _is_gate_tamper(cmd):
        return _deny(
            "Direct modification of ai-handoff gate files is not allowed.",
            "Gate file tamper attempt blocked.",
        )

    if re.search(r"review_gate\.py\s+mark", cmd):
        # Block mark --mode quiz without a session token (prevents Claude self-certifying).
        if re.search(r"--mode[=\s]+['\"]?quiz['\"]?", cmd) and "--token" not in cmd:
            return _deny(
                "mark --mode quiz requires --token. "
                "Run `python3 .claude/review/review_gate.py start-quiz` first "
                "and pass its token to mark.",
                "quiz mark requires a session token from start-quiz",
            )
        # Block mark --mode override without a non-empty --reason.
        if re.search(r"--mode[=\s]+['\"]?override['\"]?", cmd) and \
           not _has_nonempty_reason(cmd):
            return _deny(
                'mark --mode override requires --reason "<your reason>".',
                "override mark requires a non-empty --reason",
            )

    # Only intercept git commit commands.
    if not _GIT_COMMIT_RE.search(cmd):
        return None

    if "[skip-review]" in cmd:
        # Extract commit message for audit trail — try -m "..." then -m '...'
        m = re.search(r'-m\s+"([^"]*)"', cmd) or re.search(r"-m\s+'([^']*)'", cmd)
        msg = m.group(1) if m else cmd[:120]
        subprocess.run(
            ["python3", ".claude/review/review_gate.py", "log-skip", "--message", msg],
            capture_output=True,
        )
        return None

    if gate_status_fn is not None:
        status = gate_status_fn()
    else:
        result = subprocess.run(
            ["python3", ".claude/review/review_gate.py", "status"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            return None
        try:
            status = json.loads(result.stdout)
        except json.JSONDecodeError:
            return None

    if status.get("would_allow_commit"):
        return None

    return _deny(
        "Review required before committing. Run /ai-handoff in Claude Code first.",
        "Review required. Run /ai-handoff first.",
        "REVIEW GATE BLOCKED: The staged changes require a review before committing. "
        "Please run /ai-handoff to complete the review, then retry the commit.",
    )


def main() -> None:
    data = json.load(sys.stdin)
    cmd = data.get("tool_input", {}).get("command", "")
    result = check_command(cmd)
    if result is not None:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
