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
  branch-summary                            Print JSON with all reviews on the current
                                            branch + a formatted markdown block for PR.
  branch-clear                              Remove accumulated reviews for current branch.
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
BRANCHES_DIR = ROOT / "branches"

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


def _branch_name() -> str:
    _, out = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    return out.strip() or "unknown"


def _branch_reviews_file() -> Path:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "-", _branch_name())
    d = BRANCHES_DIR / safe
    d.mkdir(parents=True, exist_ok=True)
    return d / "reviews.json"


def _load_branch_reviews() -> list[dict]:
    f = _branch_reviews_file()
    if f.exists():
        with f.open() as fh:
            return json.load(fh)
    return []


def _save_branch_reviews(reviews: list[dict]) -> None:
    f = _branch_reviews_file()
    with f.open("w") as fh:
        json.dump(reviews, fh, indent=2)
        fh.write("\n")


def _format_branch_markdown(reviews: list[dict]) -> str:
    n = len(reviews)
    if n == 0:
        return ""

    lines: list[str] = [
        "---",
        "",
        "## AI Handoff Reviews",
        "",
        f"*{n} commit review{'s' if n > 1 else ''} recorded on this branch before merging*",
        "",
    ]

    for i, r in enumerate(reviews, 1):
        summary = r.get("summary") or "no summary"
        date = (r.get("timestamp") or "")[:10]
        lines += [f"### Commit {i} — {summary}", ""]

        explanation = r.get("explanation", "")
        if explanation:
            # Try to split on the four labels if present
            for part in re.split(r"\.\s+(?=(?:Files|Impact|Why|What changed):)", explanation):
                lines.append(part.strip())
            lines.append("")

        qa_str = r.get("qa", "")
        if qa_str:
            lines.append("**Q&A**")
            lines.append("")
            for j, pair in enumerate(qa_str.split(" || "), 1):
                if " | A: " in pair:
                    q_text = pair.split(" | A: ", 1)[0].replace("Q: ", "").strip()
                    a_text = pair.split(" | A: ", 1)[1].strip()
                    lines += [f"**Q{j}:** {q_text}", f"> {a_text} ✓", ""]

        score = r.get("score", "")
        if score or date:
            lines.append(f"**Score:** {score} first-try correct · Reviewed {date}")
            lines.append("")

    return "\n".join(lines)


# ── commands ──────────────────────────────────────────────────────────────────

def cmd_status() -> None:
    cfg = _load_config()
    files, lines, fp = _staged_info()

    base = {
        "files":       files,
        "lines":       lines,
        "fingerprint": fp,
        "build_cmd":   cfg["build_cmd"],
        "test_cmd":    cfg["test_cmd"],
        "scan_cmd":    cfg["scan_cmd"],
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
    ts = datetime.now(timezone.utc).isoformat()

    entry: dict = {
        "timestamp":   ts,
        "fingerprint": fp,
        "files":       files,
        "lines":       lines,
        "mode":        args.mode,
        "branch":      _branch_name(),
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
            "timestamp":    ts,
            "mode":         "quiz",
            "score":        args.score,
            "summary":      args.summary,
            "explanation":  args.explanation,
            "qa":           args.qa,
        }
        # Accumulate into branch review log
        reviews = _load_branch_reviews()
        # Avoid duplicating if same non-empty fingerprint already recorded
        if not (fp and any(r.get("fingerprint") == fp for r in reviews)):
            reviews.append({
                "timestamp":   ts,
                "fingerprint": fp,
                "files":       files,
                "lines":       lines,
                "score":       args.score,
                "summary":     args.summary,
                "explanation": args.explanation,
                "qa":          args.qa,
            })
            _save_branch_reviews(reviews)

    elif args.mode == "override":
        if not args.reason:
            print(json.dumps({"ok": False, "error": "--reason required for override mode"}))
            sys.exit(1)
        entry["reason"] = args.reason
        marker = {
            "fingerprint": fp,
            "timestamp":   ts,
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


def cmd_branch_summary() -> None:
    reviews = _load_branch_reviews()
    markdown = _format_branch_markdown(reviews)
    print(json.dumps({
        "branch":    _branch_name(),
        "count":     len(reviews),
        "reviews":   reviews,
        "markdown":  markdown,
    }))


def cmd_branch_clear() -> None:
    f = _branch_reviews_file()
    if f.exists():
        f.unlink()
    print(json.dumps({"ok": True, "branch": _branch_name()}))


# ── entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status")
    sub.add_parser("branch-summary")
    sub.add_parser("branch-clear")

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
    elif args.command == "branch-summary":
        cmd_branch_summary()
    elif args.command == "branch-clear":
        cmd_branch_clear()
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
