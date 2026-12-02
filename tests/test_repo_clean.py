"""The repository's own files pass the generic guard (the same check CI runs as `guard --all --generic`)."""
from pathlib import Path

from conftest import es

REPO = Path(__file__).resolve().parents[1]
ROOTS = ["README.md", "docs", "env", "tools", "tests", ".github", ".gitattributes", ".gitignore"]


def deliverable_files():
    out = []
    for name in ROOTS:
        p = REPO / name
        out += [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
    return [f for f in out if "__pycache__" not in f.parts and ".pytest_cache" not in f.parts]


def test_the_repository_passes_its_own_generic_guard(capsys):
    files = deliverable_files()
    assert len(files) > 10
    rc = es.main(["--root", str(REPO), "guard", "--generic", *map(str, files)], env={})
    captured = capsys.readouterr()
    assert rc == 0, captured.err


def test_the_manifest_loads_and_every_entry_resolves_its_variables():
    manifest = es.load_manifest(REPO)
    ids = [e["id"] for e in manifest["entries"]]
    assert ids == ["claude-settings", "claude-memory", "codex-config", "peerhub-models", "agy-settings",
                   "claude-local-md"]
    assert manifest["env_vars"] == ["HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME"]
    assert [r["path"] for r in manifest["repos"]] == ["peerhub", "VerySimpleGuide"]
    assert manifest["allow"], "the allow list carries the literal examples"
