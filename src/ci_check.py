#!/usr/bin/env python3
"""
CI check: fail if a PR touches risky paths but has no "## AI Handoff Reviews" section.
Called by .github/workflows/ai-handoff-check.yml.

Usage:
  python3 .claude/review/ci_check.py --pr-body-file <path> --changed-files-file <path>

Both files are plain text: pr_body_file contains the PR body, changed_files_file has
one file path per line (from git diff --name-only).

Exit 0 = pass, exit 1 = fail (risky files found, no review section).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_GATE_DIR = Path(__file__).parent

DEFAULTS_RISKY = [
    "auth", "billing", "payment", "secret", "token", "password",
    "migration", "security", "middleware", "stripe", "jwt", "tenant",
    "rbac", "permission", "oauth", "credential",
    "apikey", "api_key", "api-key", "private_key",
]


def _load_patterns() -> list[str]:
    config_path = _GATE_DIR / "config.json"
    if config_path.exists():
        try:
            cfg = json.loads(config_path.read_text())
            return cfg.get("risky_patterns", DEFAULTS_RISKY)
        except (json.JSONDecodeError, OSError):
            pass
    return DEFAULTS_RISKY


def _risky_files(files: list[str], patterns: list[str]) -> list[str]:
    out = []
    for f in files:
        low = f.lower().replace("author", "")
        if any(p in low for p in patterns):
            out.append(f)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr-body-file",      required=True)
    parser.add_argument("--changed-files-file", required=True)
    args = parser.parse_args()

    pr_body = Path(args.pr_body_file).read_text(errors="replace")
    changed = [
        line for line in Path(args.changed_files_file).read_text().splitlines() if line.strip()
    ]

    patterns = _load_patterns()
    risky = _risky_files(changed, patterns)

    if not risky:
        print("ai-handoff: no risky files changed — check skipped.")
        sys.exit(0)

    if "## AI Handoff Reviews" in pr_body:
        print(f"ai-handoff: ✓ AI Handoff Reviews section present. Risky files: {risky}")
        sys.exit(0)

    print("ai-handoff: FAIL — PR touches risky paths but has no '## AI Handoff Reviews' section.")
    print(f"  Risky files: {', '.join(risky)}")
    print("  Run /ai-handoff in Claude Code and push again.")
    # Emit GitHub Actions annotations
    for f in risky:
        print(f"::error file={f}::Risky path changed without an AI Handoff review in the PR description.")
    sys.exit(1)


if __name__ == "__main__":
    main()
