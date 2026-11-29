"""
Unit tests for src/ci_check.py.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_CI_PATH = Path(__file__).parent.parent / "src" / "ci_check.py"


def _load_ci():
    spec = importlib.util.spec_from_file_location("ci_check", _CI_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cc = _load_ci()

VALID_MARKER = "<!-- ai-handoff: fingerprints=abc123 -->"
REVIEW_HEADING = "## AI Handoff Reviews"


class TestRiskyFiles:
    PATTERNS = cc.DEFAULTS_RISKY

    def test_no_risky_files(self):
        assert cc._risky_files(["src/util.py", "README.md"], self.PATTERNS) == []

    def test_auth_flagged(self):
        assert "src/auth/login.py" in cc._risky_files(["src/auth/login.py"], self.PATTERNS)

    def test_author_not_flagged(self):
        assert cc._risky_files(["src/author.py"], self.PATTERNS) == []


class TestReviewMarker:
    def test_valid_marker_parsed(self):
        has, fps = cc._has_review_marker(f"body\n{VALID_MARKER}\nmore")
        assert has is True
        assert fps == ["abc123"]

    def test_multiple_fingerprints(self):
        _, fps = cc._has_review_marker("<!-- ai-handoff: fingerprints=aaa,bbb,ccc -->")
        assert fps == ["aaa", "bbb", "ccc"]

    def test_no_marker(self):
        has, fps = cc._has_review_marker("## AI Handoff Reviews\nsome text")
        assert has is False
        assert fps == []

    def test_marker_with_extra_spaces(self):
        has, fps = cc._has_review_marker("<!--  ai-handoff:  fingerprints=xyz  -->")
        assert has is True
        assert fps == ["xyz"]


class TestMainBehavior:
    def _run_main(self, monkeypatch, tmp_path, pr_body: str, changed_files: list[str],
                  base_ref: str = "") -> tuple[int, str]:
        """Run ci_check main() with given inputs; return (exit_code, stdout)."""
        import io, sys as _sys

        body_file = tmp_path / "pr_body.txt"
        files_file = tmp_path / "changed.txt"
        body_file.write_text(pr_body)
        files_file.write_text("\n".join(changed_files))

        args_list = [
            "--pr-body-file", str(body_file),
            "--changed-files-file", str(files_file),
        ]
        if base_ref:
            args_list += ["--base-ref", base_ref]

        import argparse
        monkeypatch.setattr(_sys, "argv", ["ci_check.py"] + args_list)

        captured = io.StringIO()
        monkeypatch.setattr(_sys, "stdout", captured)

        exit_code = 0
        try:
            cc.main()
        except SystemExit as e:
            exit_code = int(e.code) if e.code is not None else 0

        return exit_code, captured.getvalue()

    def test_no_risky_files_passes(self, monkeypatch, tmp_path):
        code, out = self._run_main(monkeypatch, tmp_path, "some body", ["src/util.py"])
        assert code == 0
        assert "skipped" in out

    def test_risky_files_with_heading_and_marker_passes(self, monkeypatch, tmp_path):
        body = f"{REVIEW_HEADING}\n{VALID_MARKER}"
        code, out = self._run_main(monkeypatch, tmp_path, body, ["src/auth/login.py"])
        assert code == 0
        assert "abc123" in out

    def test_risky_files_heading_only_fails(self, monkeypatch, tmp_path):
        body = f"{REVIEW_HEADING}\nno marker here"
        code, out = self._run_main(monkeypatch, tmp_path, body, ["src/auth/login.py"])
        assert code == 1
        assert "marker" in out.lower()

    def test_risky_files_no_heading_no_marker_fails(self, monkeypatch, tmp_path):
        code, out = self._run_main(monkeypatch, tmp_path, "just a PR body", ["src/auth/login.py"])
        assert code == 1
        assert "FAIL" in out

    def test_skip_review_warning_emitted(self, monkeypatch, tmp_path):
        body = f"{REVIEW_HEADING}\n{VALID_MARKER}\n[skip-review] some commit"
        code, out = self._run_main(monkeypatch, tmp_path, body, ["src/auth/login.py"])
        assert code == 0
        assert "::warning::" in out

    def test_skip_review_warning_not_emitted_without_risky(self, monkeypatch, tmp_path):
        body = "[skip-review] some commit"
        code, out = self._run_main(monkeypatch, tmp_path, body, ["src/util.py"])
        assert code == 0
        assert "::warning::" not in out


class TestBaseRefConfig:
    def test_base_ref_uses_git_show(self, monkeypatch):
        base_config = {"risky_patterns": ["custom_risky_xyz"]}

        fake_result = MagicMock()
        fake_result.returncode = 0
        fake_result.stdout = json.dumps(base_config)

        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: fake_result)

        patterns, excluded = cc._load_patterns("origin/main")
        assert "custom_risky_xyz" in patterns
        # Default patterns should NOT be used when base ref config is found
        assert "auth" not in patterns

    def test_base_ref_falls_back_to_defaults_on_error(self, monkeypatch):
        def raise_error(*a, **kw):
            raise subprocess.CalledProcessError(1, "git show")

        monkeypatch.setattr(subprocess, "run", raise_error)

        patterns, excluded = cc._load_patterns("origin/main")
        assert patterns == cc.DEFAULTS_RISKY
