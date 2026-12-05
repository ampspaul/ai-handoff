#!/usr/bin/env python3
"""
Review-Before-Commit gate script.

Commands
--------
  status                                    Print JSON describing staged changes and
                                            whether a commit is currently allowed.
  start-quiz                                Generate a single-use session token that
                                            mark --mode quiz requires. Run at the start
                                            of the /ai-handoff quiz flow.
  mark --mode quiz --token T --score N/T   Record a completed quiz review (token required).
           --summary "one line"
           --explanation "collapsed summary"
           --qa "Q: ... | A: ... || Q: ... | A: ..."
  mark --mode override --reason "text"     Record an emergency override.
  log-skip --message "MSG"                  Log a [skip-review] bypass to log.jsonl and
                                            the branch review file.
  branch-summary                            Print JSON with all reviews on the current
                                            branch + a formatted markdown block for PR.
  branch-clear                              Remove accumulated reviews for current branch.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).parent
CONFIG_FILE = ROOT / "config.json"
LOG_FILE = ROOT / "log.jsonl"
LAST_REVIEW_FILE = ROOT / ".last_review.json"
QUIZ_SESSION_FILE = ROOT / ".quiz_session.json"
BRANCHES_DIR = ROOT / "branches"

DEFAULTS = {
    "small_change_lines": 20,
    "build_cmd": "",
    "test_cmd": "",
    "scan_cmd": "",
    "risky_patterns": [
        "auth", "billing", "payment", "secret", "token", "password",
        "migration", "security", "middleware", "stripe", "jwt", "tenant",
        "rbac", "permission", "oauth", "credential",
        "apikey", "api_key", "api-key", "private_key",
    ],
    "excluded_files": [
        "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
        "Pipfile.lock", "Cargo.lock", "go.sum",
        "*.min.js", "*.min.css", "*.snap",
        "dist/*", "build/*", "__generated__/*", "*.generated.*",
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


def _is_excluded(path: str, patterns: list[str]) -> bool:
    name = Path(path).name
    for pat in patterns:
        if fnmatch(name, pat) or fnmatch(path, pat):
            return True
    return False


def _staged_info() -> tuple[list[str], int, str]:
    """Return (all_staged_files, countable_lines, fingerprint_of_all_staged_files).

    Excluded files (lockfiles, generated assets) are removed from the line count so
    trivial changes don't trigger mandatory reviews. The fingerprint always covers the
    full staged diff — including excluded files — so any post-quiz content change
    invalidates the session token, even for files excluded from the line count.
    """
    _, out = _run(["git", "diff", "--cached", "--name-only"])
    files = [f for f in out.splitlines() if f]

    if not files:
        return [], 0, ""

    cfg = _load_config()
    excluded = cfg.get("excluded_files", DEFAULTS["excluded_files"])
    countable = [f for f in files if not _is_excluded(f, excluded)]

    if countable:
        _, stat = _run(["git", "diff", "--cached", "--shortstat", "--"] + countable)
        insertions = int(m.group(1)) if (m := re.search(r"(\d+) insertion", stat)) else 0
        deletions  = int(m.group(1)) if (m := re.search(r"(\d+) deletion",  stat)) else 0
        lines = insertions + deletions
    else:
        lines = 0

    # Fingerprint by hashing staged blob IDs (git ls-files --cached --stage).
    # Each line is "mode blob-sha stage filename". Because blob SHAs are content-
    # addressed, any change to any staged file — text or binary — produces a
    # different fingerprint. This avoids the gap where git diff --cached omits
    # binary content by default, leaving binary changes invisible to the hash.
    _, blob_ids = _run(["git", "ls-files", "--cached", "--stage"])
    fingerprint = hashlib.sha256(blob_ids.encode()).hexdigest()[:16]

    return files, lines, fingerprint


def _risky(files: list[str], patterns: list[str]) -> list[str]:
    out = []
    for f in files:
        low = f.lower()
        # Strip "author" substring so author.py / author_service.py don't trigger the "auth" pattern.
        low = low.replace("author", "")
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
    if not reviews:
        return ""

    quiz_reviews = [r for r in reviews if r.get("mode", "quiz") not in ("skip", "override")]
    skips        = [r for r in reviews if r.get("mode") == "skip"]
    overrides    = [r for r in reviews if r.get("mode") == "override"]

    n = len(quiz_reviews)
    s = len(skips)
    o = len(overrides)

    header_detail = f"*{n} commit review{'s' if n != 1 else ''}"
    if s:
        header_detail += f", {s} commit{'s' if s != 1 else ''} skipped with [skip-review]"
    if o:
        header_detail += f", {o} emergency override{'s' if o != 1 else ''}"
    header_detail += " recorded on this branch before merging*"

    lines: list[str] = [
        "---",
        "",
        "## AI Handoff Reviews",
        "",
        header_detail,
        "",
    ]

    for i, r in enumerate(quiz_reviews, 1):
        summary = r.get("summary") or "no summary"
        date = (r.get("timestamp") or "")[:10]
        lines += [f"### Commit {i} — {summary}", ""]

        explanation = r.get("explanation", "")
        if explanation:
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

    # List individual skip entries so reviewers can see exactly which commits bypassed review.
    if skips:
        lines += ["### Skipped Commits", ""]
        for r in skips:
            msg    = r.get("message") or "no message"
            date   = (r.get("timestamp") or "")[:10]
            n_files = len(r.get("files") or [])
            lines.append(f"- **{msg}** · {n_files} file{'s' if n_files != 1 else ''} · {date} · `[skip-review]`")
        lines.append("")

    if overrides:
        lines += ["### Emergency Overrides", ""]
        for r in overrides:
            reason  = r.get("reason") or "no reason given"
            date    = (r.get("timestamp") or "")[:10]
            n_files = len(r.get("files") or [])
            lines.append(f"- **{reason}** · {n_files} file{'s' if n_files != 1 else ''} · {date} · `override`")
        lines.append("")

    # Machine-readable marker for CI: list fingerprints from quiz reviews and overrides.
    # Overrides are intentional bypasses with a recorded reason — they satisfy CI just
    # as a quiz review does. Skips are intentionally excluded so reviewers can see them.
    reviewed_fps = [
        r.get("fingerprint", "")
        for r in quiz_reviews + overrides
        if r.get("fingerprint")
    ]
    if reviewed_fps:
        lines.append(f"<!-- ai-handoff: fingerprints={','.join(reviewed_fps)} -->")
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


def cmd_start_quiz() -> None:
    """Generate a single-use session token for mark --mode quiz."""
    files, lines, fp = _staged_info()

    # Reject if there are no countable staged changes — an empty fingerprint would let
    # a token issued now authorize a completely different diff staged later.
    if not fp:
        print(json.dumps({"ok": False,
                           "error": "no staged changes to review; stage your files first"}))
        sys.exit(1)

    token = secrets.token_hex(16)
    expires_at = datetime.now(timezone.utc).timestamp() + 600  # 10-minute TTL

    session = {
        "token":       token,
        "fingerprint": fp,
        "created_at":  datetime.now(timezone.utc).isoformat(),
        "expires_at":  expires_at,
    }
    QUIZ_SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    with QUIZ_SESSION_FILE.open("w") as f:
        json.dump(session, f)

    print(json.dumps({"token": token, "expires_in_seconds": 600}))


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
        # Validate session token
        if not args.token:
            print(json.dumps({"ok": False,
                               "error": "--token is required for quiz mode; run `review_gate.py start-quiz` first"}))
            sys.exit(1)

        if not QUIZ_SESSION_FILE.exists():
            print(json.dumps({"ok": False,
                               "error": "no active quiz session; run `review_gate.py start-quiz` first"}))
            sys.exit(1)

        with QUIZ_SESSION_FILE.open() as f:
            session = json.load(f)

        if session.get("token") != args.token:
            print(json.dumps({"ok": False, "error": "invalid quiz token"}))
            sys.exit(1)

        if datetime.now(timezone.utc).timestamp() > session.get("expires_at", 0):
            QUIZ_SESSION_FILE.unlink(missing_ok=True)
            print(json.dumps({"ok": False,
                               "error": "quiz session expired; run `review_gate.py start-quiz` again"}))
            sys.exit(1)

        # Verify the staged diff hasn't changed since start-quiz.
        session_fp = session.get("fingerprint", "")
        if session_fp != fp:
            # Do NOT consume the token so the developer can fix staging and retry mark.
            print(json.dumps({"ok": False,
                               "error": "staged changes changed since start-quiz; "
                                        "re-run the review and start-quiz again"}))
            sys.exit(1)

        QUIZ_SESSION_FILE.unlink(missing_ok=True)  # single-use: consume the token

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
        reviews = _load_branch_reviews()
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
        override_reviews = _load_branch_reviews()
        override_reviews.append({
            "timestamp":   ts,
            "mode":        "override",
            "reason":      args.reason,
            "files":       files,
            "lines":       lines,
            "fingerprint": fp,
        })
        _save_branch_reviews(override_reviews)

    else:
        print(json.dumps({"ok": False, "error": f"unknown mode: {args.mode}"}))
        sys.exit(1)

    LAST_REVIEW_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LAST_REVIEW_FILE.open("w") as f:
        json.dump(marker, f)

    with LOG_FILE.open("a") as f:
        f.write(json.dumps(entry) + "\n")

    print(json.dumps({"ok": True, "fingerprint": fp, "mode": args.mode}))


def cmd_log_skip(args: argparse.Namespace) -> None:
    """Log a [skip-review] bypass; visible in branch summary and PR block."""
    files, lines, fp = _staged_info()
    ts = datetime.now(timezone.utc).isoformat()
    branch = _branch_name()

    entry = {
        "timestamp": ts,
        "mode":      "skip",
        "message":   args.message,
        "branch":    branch,
        "files":     files,
        "lines":     lines,
        "fingerprint": fp,
    }

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a") as f:
        f.write(json.dumps(entry) + "\n")

    reviews = _load_branch_reviews()
    reviews.append({
        "timestamp": ts,
        "mode":      "skip",
        "message":   args.message,
        "files":     files,
        "lines":     lines,
    })
    _save_branch_reviews(reviews)

    print(json.dumps({"ok": True, "mode": "skip"}))


def cmd_branch_summary() -> None:
    reviews = _load_branch_reviews()
    markdown = _format_branch_markdown(reviews)
    quiz_count     = sum(1 for r in reviews if r.get("mode", "quiz") not in ("skip", "override"))
    skip_count     = sum(1 for r in reviews if r.get("mode") == "skip")
    override_count = sum(1 for r in reviews if r.get("mode") == "override")
    print(json.dumps({
        "branch":         _branch_name(),
        "count":          quiz_count,
        "skip_count":     skip_count,
        "override_count": override_count,
        "reviews":        reviews,
        "markdown":       markdown,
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
    sub.add_parser("start-quiz")
    sub.add_parser("branch-summary")
    sub.add_parser("branch-clear")

    mark_p = sub.add_parser("mark")
    mark_p.add_argument("--mode",        required=True, choices=["quiz", "override"])
    mark_p.add_argument("--token",       default="")
    mark_p.add_argument("--score",       default="")
    mark_p.add_argument("--summary",     default="")
    mark_p.add_argument("--reason",      default="")
    mark_p.add_argument("--explanation", default="")
    mark_p.add_argument("--qa",          default="")

    skip_p = sub.add_parser("log-skip")
    skip_p.add_argument("--message", default="")

    args = parser.parse_args()

    if args.command == "status":
        cmd_status()
    elif args.command == "start-quiz":
        cmd_start_quiz()
    elif args.command == "mark":
        cmd_mark(args)
    elif args.command == "log-skip":
        cmd_log_skip(args)
    elif args.command == "branch-summary":
        cmd_branch_summary()
    elif args.command == "branch-clear":
        cmd_branch_clear()
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
