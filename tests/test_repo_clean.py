"""The repository's own files pass the generic guard (the same check CI runs as `guard --all --generic`)."""
from pathlib import Path

from conftest import es

REPO = Path(__file__).resolve().parents[1]
ROOTS = ["README.md", "docs", "env", "tools", "tests", "workspace", ".github", ".gitattributes", ".gitignore"]


def deliverable_files():
    out = []
    for name in ROOTS:
        p = REPO / name
        out += [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
    return [f for f in out if "__pycache__" not in f.parts and ".pytest_cache" not in f.parts]


def test_the_repository_passes_its_own_generic_guard():
    """The generic scan needs no context (CI runs the same check as `guard --all --generic`); building none keeps this
    test independent of where the clone happens to sit (the CLI refuses a workspace inside a git checkout)."""
    files = deliverable_files()
    assert len(files) > 10
    found = es.guard_paths(REPO, files, es.make_scanner(None, "public", True))
    assert not found, "\n".join(f"{f.where}:{f.line}: {f.kind}" for f in found)


def test_the_manifest_loads_and_every_entry_resolves_its_variables():
    manifest = es.load_manifest(REPO)
    ids = [e["id"] for e in manifest["entries"]]
    assert ids == ["claude-settings", "claude-memory", "codex-config", "peerhub-models", "agy-settings",
                   "claude-local-md", "rules-claude-md", "rules-agents-md", "rules-settings", "rules-hygiene-hook",
                   "rules-context-budget-hook", "rules-block-monitor-hook", "rules-context-budget-test", "rules-handoff-inject-test", "skill-cross-check-chain-py",
                   "skill-cross-check-ask-sh", "skill-cross-check-audit-py", "skill-cross-check-chain-sh",
                   "skill-cross-check-collect-py", "skill-cross-check", "skill-refresh-model-profiles", "skill-release-peerhub", "skill-session-close"]
    assert manifest["workspace"] == ".." and manifest["public_auto"] == []
    assert manifest["env_vars"] == ["HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME"]
    assert [r["path"] for r in manifest["repos"]] == ["peerhub", "VerySimpleGuide", "review-bench-private"]
    assert "allow" not in manifest


def test_every_public_entry_has_its_template_in_the_repository_and_nothing_else_lives_under_workspace():
    manifest = es.load_manifest(REPO)
    public = [e for e in manifest["entries"] if e.get("store") == "public"]
    assert len(public) == 17 and all(e.get("kind", "file") == "file" and "include" not in e for e in public)
    expected = {"workspace/" + e["live"].split("}/", 1)[1] for e in public}
    found = {f.relative_to(REPO).as_posix() for f in (REPO / "workspace").rglob("*") if f.is_file()
             and "__pycache__" not in f.parts}
    assert found == expected
