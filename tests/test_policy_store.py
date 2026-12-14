"""Offline policy storage tests with local Git repositories and an isolated data reader."""
from pathlib import Path

import pytest

from conftest import g, make_link
import envsync
import policy_store as store


def release(root, data, *, allow_empty=False):
    (root / "shared/catalog.toml").write_bytes(data)
    g(root, "add", "shared")
    g(root, "commit", "-qm", "release", *( ["--allow-empty"] if allow_empty else []))
    return g(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "workspace" / "sample"
    root.mkdir(parents=True)
    g(root, "init", "-q")
    (root / "env").mkdir()
    (root / "env/manifest.toml").write_text('schema=1\nworkspace=".."\n')
    (root / "shared").mkdir()
    monkeypatch.setattr(store.rules, "FILES", ("shared/catalog.toml",))

    def load(files, private=()):
        raw = files["shared/catalog.toml"]
        if raw == b"v3":
            raise ValueError("UNSUPPORTED")
        return {"data": raw}

    monkeypatch.setattr(store.rules, "load", load)
    monkeypatch.setattr(store.rules, "brief", lambda *args: {"code": 0})
    return root, release(root, b"v1\r\n"), release(root, b"v2")


def state(root):
    return {p: (p.read_bytes(), p.stat().st_mtime_ns)
            for p in (root / ".envsync/policy").rglob("*") if p.is_file()}


def test_pin_no_writes_and_repeat(repo):
    root, one, two = repo
    (root / "shared/catalog.toml").write_bytes(b"modified")
    with pytest.raises(ValueError):
        store.plan(root, "HEAD")
    assert store.head(root) == two
    plan = store.plan(root, one)
    assert not (root / ".envsync").exists()
    assert store.apply(root, one, plan["plan_id"])["changed"]
    assert store.active(root)["catalog"]["data"] == b"v1\r\n"
    before = state(root)
    assert store.install(root, one)["changed"] == []
    assert state(root) == before
    assert (root / "shared/catalog.toml").read_bytes() == b"modified"


def test_plan_exposes_target_selections(repo):
    root, one, _ = repo
    preview = store.plan(root, one)
    assert {"previous_selections", "proposed_selections", "affected_checks", "conflict_reasons"} <= preview.keys()


def test_plan_compares_edited_subscription_with_activation_selections(repo, monkeypatch):
    root, one, two = repo
    sub = store.path(root, "subscription.toml")
    sub.parent.mkdir(parents=True, exist_ok=True)
    before = (CONFIG + b'\n[[project]]\nid="sample"\npath="sample"\ncases=["A"]\nrequired_checks=[]\n'
              b'[[project.routes]]\nentry="direct"\nclient="cli"\nrole="implementer"\n')
    sub.write_bytes(before)
    monkeypatch.setattr(store.rules, "brief", lambda catalog, project, route:
                        {"code": 0, "rule_ids": [project["cases"][0]]})
    store.install(root, one)
    after = before.replace(b'cases=["A"]', b'cases=["B"]').replace(b'required_checks=[]',
                                                                      b'required_checks=["unit"]')
    preview = store.plan(root, two, transform=lambda _: after)
    assert preview["previous_selections"]["sample"][0]["brief_digest"] != \
        preview["proposed_selections"]["sample"][0]["brief_digest"]
    assert preview["previous_selections"]["sample"][0]["route"] == \
        preview["proposed_selections"]["sample"][0]["route"]
    assert preview["previous_selections"]["sample"][0]["checks"] == []
    assert preview["proposed_selections"]["sample"][0]["checks"] == ["unit"]


def test_stale_apply_does_not_finish_interrupted_rollback(repo, monkeypatch):
    root, one, _ = repo
    saved = store.plan(root, one)
    store.install(root, one)
    current = store.active(root)
    write = envsync.write_atomic

    def fail(file, data):
        if file.name.endswith(".done"):
            raise OSError()
        write(file, data)

    with monkeypatch.context() as patch:
        patch.setattr(envsync, "write_atomic", fail)
        with pytest.raises(OSError):
            store.rollback(root, current["activation_id"], current["policy_digest"])
    before = state(root)
    with pytest.raises(store.StoreError, match="STALE_PLAN"):
        store.apply(root, one, saved["plan_id"])
    assert state(root) == before


def test_plan_selection_diff_includes_verification_and_removed_checks(repo):
    root, one, two = repo
    config = (CONFIG + b'\n[[project]]\nid="sample"\npath="sample"\n'
              b'review_required=false\nrequired_checks=["unit"]\n'
              b'[[project.routes]]\nentry="direct"\nclient="cli"\nrole="implementer"\n')
    sub = store.path(root, "subscription.toml")
    sub.parent.mkdir(parents=True, exist_ok=True)
    sub.write_bytes(config)
    store.install(root, one)
    changed = config.replace(b'review_required=false', b'review_required=true').replace(
        b'required_checks=["unit"]', b'required_checks=[]')
    preview = store.plan(root, two, transform=lambda _: changed)
    assert preview["previous_selections"]["sample"] != preview["proposed_selections"]["sample"]
    assert "unit" in preview["affected_checks"] and "none" not in preview["affected_checks"]


@pytest.mark.parametrize(("old", "new"), [(b'allow_na=[]', b'allow_na=["unit"]'),
                                           (b'enforce=[]', b'enforce=["status-evidence"]')])
def test_plan_selection_diff_includes_delivery_settings(repo, monkeypatch, old, new):
    root, one, two = repo
    config = (CONFIG + b'\n[[project]]\nid="sample"\npath="sample"\n'
              b'cases=["A"]\nrequired_checks=["unit"]\nallow_na=[]\nenforce=[]\n'
              b'[[project.routes]]\nentry="direct"\nclient="cli"\nrole="implementer"\n')
    sub = store.path(root, "subscription.toml")
    sub.parent.mkdir(parents=True, exist_ok=True)
    sub.write_bytes(config)
    monkeypatch.setattr(store.rules, "brief", lambda catalog, project, route:
                        {"code": 0, "rule_ids": ["unit"]})
    store.install(root, one)
    preview = store.plan(root, two, transform=lambda _: config.replace(old, new))
    assert preview["previous_selections"]["sample"] != preview["proposed_selections"]["sample"]
    assert "unit" in preview["affected_checks"]


@pytest.mark.parametrize(("old", "new"), [(b'path="sample"', b'path="sample-moved"'),
                                           (b'case_sensitive=false', b'case_sensitive=true')])
def test_plan_selection_diff_includes_project_scope_settings(repo, monkeypatch, old, new):
    root, one, two = repo
    config = (CONFIG + b'\n[[project]]\nid="sample"\npath="sample"\n'
              b'case_sensitive=false\nrequired_checks=["unit"]\n'
              b'[[project.routes]]\nentry="direct"\nclient="cli"\nrole="implementer"\n')
    sub = store.path(root, "subscription.toml")
    sub.parent.mkdir(parents=True, exist_ok=True)
    sub.write_bytes(config)
    monkeypatch.setattr(store.rules, "brief", lambda catalog, project, route:
                        {"code": 0, "rule_ids": ["unit"], "reasons": [], "settings": {}})
    store.install(root, one)
    preview = store.plan(root, two, transform=lambda _: config.replace(old, new))
    assert preview["previous_selections"]["sample"] != preview["proposed_selections"]["sample"]


def test_rollback_persists_selection_metadata(repo):
    root, one, two = repo
    store.install(root, one)
    current = store.install(root, two)
    store.rollback(root, current["activation_id"], current["policy_digest"])
    preview = store.plan(root, one)
    assert preview["previous_selections"] == preview["proposed_selections"] == {}


def test_stale_manifest_and_active(repo):
    root, one, two = repo
    plan = store.plan(root, two)
    with (root / "env/manifest.toml").open("a") as stream:
        stream.write('[[repo]]\npath="extra"\n')
    assert "extra" in store.inventory(root)
    with pytest.raises(store.StoreError, match="STALE_PLAN"):
        store.apply(root, two, plan["plan_id"])
    plan = store.plan(root, two)
    store.install(root, one)
    before = state(root)
    with pytest.raises(store.StoreError, match="STALE_PLAN"):
        store.apply(root, two, plan["plan_id"])
    assert state(root) == before


def test_lock_incompatible_and_rollback(repo):
    root, one, two = repo
    with envsync.file_lock(root / ".envsync/lock", 0):
        with pytest.raises(store.StoreError, match="LOCKED") as ex:
            store.install(root, one)
        assert ex.value.code == 4
    store.install(root, one)
    current = store.install(root, two)
    with pytest.raises(ValueError, match="UNSUPPORTED"):
        store.install(root, release(root, b"v3"))
    args = current["activation_id"], current["policy_digest"]
    with pytest.raises(store.StoreError):
        store.rollback(root, args[0], "0" * 64)
    assert store.rollback(root, *args)["policy_commit"] == one
    assert store.active(root)["policy_commit"] == one


CONFIG = b'schema=1\nworkspace_id="local"\nsource_id="local"\nupdate="pinned"\n'


def test_rollback_skips_subscription_only_activation(repo):
    root, one, two = repo
    store.install(root, one)
    store.install(root, two)
    current = store.install(root, two, transform=lambda raw: raw + b"\n# enrollment\n")
    rolled = store.rollback(root, current["activation_id"], current["policy_digest"])
    assert rolled["policy_commit"] == one


def test_rollback_deactivates_after_same_commit_enrollment(repo):
    root, one, _ = repo
    store.install(root, one)
    current = store.install(root, one, transform=lambda raw: raw + b"\n# enrollment\n")
    store.rollback(root, current["activation_id"], current["policy_digest"])
    with pytest.raises(store.StoreError, match="INACTIVE"):
        store.active(root)
    assert b"# enrollment" in store.path(root, "subscription.toml").read_bytes()


def test_rollback_preserves_distinct_commits_with_identical_digest(repo):
    root, one, _ = repo
    (root / "marker").write_text("two")
    g(root, "add", "marker")
    g(root, "commit", "-qm", "distinct commit two")
    two = release(root, b"v1\r\n")
    (root / "marker").write_text("three")
    g(root, "add", "marker")
    g(root, "commit", "-qm", "distinct commit three")
    three = release(root, b"v1\r\n", allow_empty=True)
    store.install(root, one)
    store.install(root, two)
    current = store.install(root, three)
    assert current["policy_digest"] == store.active(root)["policy_digest"]
    rolled = store.rollback(root, current["activation_id"], current["policy_digest"])
    assert rolled["policy_commit"] == two


def test_plan_lists_routes_for_identical_bundle_distinct_commit(repo):
    root, one, _ = repo
    config = (CONFIG + b'\n[[project]]\nid="sample"\npath="sample"\nrequired_checks=["unit"]\n'
              b'[[project.routes]]\nentry="direct"\nclient="cli"\nrole="implementer"\n')
    sub = store.path(root, "subscription.toml")
    sub.parent.mkdir(parents=True, exist_ok=True)
    sub.write_bytes(config)
    store.install(root, one)
    (root / "marker").write_text("two")
    g(root, "add", "marker")
    g(root, "commit", "-qm", "distinct commit two")
    two = release(root, b"v1\r\n")
    (root / "marker").write_text("three")
    g(root, "add", "marker")
    g(root, "commit", "-qm", "distinct commit three")
    three = release(root, b"v1\r\n", allow_empty=True)

    preview = store.plan(root, two)
    assert list(preview["proposed_selections"]) == ["sample"]
    store.install(root, two)
    same_commit = store.plan(root, two)
    assert same_commit["previous_selections"] == {}
    assert same_commit["proposed_selections"] == {}


def test_interrupted_first_pointer_retries_only_the_original_plan(repo, monkeypatch):
    root, one, two = repo
    write = envsync.write_atomic

    def fail(file, data):
        if file.name == "active.json":
            raise OSError()
        write(file, data)

    preview = store.plan(root, one)
    with monkeypatch.context() as patch:
        patch.setattr(envsync, "write_atomic", fail)
        with pytest.raises(OSError):
            store.apply(root, one, preview["plan_id"])
    history = store.path(root, "history")
    record, = history.glob("*.json")
    before = state(root)
    with pytest.raises(store.StoreError, match="RECOVERY_PENDING"):
        store.install(root, two)
    with pytest.raises(store.StoreError, match="RECOVERY_PENDING"):
        store.install(root, one, transform=lambda _: CONFIG)
    assert state(root) == before
    recovered = store.apply(root, one, preview["plan_id"])
    assert recovered["activation_id"] == record.stem
    assert store.active(root)["policy_commit"] == one
    assert list(history.glob("*.json")) == [record]
    pointer = store.path(root, "active.json")
    pointer.rename(pointer.with_suffix(".bak"))
    with pytest.raises(store.StoreError, match="MISSING_POINTER"):
        store.install(root, one)


def test_interrupted_first_pointer_with_existing_subscription(repo, monkeypatch):
    root, one, two = repo
    sub = store.path(root, "subscription.toml")
    sub.parent.mkdir(parents=True, exist_ok=True)
    sub.write_bytes(CONFIG)
    write = envsync.write_atomic

    def fail(file, data):
        if file.name == "active.json":
            raise OSError()
        write(file, data)

    preview = store.plan(root, one)
    with monkeypatch.context() as patch:
        patch.setattr(envsync, "write_atomic", fail)
        with pytest.raises(OSError):
            store.apply(root, one, preview["plan_id"])
    with pytest.raises(store.StoreError, match="RECOVERY_PENDING"):
        store.install(root, two)
    recovered = store.apply(root, one, preview["plan_id"])
    assert recovered["policy_commit"] == one
    assert store.active(root)["policy_commit"] == one


def test_successful_unchanged_first_activation_detects_lost_pointer(repo):
    root, one, _ = repo
    sub = store.path(root, "subscription.toml")
    sub.parent.mkdir(parents=True, exist_ok=True)
    sub.write_bytes(CONFIG)
    store.install(root, one)
    store.path(root, "active.json").unlink()
    with pytest.raises(store.StoreError, match="MISSING_POINTER"):
        store.install(root, one)


@pytest.mark.parametrize("failure,complete_with_install", [("active.json", False), (".done", True)])
def test_interrupted_rollback_to_inactive_is_recoverable(repo, monkeypatch, failure, complete_with_install):
    root, one, _ = repo
    current = store.install(root, one)
    write = envsync.write_atomic

    def fail(file, data):
        if file.name == failure or (failure == ".done" and file.suffix == ".done"):
            raise OSError()
        write(file, data)

    with monkeypatch.context() as patch:
        patch.setattr(envsync, "write_atomic", fail)
        with pytest.raises(OSError):
            store.rollback(root, current["activation_id"], current["policy_digest"])
    if complete_with_install:
        before = state(root)
        store.plan(root, one)  # read-only preview must not finish the deactivation
        assert state(root) == before
        assert store.install(root, one)["policy_commit"] == one
    else:
        assert store.rollback(root, current["activation_id"], current["policy_digest"])["policy_commit"] is None


@pytest.mark.parametrize("interruption", ["active.json", "subscription.toml"])
def test_enrollment_interruption_keeps_complete_release(repo, monkeypatch, interruption):
    root, one, two = repo
    store.install(root, one)
    before = store.subscription(root)
    write = envsync.write_atomic

    def append_project(raw):
        return (raw or CONFIG) + b'\n[[project]]\nid="beta"\npath="beta"\nexclude_reason="test"\n'

    def fail(file, data):
        if file.name == interruption:
            raise OSError()
        write(file, data)

    with monkeypatch.context() as patch:
        patch.setattr(envsync, "write_atomic", fail)
        with pytest.raises(OSError):
            store.install(root, two, transform=append_project)
    assert store.subscription(root) == before
    if interruption == "active.json":
        active = store.active(root)
        assert active["policy_commit"] == one
        assert active["subscription_digest"] == store.digest(before)
    else:
        with pytest.raises(store.StoreError, match="RECOVERY_PENDING"):
            store.active(root)
    store.install(root, two, transform=append_project)
    assert store.active(root)["policy_commit"] == two
    assert [p["id"] for p in store.subscription(root)["project"]] == ["sample", "beta"]


def test_withdrawn_and_initial_rollback(repo):
    root, one, two = repo
    current = store.install(root, one)
    store.rollback(root, current["activation_id"], current["policy_digest"])
    with pytest.raises(store.StoreError, match="INACTIVE"):
        store.active(root)
    store.install(root, one)
    config = CONFIG + f'withdrawn=["{one}"]\n'.encode()
    with pytest.raises(store.StoreError, match="WITHDRAWN"):
        store.install(root, one, transform=lambda _: config)
    current = store.install(root, two, transform=lambda _: config)
    with pytest.raises(store.StoreError, match="WITHDRAWN"):
        store.rollback(root, current["activation_id"], current["policy_digest"])


@pytest.mark.parametrize("name,reason", [("subscription.toml", "MISSING_SUBSCRIPTION"),
                                         ("active.json", "MISSING_POINTER")])
def test_missing_state_does_not_reenroll_or_bypass_withdrawal(repo, name, reason):
    root, one, two = repo
    store.install(root, one)
    current = store.install(root, two)
    cfg = store.path(root, "subscription.toml")
    cfg.write_bytes(f'withdrawn=["{two}"]\n'.encode() + cfg.read_bytes())
    with pytest.raises(store.StoreError, match="WITHDRAWN"):
        store.read_release(root, two)
    target = store.rollback_target(root)
    assert target == {k: current[k] for k in ("activation_id", "policy_digest")}
    file = store.path(root, name)
    backup = file.with_suffix(".bak")
    file.rename(backup)
    before = state(root)
    for read in (lambda: store.install(root, two), lambda: store.read_release(root, two),
                 lambda: store.rollback(root, target["activation_id"], target["policy_digest"]),
                 lambda: store.subscription(root)):
        with pytest.raises(store.StoreError, match=reason) as error:
            read()
        assert error.value.code == 4
    assert state(root) == before
    backup.rename(file)
    store.rollback(root, target["activation_id"], target["policy_digest"])
    assert store.active(root)["policy_commit"] == one


def test_review_is_reserved(repo):
    root, _, _ = repo
    config = CONFIG + b'[[project]]\nid="p"\npath="p"\nexclude_reason="test"\nrequired_checks=["review"]\n'
    with pytest.raises(store.StoreError, match="RESERVED_CHECK"):
        store.subscription(root, config)


@pytest.mark.parametrize("bad", ["../escape", "a/../b", "/root", "a\\b", ".git", "a.", "a:b"])
def test_invalid_paths(tmp_path, bad):
    with pytest.raises(store.StoreError):
        store.present(tmp_path / "repo", bad)


def test_single_pointer_failure_and_external_edit(repo, monkeypatch):
    root, one, two = repo
    store.install(root, one)
    write = envsync.write_atomic

    def failed(file, data):
        if file.name == "active.json":
            raise OSError()
        write(file, data)

    with monkeypatch.context() as patch:
        patch.setattr(envsync, "write_atomic", failed)
        with pytest.raises(OSError):
            store.install(root, two)
    assert store.active(root)["policy_commit"] == one
    current = store.install(root, two)
    file = store.path(root, "versions/" + current["policy_digest"] + "/shared/catalog.toml")
    file.write_bytes(b"unmanaged")
    with pytest.raises(store.StoreError):
        store.rollback(root, current["activation_id"], current["policy_digest"])
    assert file.read_bytes() == b"unmanaged"


def test_unsafe_git_mode(repo):
    root, _, two = repo
    g(root, "update-index", "--chmod=+x", "shared/catalog.toml")
    g(root, "commit", "-qm", "executable")
    with pytest.raises(store.StoreError):
        store.lint(root, store.head(root))
    assert store.lint(root, two)["policy_commit"] == two

def test_link_before_install(repo, tmp_path):
    root, one, _ = repo
    outside = tmp_path / "protected"
    outside.mkdir()
    make_link(root / ".envsync", outside)
    with pytest.raises(store.StoreError, match="UNSAFE_PATH"):
        store.install(root, one)
    assert not list(outside.iterdir())


def test_independent_clones(tmp_path):
    """The same reviewed commits reach each clone only after its own activation."""
    origin = tmp_path / "source"
    origin.mkdir()
    g(origin, "init", "-q")
    (origin / "env").mkdir()
    (origin / "env/manifest.toml").write_text('schema=1\nworkspace=".."\n')
    (origin / ".gitignore").write_text("/.envsync/\n")
    for name in store.rules.FILES:
        dest = origin / name
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes((Path(__file__).resolve().parents[1] / name).read_bytes())
    g(origin, "add", ".")
    g(origin, "commit", "-qm", "initial")
    one = store.head(origin)
    two = release(origin, (origin / "shared/catalog.toml").read_bytes() + b"\n# updated\n")
    bundle = tmp_path / "source.bundle"
    g(origin, "bundle", "create", str(bundle), "--all")
    a, b = tmp_path / "a", tmp_path / "b"
    for root in (a, b):
        g(tmp_path, "clone", str(bundle), str(root))
        config = CONFIG + f"""
[[project]]
id="app"
path="{root.name}"
language="{root.name}"
cases=["A"]
routes=[{{entry="direct",role="implementer",client="cli"}}]
""".encode()
        store.install(root, one, transform=lambda _: config)
    before = state(b)
    store.install(a, two)
    assert state(b) == before
    assert store.active(b)["policy_commit"] == one
    current = store.install(b, two)
    assert store.active(a)["policy_digest"] == current["policy_digest"]
    for root in (a, b):
        project = store.subscription(root)["project"][0]
        assert project["language"] == root.name
        assert not g(root, "status", "--porcelain")
    local = store.path(b, "subscription.toml")
    local.write_bytes(f'withdrawn=["{two}"]\n'.encode() + local.read_bytes())
    with pytest.raises(store.StoreError, match="WITHDRAWN"):
        store.active(b)
    store.rollback(b, current["activation_id"], current["policy_digest"])
    assert store.active(b)["policy_commit"] == one
    assert store.active(a)["policy_commit"] == two
