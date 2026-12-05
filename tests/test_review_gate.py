"""
Unit tests for .claude/review/review_gate.py

Covers: _risky, _max_questions, _is_excluded, cmd_status (all branches),
cmd_mark (quiz + override + token validation), cmd_log_skip,
_format_branch_markdown skip-count, fingerprint change, hook regexes.
"""
import importlib.util
import json
import re
import time
from pathlib import Path

import pytest

# ── import review_gate from its non-package location ─────────────────────────

_GATE_PATH = Path(__file__).parent.parent / "src" / "review_gate.py"

def _load_module():
    spec = importlib.util.spec_from_file_location("review_gate", _GATE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

rg = _load_module()


# ── _risky ────────────────────────────────────────────────────────────────────

class TestRisky:
    PATTERNS = rg.DEFAULTS["risky_patterns"]

    def test_author_not_flagged(self):
        assert rg._risky(["author.py"], self.PATTERNS) == []

    def test_author_service_not_flagged(self):
        assert rg._risky(["src/author_service.py"], self.PATTERNS) == []

    def test_co_author_not_flagged(self):
        assert rg._risky(["co_author.py"], self.PATTERNS) == []

    def test_auth_flagged(self):
        assert rg._risky(["src/auth/login.py"], self.PATTERNS) == ["src/auth/login.py"]

    def test_api_key_flagged(self):
        assert rg._risky(["src/api_key.py"], self.PATTERNS) != []

    def test_private_key_flagged(self):
        assert rg._risky(["private_key.pem"], self.PATTERNS) != []

    def test_keyboard_not_flagged(self):
        assert rg._risky(["keyboard.ts"], self.PATTERNS) == []

    def test_monkey_not_flagged(self):
        assert rg._risky(["monkey.py"], self.PATTERNS) == []

    def test_oauth_flagged(self):
        assert rg._risky(["config/oauth.py"], self.PATTERNS) != []

    def test_stripe_flagged(self):
        assert rg._risky(["stripe_client.py"], self.PATTERNS) != []


# ── _max_questions ────────────────────────────────────────────────────────────

class TestMaxQuestions:
    def test_zero_lines(self):
        assert rg._max_questions(0) == 3

    def test_at_99(self):
        assert rg._max_questions(99) == 3

    def test_at_100(self):
        assert rg._max_questions(100) == 4

    def test_at_299(self):
        assert rg._max_questions(299) == 4

    def test_at_300(self):
        assert rg._max_questions(300) == 5

    def test_large(self):
        assert rg._max_questions(1000) == 5


# ── _is_excluded ──────────────────────────────────────────────────────────────

class TestIsExcluded:
    PATTERNS = rg.DEFAULTS["excluded_files"]

    def test_lockfile_excluded(self):
        assert rg._is_excluded("package-lock.json", self.PATTERNS)
        assert rg._is_excluded("yarn.lock", self.PATTERNS)
        assert rg._is_excluded("poetry.lock", self.PATTERNS)
        assert rg._is_excluded("Cargo.lock", self.PATTERNS)

    def test_minified_excluded(self):
        assert rg._is_excluded("app.min.js", self.PATTERNS)
        assert rg._is_excluded("styles.min.css", self.PATTERNS)

    def test_snap_excluded(self):
        assert rg._is_excluded("MyComponent.test.snap", self.PATTERNS)

    def test_dist_path_excluded(self):
        assert rg._is_excluded("dist/bundle.js", self.PATTERNS)

    def test_normal_file_not_excluded(self):
        assert not rg._is_excluded("src/auth/login.py", self.PATTERNS)
        assert not rg._is_excluded("README.md", self.PATTERNS)


# ── cmd_status ────────────────────────────────────────────────────────────────

class TestCmdStatus:
    def _run_status(self, monkeypatch, tmp_path, staged_files, stat_out, diff_out,
                    last_review=None, config=None):
        """Helper: patch git + file paths and return parsed status JSON."""
        import io, sys

        monkeypatch.setattr(rg, "CONFIG_FILE", tmp_path / "config.json")
        monkeypatch.setattr(rg, "LAST_REVIEW_FILE", tmp_path / ".last_review.json")
        monkeypatch.setattr(rg, "LOG_FILE", tmp_path / "log.jsonl")
        monkeypatch.setattr(rg, "BRANCHES_DIR", tmp_path / "branches")

        if config:
            (tmp_path / "config.json").write_text(json.dumps(config))

        if last_review:
            (tmp_path / ".last_review.json").write_text(json.dumps(last_review))

        def fake_run(cmd):
            if "--name-only" in cmd:
                return 0, "\n".join(staged_files)
            if "--shortstat" in cmd:
                return 0, stat_out
            return 0, diff_out

        monkeypatch.setattr(rg, "_run", fake_run)

        captured = io.StringIO()
        monkeypatch.setattr(sys, "stdout", captured)
        rg.cmd_status()
        return json.loads(captured.getvalue())

    def test_no_changes(self, monkeypatch, tmp_path):
        result = self._run_status(monkeypatch, tmp_path, [], "", "")
        assert result["would_allow_commit"] is True
        assert result["reason"] == "no changes"

    def test_small_change_allowed(self, monkeypatch, tmp_path):
        result = self._run_status(
            monkeypatch, tmp_path,
            ["src/util.py"],
            "1 file changed, 5 insertions(+)",
            "diff content",
        )
        assert result["would_allow_commit"] is True
        assert result["reason"] == "small change"

    def test_large_change_needs_review(self, monkeypatch, tmp_path):
        result = self._run_status(
            monkeypatch, tmp_path,
            ["src/util.py"],
            "1 file changed, 30 insertions(+), 5 deletions(-)",
            "x" * 100,
        )
        assert result["would_allow_commit"] is False
        assert result["reason"] == "needs_review"

    def test_risky_small_change_needs_review(self, monkeypatch, tmp_path):
        result = self._run_status(
            monkeypatch, tmp_path,
            ["src/auth/login.py"],
            "1 file changed, 3 insertions(+)",
            "diff content",
        )
        assert result["would_allow_commit"] is False
        assert result["reason"] == "needs_review"
        assert "src/auth/login.py" in result["risky_files"]

    def test_reviewed_fingerprint_allows(self, monkeypatch, tmp_path):
        import hashlib
        diff_content = "consistent diff content"
        fp = hashlib.sha256(diff_content.encode()).hexdigest()[:16]
        last_review = {"fingerprint": fp, "mode": "quiz"}

        result = self._run_status(
            monkeypatch, tmp_path,
            ["src/big.py"],
            "1 file changed, 50 insertions(+)",
            diff_content,
            last_review=last_review,
        )
        assert result["would_allow_commit"] is True
        assert result["reason"] == "reviewed"


# ── cmd_mark ──────────────────────────────────────────────────────────────────

class TestCmdMark:
    def _setup(self, monkeypatch, tmp_path):
        monkeypatch.setattr(rg, "CONFIG_FILE",       tmp_path / "config.json")
        monkeypatch.setattr(rg, "LAST_REVIEW_FILE",  tmp_path / ".last_review.json")
        monkeypatch.setattr(rg, "QUIZ_SESSION_FILE", tmp_path / ".quiz_session.json")
        monkeypatch.setattr(rg, "LOG_FILE",          tmp_path / "log.jsonl")
        monkeypatch.setattr(rg, "BRANCHES_DIR",      tmp_path / "branches")
        monkeypatch.setattr(rg, "_run", lambda cmd: (
            (0, "main") if "rev-parse" in cmd else
            (0, "src/foo.py") if "--name-only" in cmd else
            (0, "1 file changed, 5 insertions(+)") if "--shortstat" in cmd else
            (0, "diff --git a/src/foo.py")
        ))

    def _make_session(self, tmp_path, expired=False):
        import hashlib
        token = "testtoken123"
        expires_at = time.time() + (-10 if expired else 600)
        # Fingerprint must match what _staged_info() returns for the fake _run in _setup,
        # which returns "diff --git a/src/foo.py" for the full-diff call.
        fp = hashlib.sha256("diff --git a/src/foo.py".encode()).hexdigest()[:16]
        session = {"token": token, "fingerprint": fp, "expires_at": expires_at}
        (tmp_path / ".quiz_session.json").write_text(json.dumps(session))
        return token

    def test_quiz_requires_token(self, monkeypatch, tmp_path):
        self._setup(monkeypatch, tmp_path)
        import sys, io
        args = type("A", (), {
            "mode": "quiz", "token": "", "score": "3/3",
            "summary": "s", "explanation": "", "qa": "",
        })()
        captured = io.StringIO()
        monkeypatch.setattr(sys, "stdout", captured)
        with pytest.raises(SystemExit):
            rg.cmd_mark(args)
        assert "token" in json.loads(captured.getvalue())["error"]

    def test_quiz_rejects_wrong_token(self, monkeypatch, tmp_path):
        self._setup(monkeypatch, tmp_path)
        self._make_session(tmp_path)
        import sys, io
        args = type("A", (), {
            "mode": "quiz", "token": "wrongtoken", "score": "3/3",
            "summary": "s", "explanation": "", "qa": "",
        })()
        captured = io.StringIO()
        monkeypatch.setattr(sys, "stdout", captured)
        with pytest.raises(SystemExit):
            rg.cmd_mark(args)
        assert "invalid" in json.loads(captured.getvalue())["error"]

    def test_quiz_rejects_expired_token(self, monkeypatch, tmp_path):
        self._setup(monkeypatch, tmp_path)
        token = self._make_session(tmp_path, expired=True)
        import sys, io
        args = type("A", (), {
            "mode": "quiz", "token": token, "score": "3/3",
            "summary": "s", "explanation": "", "qa": "",
        })()
        captured = io.StringIO()
        monkeypatch.setattr(sys, "stdout", captured)
        with pytest.raises(SystemExit):
            rg.cmd_mark(args)
        assert "expired" in json.loads(captured.getvalue())["error"]

    def test_quiz_success_writes_files(self, monkeypatch, tmp_path):
        self._setup(monkeypatch, tmp_path)
        token = self._make_session(tmp_path)
        import sys, io
        args = type("A", (), {
            "mode": "quiz", "token": token, "score": "3/3",
            "summary": "added debounce", "explanation": "What changed: x.",
            "qa": "Q: Why? | A: Because.",
        })()
        captured = io.StringIO()
        monkeypatch.setattr(sys, "stdout", captured)
        rg.cmd_mark(args)

        result = json.loads(captured.getvalue())
        assert result["ok"] is True
        assert (tmp_path / ".last_review.json").exists()
        assert (tmp_path / "log.jsonl").exists()
        # Token consumed
        assert not (tmp_path / ".quiz_session.json").exists()

        branches_dir = tmp_path / "branches"
        assert any(branches_dir.rglob("reviews.json"))

    def test_quiz_no_duplicate_fingerprint(self, monkeypatch, tmp_path):
        self._setup(monkeypatch, tmp_path)

        for _ in range(2):
            token = self._make_session(tmp_path)
            import sys, io
            args = type("A", (), {
                "mode": "quiz", "token": token, "score": "3/3",
                "summary": "s", "explanation": "", "qa": "",
            })()
            monkeypatch.setattr(sys, "stdout", io.StringIO())
            # Second call should not add a duplicate for the same fingerprint
            try:
                rg.cmd_mark(args)
            except SystemExit:
                pass

        reviews_files = list((tmp_path / "branches").rglob("reviews.json"))
        if reviews_files:
            reviews = json.loads(reviews_files[0].read_text())
            fps = [r.get("fingerprint") for r in reviews if r.get("fingerprint")]
            assert len(fps) == len(set(fps))

    def test_override_writes_log(self, monkeypatch, tmp_path):
        self._setup(monkeypatch, tmp_path)
        import sys, io
        args = type("A", (), {
            "mode": "override", "token": "", "score": "", "summary": "",
            "explanation": "", "qa": "", "reason": "emergency deploy",
        })()
        captured = io.StringIO()
        monkeypatch.setattr(sys, "stdout", captured)
        rg.cmd_mark(args)
        assert json.loads(captured.getvalue())["ok"] is True
        log_lines = (tmp_path / "log.jsonl").read_text().strip().splitlines()
        assert len(log_lines) == 1
        assert json.loads(log_lines[0])["mode"] == "override"

    def test_override_saved_to_branch_reviews(self, monkeypatch, tmp_path):
        self._setup(monkeypatch, tmp_path)
        import sys, io
        args = type("A", (), {
            "mode": "override", "token": "", "score": "", "summary": "",
            "explanation": "", "qa": "", "reason": "hotfix",
        })()
        monkeypatch.setattr(sys, "stdout", io.StringIO())
        rg.cmd_mark(args)
        branches_dir = tmp_path / "branches"
        reviews_files = list(branches_dir.rglob("reviews.json"))
        assert reviews_files, "override should create a branch reviews file"
        reviews = json.loads(reviews_files[0].read_text())
        assert any(r.get("mode") == "override" and r.get("reason") == "hotfix" for r in reviews)


# ── cmd_log_skip ──────────────────────────────────────────────────────────────

class TestCmdLogSkip:
    def test_skip_logged_to_jsonl_and_branch(self, monkeypatch, tmp_path):
        monkeypatch.setattr(rg, "CONFIG_FILE",  tmp_path / "config.json")
        monkeypatch.setattr(rg, "LOG_FILE",     tmp_path / "log.jsonl")
        monkeypatch.setattr(rg, "BRANCHES_DIR", tmp_path / "branches")
        monkeypatch.setattr(rg, "_run", lambda cmd: (
            (0, "main") if "rev-parse" in cmd else
            (0, "") if "--name-only" in cmd else
            (0, "")
        ))

        import sys, io
        args = type("A", (), {"message": "[skip-review] quick fix"})()
        monkeypatch.setattr(sys, "stdout", io.StringIO())
        rg.cmd_log_skip(args)

        log_text = (tmp_path / "log.jsonl").read_text()
        entry = json.loads(log_text.strip())
        assert entry["mode"] == "skip"
        assert entry["message"] == "[skip-review] quick fix"

        reviews = list((tmp_path / "branches").rglob("reviews.json"))
        assert reviews
        skip_entries = [r for r in json.loads(reviews[0].read_text()) if r.get("mode") == "skip"]
        assert len(skip_entries) == 1


# ── _format_branch_markdown ───────────────────────────────────────────────────

class TestFormatBranchMarkdown:
    def test_empty_returns_empty(self):
        assert rg._format_branch_markdown([]) == ""

    def test_skip_count_in_header(self):
        reviews = [
            {"mode": "quiz",  "summary": "added login", "timestamp": "2024-01-01T00:00:00Z",
             "explanation": "", "qa": "", "score": "3/3", "fingerprint": "abc"},
            {"mode": "skip",  "message": "[skip-review] typo"},
            {"mode": "skip",  "message": "[skip-review] fmt"},
        ]
        md = rg._format_branch_markdown(reviews)
        assert "## AI Handoff Reviews" in md
        assert "1 commit review" in md
        assert "2 commits skipped" in md

    def test_no_skip_header_without_skips(self):
        reviews = [
            {"mode": "quiz", "summary": "s", "timestamp": "2024-01-01T00:00:00Z",
             "explanation": "", "qa": "", "score": "2/3", "fingerprint": "abc"},
        ]
        md = rg._format_branch_markdown(reviews)
        assert "skipped" not in md

    def test_skip_entries_not_rendered_as_commits(self):
        reviews = [
            {"mode": "skip", "message": "[skip-review] quick fix"},
        ]
        md = rg._format_branch_markdown(reviews)
        assert "## AI Handoff Reviews" in md
        assert "### Commit" not in md


# ── fingerprint change ────────────────────────────────────────────────────────

class TestFingerprint:
    def test_different_diffs_produce_different_fingerprints(self, monkeypatch, tmp_path):
        monkeypatch.setattr(rg, "CONFIG_FILE",  tmp_path / "config.json")
        monkeypatch.setattr(rg, "BRANCHES_DIR", tmp_path / "branches")

        def make_fp(diff_content):
            monkeypatch.setattr(rg, "_run", lambda cmd: (
                (0, "src/foo.py") if "--name-only" in cmd else
                (0, "1 file changed, 10 insertions(+)") if "--shortstat" in cmd else
                (0, diff_content)
            ))
            _, _, fp = rg._staged_info()
            return fp

        fp1 = make_fp("diff --git a/foo.py\n+line one")
        fp2 = make_fp("diff --git a/foo.py\n+line two")
        assert fp1 != fp2

    def test_lockfile_change_affects_fingerprint_but_not_line_count(self, monkeypatch, tmp_path):
        """Excluded files are removed from line counts but still covered by the fingerprint.

        The fingerprint hashes staged blob IDs, so any content change — including to
        excluded lockfiles or generated assets — invalidates the session token.
        """
        monkeypatch.setattr(rg, "CONFIG_FILE",  tmp_path / "config.json")
        monkeypatch.setattr(rg, "BRANCHES_DIR", tmp_path / "branches")

        def make_staged_info(lockfile_blob):
            blob_output = (
                f"100644 abc123def456abc123def456abc123def456abc1 0\tsrc/app.py\n"
                f"100644 {lockfile_blob} 0\tpackage-lock.json\n"
            )

            def fake_run(cmd):
                if "--name-only" in cmd:
                    return 0, "package-lock.json\nsrc/app.py"
                if "--shortstat" in cmd:
                    return 0, "1 file changed, 1 insertion(+)"
                if "ls-files" in cmd:
                    return 0, blob_output
                return 0, ""

            monkeypatch.setattr(rg, "_run", fake_run)
            return rg._staged_info()

        files1, lines1, fp1 = make_staged_info("aaa000111222333444555666777888999aaabbb1")
        files2, lines2, fp2 = make_staged_info("bbb000111222333444555666777888999aaabbb2")

        assert "package-lock.json" in files1   # excluded files still visible
        assert lines1 == 1                      # excluded from line count
        assert lines2 == 1
        assert fp1 != fp2, "changing an excluded file's content must change the fingerprint"


# ── hook regex ────────────────────────────────────────────────────────────────

# ── quiz token fingerprint binding ───────────────────────────────────────────

class TestQuizFingerprintBinding:
    def _setup(self, monkeypatch, tmp_path, diff_content="diff --git a/src/foo.py"):
        monkeypatch.setattr(rg, "CONFIG_FILE",       tmp_path / "config.json")
        monkeypatch.setattr(rg, "LAST_REVIEW_FILE",  tmp_path / ".last_review.json")
        monkeypatch.setattr(rg, "QUIZ_SESSION_FILE", tmp_path / ".quiz_session.json")
        monkeypatch.setattr(rg, "LOG_FILE",          tmp_path / "log.jsonl")
        monkeypatch.setattr(rg, "BRANCHES_DIR",      tmp_path / "branches")
        monkeypatch.setattr(rg, "_run", lambda cmd: (
            (0, "main") if "rev-parse" in cmd else
            (0, "src/foo.py") if "--name-only" in cmd else
            (0, "1 file changed, 50 insertions(+)") if "--shortstat" in cmd else
            (0, diff_content)
        ))

    def test_matching_fingerprint_succeeds(self, monkeypatch, tmp_path):
        import hashlib, io, sys as _sys
        diff = "diff --git a/src/foo.py\n+some change"
        fp = hashlib.sha256(diff.encode()).hexdigest()[:16]
        self._setup(monkeypatch, tmp_path, diff_content=diff)
        session = {"token": "tok1", "fingerprint": fp, "expires_at": time.time() + 600}
        (tmp_path / ".quiz_session.json").write_text(json.dumps(session))

        args = type("A", (), {
            "mode": "quiz", "token": "tok1", "score": "3/3",
            "summary": "s", "explanation": "", "qa": "",
        })()
        monkeypatch.setattr(_sys, "stdout", io.StringIO())
        rg.cmd_mark(args)
        assert not (tmp_path / ".quiz_session.json").exists()

    def test_changed_fingerprint_rejected_token_not_consumed(self, monkeypatch, tmp_path):
        import hashlib, io, sys as _sys
        current_diff = "diff --git a/src/new_version.py"
        old_diff = "diff --git a/src/old_version.py"
        current_fp = hashlib.sha256(current_diff.encode()).hexdigest()[:16]
        old_fp = hashlib.sha256(old_diff.encode()).hexdigest()[:16]
        assert current_fp != old_fp

        self._setup(monkeypatch, tmp_path, diff_content=current_diff)
        session = {"token": "tok2", "fingerprint": old_fp, "expires_at": time.time() + 600}
        (tmp_path / ".quiz_session.json").write_text(json.dumps(session))

        args = type("A", (), {
            "mode": "quiz", "token": "tok2", "score": "3/3",
            "summary": "s", "explanation": "", "qa": "",
        })()
        captured = io.StringIO()
        monkeypatch.setattr(_sys, "stdout", captured)
        with pytest.raises(SystemExit):
            rg.cmd_mark(args)
        result = json.loads(captured.getvalue())
        assert result["ok"] is False
        assert "changed" in result["error"]
        # Token NOT consumed — session file must still exist
        assert (tmp_path / ".quiz_session.json").exists()

    def test_empty_session_fingerprint_fails_mark(self, monkeypatch, tmp_path):
        import io, sys as _sys
        self._setup(monkeypatch, tmp_path, diff_content="diff xyz")
        # An empty session fingerprint no longer authorizes any diff — the comparison
        # is always strict so a stale or empty token cannot authorize a live staged diff.
        session = {"token": "tok3", "fingerprint": "", "expires_at": time.time() + 600}
        (tmp_path / ".quiz_session.json").write_text(json.dumps(session))

        args = type("A", (), {
            "mode": "quiz", "token": "tok3", "score": "3/3",
            "summary": "s", "explanation": "", "qa": "",
        })()
        captured = io.StringIO()
        monkeypatch.setattr(_sys, "stdout", captured)
        with pytest.raises(SystemExit):
            rg.cmd_mark(args)
        result = json.loads(captured.getvalue())
        assert result["ok"] is False
        assert "changed" in result["error"]


# ── _format_branch_markdown fingerprint marker ────────────────────────────────

class TestFormatMarkdownFingerprint:
    def test_fingerprint_marker_present(self):
        reviews = [
            {"mode": "quiz", "summary": "s", "timestamp": "2024-01-01T00:00:00Z",
             "explanation": "", "qa": "", "score": "3/3", "fingerprint": "abc123"},
        ]
        md = rg._format_branch_markdown(reviews)
        assert "<!-- ai-handoff: fingerprints=abc123 -->" in md

    def test_multiple_fingerprints_in_marker(self):
        reviews = [
            {"mode": "quiz", "summary": "s1", "timestamp": "2024-01-01T00:00:00Z",
             "explanation": "", "qa": "", "score": "3/3", "fingerprint": "aaa"},
            {"mode": "quiz", "summary": "s2", "timestamp": "2024-01-02T00:00:00Z",
             "explanation": "", "qa": "", "score": "3/3", "fingerprint": "bbb"},
        ]
        md = rg._format_branch_markdown(reviews)
        assert "<!-- ai-handoff: fingerprints=aaa,bbb -->" in md

    def test_skip_entries_excluded_from_marker(self):
        reviews = [
            {"mode": "quiz", "summary": "s", "timestamp": "2024-01-01T00:00:00Z",
             "explanation": "", "qa": "", "score": "3/3", "fingerprint": "abc"},
            {"mode": "skip", "message": "[skip-review] typo"},
        ]
        md = rg._format_branch_markdown(reviews)
        # Only quiz fingerprint appears
        assert "fingerprints=abc" in md
        assert "skip" not in md.split("fingerprints=")[1].split("-->")[0]

    def test_no_marker_when_no_quiz_fingerprints(self):
        reviews = [{"mode": "skip", "message": "[skip-review] typo"}]
        md = rg._format_branch_markdown(reviews)
        assert "ai-handoff: fingerprints" not in md


# ── hook regex ────────────────────────────────────────────────────────────────

class TestHookRegex:
    PAT = r"\bgit(?:\s+(?:-[a-zA-Z](?:\s+\S+)?|--[a-z][\w-]*))*\s+commit\b"

    def test_plain_commit(self):
        assert re.search(self.PAT, "git commit -m 'x'")

    def test_capital_C_flag(self):
        assert re.search(self.PAT, "git -C /some/path commit -m 'x'")

    def test_lowercase_c_flag(self):
        assert re.search(self.PAT, "git -c user.email=x@y.com commit -m 'msg'")

    def test_no_pager_flag(self):
        assert re.search(self.PAT, "git --no-pager commit")

    def test_log_grep_no_match(self):
        assert not re.search(self.PAT, "git log --grep commit")

    def test_grep_pipe_no_match(self):
        assert not re.search(self.PAT, "git show --pretty='%s' HEAD | grep commit")
