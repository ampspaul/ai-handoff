"""
Unit tests for src/git_commit_hook.py logic.
Loads the module directly and calls check_command() with a mock gate_status_fn.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_HOOK_PATH = Path(__file__).parent.parent / "src" / "git_commit_hook.py"


def _load_hook():
    spec = importlib.util.spec_from_file_location("git_commit_hook", _HOOK_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook = _load_hook()

NEEDS_REVIEW = {"would_allow_commit": False}
ALLOW        = {"would_allow_commit": True}


class TestGitCommitGate:
    def test_commit_needs_review_blocked(self):
        result = hook.check_command("git commit -m 'msg'", gate_status_fn=lambda: NEEDS_REVIEW)
        assert result is not None
        assert result["continue"] is False

    def test_commit_allowed_passes(self):
        result = hook.check_command("git commit -m 'msg'", gate_status_fn=lambda: ALLOW)
        assert result is None

    def test_skip_review_bypasses_gate(self):
        result = hook.check_command(
            "git commit -m '[skip-review] quick fix'",
            gate_status_fn=lambda: NEEDS_REVIEW,
        )
        assert result is None

    def test_non_commit_commands_allowed(self):
        for cmd in ["ls -la", "npm install", "echo hello", "pytest tests/"]:
            assert hook.check_command(cmd, gate_status_fn=lambda: NEEDS_REVIEW) is None, \
                f"Should allow: {cmd}"

    def test_git_log_not_blocked(self):
        assert hook.check_command(
            "git log --oneline", gate_status_fn=lambda: NEEDS_REVIEW
        ) is None


class TestMarkChecks:
    def test_quiz_without_token_denied(self):
        result = hook.check_command(
            "python3 .claude/review/review_gate.py mark --mode quiz --score 3/3"
        )
        assert result is not None
        assert result["continue"] is False

    def test_quiz_with_token_passes_hook(self):
        result = hook.check_command(
            "python3 .claude/review/review_gate.py mark --mode quiz "
            "--token abc123 --score 3/3 --summary s"
        )
        assert result is None

    def test_override_without_reason_denied(self):
        result = hook.check_command(
            "python3 .claude/review/review_gate.py mark --mode override"
        )
        assert result is not None
        assert result["continue"] is False

    def test_override_with_quoted_reason_allowed(self):
        result = hook.check_command(
            'python3 .claude/review/review_gate.py mark --mode override --reason "emergency deploy"'
        )
        assert result is None

    def test_override_with_bare_reason_allowed(self):
        result = hook.check_command(
            "python3 .claude/review/review_gate.py mark --mode override --reason emergency"
        )
        assert result is None

    def test_override_equals_syntax_denied(self):
        result = hook.check_command(
            "python3 .claude/review/review_gate.py mark --mode=override"
        )
        assert result is not None
        assert result["continue"] is False

    def test_override_equals_syntax_with_reason_allowed(self):
        result = hook.check_command(
            'python3 .claude/review/review_gate.py mark --mode=override --reason "hotfix"'
        )
        assert result is None

    def test_override_empty_quoted_reason_denied(self):
        result = hook.check_command(
            "python3 .claude/review/review_gate.py mark --mode override --reason ''"
        )
        assert result is not None
        assert result["continue"] is False


class TestTamperDetection:
    def test_write_to_last_review_denied(self):
        result = hook.check_command(
            "echo '{\"ok\":true}' > .claude/review/.last_review.json"
        )
        assert result is not None
        assert result["continue"] is False

    def test_rm_quiz_session_denied(self):
        result = hook.check_command("rm .claude/review/.quiz_session.json")
        assert result is not None
        assert result["continue"] is False

    def test_cp_config_denied(self):
        result = hook.check_command(
            "cp /tmp/fake_config.json .claude/review/config.json"
        )
        assert result is not None
        assert result["continue"] is False

    def test_sed_settings_with_hooks_denied(self):
        result = hook.check_command(
            "sed -i 's/hooks/x/' .claude/settings.json"
        )
        assert result is not None
        assert result["continue"] is False

    def test_normal_rm_allowed(self):
        result = hook.check_command("rm /tmp/tempfile.txt")
        assert result is None

    def test_normal_echo_allowed(self):
        result = hook.check_command("echo hello")
        assert result is None

    def test_read_last_review_allowed(self):
        result = hook.check_command("cat .claude/review/.last_review.json")
        assert result is None
