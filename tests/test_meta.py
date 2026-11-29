"""
Meta tests: verify skill name, README, hook, and installer all reference /ai-handoff.
"""
from pathlib import Path

REPO = Path(__file__).parent.parent


def test_skill_frontmatter_name_is_ai_handoff():
    md = (REPO / "commands" / "ai-handoff.md").read_text()
    # First line of frontmatter should be the name field
    for line in md.splitlines():
        if line.startswith("name:"):
            assert line.strip() == "name: ai-handoff", f"Expected 'name: ai-handoff', got: {line!r}"
            return
    raise AssertionError("No 'name:' field found in commands/ai-handoff.md frontmatter")


def test_readme_references_ai_handoff():
    readme = (REPO / "README.md").read_text()
    assert "/ai-handoff" in readme, "README.md must reference /ai-handoff"


def test_readme_does_not_reference_review_before_commit_command():
    readme = (REPO / "README.md").read_text()
    assert "/review-before-commit" not in readme, \
        "README.md should not reference old /review-before-commit command"


def test_hook_references_ai_handoff():
    hook = (REPO / "src" / "git_commit_hook.py").read_text()
    assert "/ai-handoff" in hook, "git_commit_hook.py must reference /ai-handoff"


def test_install_sh_references_ai_handoff():
    install = (REPO / "install.sh").read_text()
    assert "/ai-handoff" in install, "install.sh must reference /ai-handoff"
