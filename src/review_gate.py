#!/usr/bin/env python3
"""
Review-Before-Commit gate script.

Commands
--------
  status                                    Print JSON describing staged changes and
                                            whether a commit is currently allowed.
  mark --mode quiz --score N/T             Record a completed quiz review.
           --summary "one line"
           --explanation "collapsed summary"
           --qa "Q: ... | A: ... || Q: ... | A: ..."
  mark --mode override --reason "text"     Record an emergency override.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
CONFIG_FILE = ROOT / "config.json"
LOG_FILE = ROOT / "log.jsonl"
LAST_REVIEW_FILE = ROOT / ".last_review.json"

DEFAULTS = {
    "small_change_lines": 20,
    "build_cmd": "",
    "test_cmd": "",
    "scan_cmd": "",
    "risky_patterns": [
        "auth", "billing", "payment", "secret", "token", "password",
        "migration", "security", "middleware", "stripe", "jwt", "tenant",
        "rbac", "permission", "oauth", "credential", "key",
    ],
}

# ── helpers ───────────────────────────────────────────────────────────────────

def _run(cmd: list[str]) -> tuple[int, str]:
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def _load_config() -> dict:
    if CONFIG_FILE.exists():
        with CONFIG_FILE.open() as f:
            return {**DEFAULTS, **json.load(f)}
    return dict(DEFAULTS)


def _staged_info() -> tuple[list[str], int, str]:
    """Return (files, total_lines_changed, sha256_fingerprint)."""
    _, out = _run(["git", "diff", "--cached", "--name-only"])
    files = [f for f in out.splitlines() if f]

    if not files:
        return [], 0, ""

    _, stat = _run(["git", "diff", "--cached", "--shortstat"])
    insertions = int(m.group(1)) if (m := re.search(r"(\d+) insertion", stat)) else 0
    deletions  = int(m.group(1)) if (m := re.search(r"(\d+) deletion",  stat)) else 0

    _, diff = _run(["git", "diff", "--cached"])
    fingerprint = hashlib.sha256(diff.encode()).hexdigest()[:16]

    return files, insertions + deletions, fingerprint


def _risky(files: list[str], patterns: list[str]) -> list[str]:
    out = []
    for f in files:
        low = f.lower()
        if any(p in low for p in patterns):
            out.append(f)
    return out


def _last_review(fingerprint: str) -> dict | None:
    if LAST_REVIEW_FILE.exists():
        with LAST_REVIEW_FILE.open() as f:
            data = json.load(f)
        if data.get("fingerprint") == fingerprint:
            return data
    return None


def _max_questions(lines: int) -> int:
    if lines < 100:
        return 3
    if lines < 300:
        return 4
    return 5


# ── commands ──────────────────────────────────────────────────────────────────

def cmd_status() -> None:
    cfg = _load_config()
    files, lines, fp = _staged_info()

    base = {
        "files":     files,
        "lines":     lines,
        "fingerprint": fp,
        "build_cmd": cfg["build_cmd"],
        "test_cmd":  cfg["test_cmd"],
        "scan_cmd":  cfg["scan_cmd"],
    }

    if not files:
        print(json.dumps({**base, "would_allow_commit": True, "reason": "no changes",
                          "risky_files": [], "max_questions": 0}))
        return

    risky = _risky(files, cfg["risky_patterns"])
    mq    = _max_questions(lines)

    if lines <= cfg["small_change_lines"] and not risky:
        print(json.dumps({**base, "would_allow_commit": True, "reason": "small change",
                          "risky_files": risky, "max_questions": mq}))
        return

    review = _last_review(fp)
    if review:
        print(json.dumps({**base, "would_allow_commit": True, "reason": "reviewed",
                          "risky_files": risky, "max_questions": mq,
                          "last_review": review}))
        return

    print(json.dumps({**base, "would_allow_commit": False, "reason": "needs_review",
                      "risky_files": risky, "max_questions": mq}))


def cmd_mark(args: argparse.Namespace) -> None:
    files, lines, fp = _staged_info()

    entry: dict = {
        "timestamp":   datetime.now(timezone.utc).isoformat(),
        "fingerprint": fp,
        "files":       files,
        "lines":       lines,
        "mode":        args.mode,
    }

    if args.mode == "quiz":
        if not args.score or not args.summary:
            print(json.dumps({"ok": False, "error": "--score and --summary required for quiz mode"}))
            sys.exit(1)
        entry["score"]       = args.score
        entry["summary"]     = args.summary
        entry["explanation"] = args.explanation
        entry["qa"]          = args.qa
        marker = {
            "fingerprint":  fp,
            "timestamp":    entry["timestamp"],
            "mode":         "quiz",
            "score":        args.score,
            "summary":      args.summary,
            "explanation":  args.explanation,
            "qa":           args.qa,
        }

    elif args.mode == "override":
        if not args.reason:
            print(json.dumps({"ok": False, "error": "--reason required for override mode"}))
            sys.exit(1)
        entry["reason"] = args.reason
        marker = {
            "fingerprint": fp,
            "timestamp":   entry["timestamp"],
            "mode":        "override",
            "reason":      args.reason,
        }

    else:
        print(json.dumps({"ok": False, "error": f"unknown mode: {args.mode}"}))
        sys.exit(1)

    LAST_REVIEW_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LAST_REVIEW_FILE.open("w") as f:
        json.dump(marker, f)

    with LOG_FILE.open("a") as f:
        f.write(json.dumps(entry) + "\n")

    print(json.dumps({"ok": True, "fingerprint": fp, "mode": args.mode}))


# ── entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status")

    mark_p = sub.add_parser("mark")
    mark_p.add_argument("--mode",        required=True, choices=["quiz", "override"])
    mark_p.add_argument("--score",       default="")
    mark_p.add_argument("--summary",     default="")
    mark_p.add_argument("--reason",      default="")
    mark_p.add_argument("--explanation", default="")
    mark_p.add_argument("--qa",          default="")

    args = parser.parse_args()

    if args.command == "status":
        cmd_status()
    elif args.command == "mark":
        cmd_mark(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
