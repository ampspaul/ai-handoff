#!/usr/bin/env python3
"""
CI check: fail if a PR touches risky paths but has no AI Handoff Reviews block + fingerprint marker.

Usage:
  python3 .claude/review/ci_check.py \
    --pr-body-file <path> \
    --changed-files-file <path> \
    [--base-ref origin/main]

Both text files: pr_body_file is the PR body, changed_files_file has one path per line.
--base-ref: load risky_patterns from the base branch config (prevents PRs from tampering).

Exit 0 = pass, exit 1 = fail.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

_GATE_DIR = Path(__file__).parent

DEFAULTS_RISKY = [
    "auth", "billing", "payment", "secret", "token", "password",
    "migration", "security", "middleware", "stripe", "jwt", "tenant",
    "rbac", "permission", "oauth", "credential",
    "apikey", "api_key", "api-key", "private_key",
]


def _load_patterns(base_ref: str = "") -> tuple[list[str], list[str]]:
    """Return (risky_patterns, excluded_files). Uses base-branch config when base_ref is set."""
    if base_ref:
        try:
            result = subprocess.run(
                ["git", "show", f"{base_ref}:.claude/review/config.json"],
                capture_output=True, text=True, check=True,
            )
            cfg = json.loads(result.stdout)
            return cfg.get("risky_patterns", DEFAULTS_RISKY), cfg.get("excluded_files", [])
        except (subprocess.CalledProcessError, json.JSONDecodeError, OSError):
            pass
        return DEFAULTS_RISKY, []

    config_path = _GATE_DIR / "config.json"
    if config_path.exists():
        try:
            cfg = json.loads(config_path.read_text())
            return cfg.get("risky_patterns", DEFAULTS_RISKY), cfg.get("excluded_files", [])
        except (json.JSONDecodeError, OSError):
            pass
    return DEFAULTS_RISKY, []


def _risky_files(files: list[str], patterns: list[str]) -> list[str]:
    out = []
    for f in files:
        low = f.lower().replace("author", "")
        if any(p in low for p in patterns):
            out.append(f)
    return out


def _has_review_marker(pr_body: str) -> tuple[bool, list[str]]:
    """Return (has_marker, fingerprints). Marker: <!-- ai-handoff: fingerprints=fp1,fp2 -->"""
    m = re.search(r"<!--\s*ai-handoff:\s*fingerprints=([^\s>]+)\s*-->", pr_body)
    if not m:
        return False, []
    fps = [fp.strip() for fp in m.group(1).split(",") if fp.strip()]
    return True, fps


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr-body-file",       required=True)
    parser.add_argument("--changed-files-file",  required=True)
    parser.add_argument("--base-ref",            default="")
    args = parser.parse_args()

    pr_body = Path(args.pr_body_file).read_text(errors="replace")
    changed = [
        line for line in Path(args.changed_files_file).read_text().splitlines() if line.strip()
    ]

    patterns, _excluded = _load_patterns(args.base_ref)
    risky = _risky_files(changed, patterns)

    if not risky:
        print("ai-handoff: no risky files changed — check skipped.")
        sys.exit(0)

    # Warn if any skip-review bypasses touched risky paths.
    if "[skip-review]" in pr_body:
        print(f"::warning::PR contains [skip-review] bypasses on risky paths: {', '.join(risky)}")

    has_heading = "## AI Handoff Reviews" in pr_body
    has_marker, fps = _has_review_marker(pr_body)

    if has_heading and has_marker:
        print(f"ai-handoff: ✓ AI Handoff Reviews present. Fingerprints: {fps}. Risky files: {risky}")
        sys.exit(0)

    if not has_heading:
        msg = (
            "PR touches risky paths but has no '## AI Handoff Reviews' section "
            "and no fingerprint marker."
        )
    else:
        msg = (
            "PR has the '## AI Handoff Reviews' heading but is missing the "
            "<!-- ai-handoff: fingerprints=... --> marker. "
            "Re-run /ai-handoff (or run an override) and push again."
        )

    print(f"ai-handoff: FAIL — {msg}")
    print(f"  Risky files: {', '.join(risky)}")
    print("  Run /ai-handoff in Claude Code and push again.")
    for f in risky:
        print(
            f"::error file={f}::Risky path changed without an AI Handoff review "
            f"marker in the PR description."
        )
    sys.exit(1)


if __name__ == "__main__":
    main()
