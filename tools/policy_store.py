"""One-way local policy installation. Only the final active pointer is mutable release state."""
from contextlib import contextmanager
from datetime import date
import shutil
import json
import os
from pathlib import PureWindowsPath
import re
import subprocess
import tomllib

import envsync as es
import policy_rules as rules


class StoreError(ValueError):
    def __init__(self, reason, code=2):
        self.code = code
        super().__init__(reason)


def _require(ok, reason="INVALID_SUBSCRIPTION", code=2):
    if not ok:
        raise StoreError(reason, code)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return es.sha(_json(value))


def _oid(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", value)


def _reserved(part):
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def _relative(name):
    _require(isinstance(name, str) and "\\" not in name and ":" not in name and "\x00" not in name
             and all(part and not part.endswith((".", " ")) and not _reserved(part)
                     and part.lower() != ".git" for part in name.split("/")), "UNSAFE_PATH")


def _safe(root, name):
    _relative(name)
    _require(not es.is_reparse(root), "UNSAFE_PATH")
    target = root
    for part in name.split("/"):
        target /= part
        _require(not es.is_reparse(target), "UNSAFE_PATH")
    if target.is_file():
        _require(target.stat().st_nlink == 1, "UNSAFE_PATH")
    return target


def path(root, name):
    return _safe(root, ".envsync/policy/" + name)


def present(root, relative_path):
    return _safe(root.parent, relative_path).is_dir()


@contextmanager
def lock(root):
    with es.file_lock(_safe(root, ".envsync/lock"), 0) as acquired:
        _require(acquired, "LOCKED", 4)
        yield


def _git(root, *args):
    # Disable replacement objects and lazy fetch. Never consult configured remotes.
    env = {k: v for k, v in os.environ.items() if k not in
           ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1", GIT_ALLOW_PROTOCOL="")
    _require(not es.is_reparse(root) and (root / ".git").exists()
             and not es.is_reparse(root / ".git"), "INVALID_SOURCE")
    p = subprocess.run(["git", "-C", str(root), *args], env=env, capture_output=True)
    _require(p.returncode == 0, "INVALID_SOURCE")
    return p.stdout


def head(root):
    return _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()


def _source(root, commit):
    _require(_oid(commit) and _git(root, "cat-file", "-t", commit) == b"commit\n", "INVALID_COMMIT")
    files = {}
    for row in _git(root, "ls-tree", "-z", commit, "--", *rules.FILES).split(b"\0"):
        if row:
            info, name = row.split(b"\t", 1)
            mode, kind, oid = info.split()
            _require(mode == b"100644" and kind == b"blob", "INVALID_FILE")
            files[name.decode()] = _git(root, "cat-file", "blob", oid.decode())
    _require(files.keys() == set(rules.FILES), "MISSING_FILE")
    return files


def _load(root, files):
    local = _safe(root, "local.toml")
    private = tomllib.loads(local.read_text("utf-8")).get("private", {}) if local.exists() else {}
    _require(isinstance(private, dict) and all(isinstance(v, str) for v in private.values()), "INVALID_PRIVATE")
    return rules.load(files, private=[v for v in private.values() if v])


def _fingerprint(files):
    return digest({name: es.sha(data) for name, data in files.items()})


def read_release(root, commit):
    _require(not _pending(root, _current(root)), "RECOVERY_PENDING", 4)
    _require(commit not in subscription(root).get("withdrawn", []), "WITHDRAWN", 1)
    files = _source(root, commit)
    return dict(policy_commit=commit, policy_digest=_fingerprint(files), catalog=_load(root, files))


def lint(root, commit):
    files = _source(root, commit)
    _load(root, files)
    return dict(policy_commit=commit, policy_digest=_fingerprint(files))


def _mapping_list(values):
    _require(isinstance(values, list) and all(isinstance(v, dict) for v in values))
    return values


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[\w][\w.-]*", value)


def _strings(values):
    _require(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)
             and len(values) == len(set(values)))
    return values


def _unique_paths(root, names):
    seen = set()
    for name in names:
        folder = _safe(root.parent, name)
        key = es.norm(folder)
        if folder.exists():
            _require(folder.is_dir(), "UNSAFE_PATH")
            info = folder.stat()
            key = info.st_dev, info.st_ino
        _require(key not in seen, "DUPLICATE_TARGET")
        seen.add(key)
    return names


def inventory(root):
    manifest = tomllib.loads(_safe(root, "env/manifest.toml").read_text("utf-8"))
    _require(manifest.get("schema") == 1 and manifest.get("workspace", "..") == "..", "INVALID_MANIFEST")
    return _unique_paths(root, [root.name, *(r.get("path") for r in _mapping_list(manifest.get("repo", [])))])


def _validate_project(p):
    _require(p.keys() <= {"id", "path", "cases", "required_checks", "allow_na", "enforce", "constraints",
                          "review_required", "case_sensitive", "reviewers", "language", "timezone",
                          "exclude_reason", "routes", "exceptions"})
    _require(_identifier(p.get("id")))
    _require(set(_strings(p.get("cases", []))) <= rules.CASES.keys())
    required = _strings(p.get("required_checks", []))
    _require("review" not in required, "RESERVED_CHECK")
    _require(set(_strings(p.get("allow_na", []))) <= set(required))
    _require(set(_strings(p.get("enforce", []))) <= set(rules.CHECKS))
    _strings(p.get("constraints", []))
    for key in ("review_required", "case_sensitive"):
        _require(isinstance(p.get(key, False), bool))
    _require(type(p.get("reviewers", 0)) is int and p.get("reviewers", 0) >= 0)
    for key in ("language", "timezone", "exclude_reason"):
        _require(key not in p or isinstance(p[key], str) and p[key].strip())
    routes = set()
    for r in _mapping_list(p.get("routes", [])):
        _require(set(r) == {"role", "entry", "client"} and all(_identifier(v) for v in r.values()))
        _require(r["role"] in rules.ROLES)
        key = r["role"], r["entry"], r["client"]
        _require(key not in routes, "DUPLICATE_ROUTE")
        routes.add(key)
    _require(routes or "exclude_reason" in p)
    for exc in _mapping_list(p.get("exceptions", [])):
        _require(set(exc) == {"rule_id", "target", "reason", "ref", "expires", "key", "value"}
                 and all(isinstance(v, str) and v.strip() for v in exc.values())
                 and exc["target"] == p["id"] and exc["key"] in ("language", "timezone"))
        date.fromisoformat(exc["expires"])


def _default_subscription(root):
    name = json.dumps(root.name, ensure_ascii=False)
    return (f'schema=1\nworkspace_id="local"\nsource_id="local"\nupdate="pinned"\n'
            f'\n[[project]]\nid={name}\npath={name}\nrequired_checks=[]\ncases=[]\n'
            'routes=[{entry="direct", client="cli", role="implementer"}]\n').encode()


def subscription(root, raw=None):
    if raw is None:
        raw = _subscription_bytes(root, _current(root))
    if raw is None:
        raw = _default_subscription(root)
    cfg = tomllib.loads(raw.decode("utf-8"))
    _require(cfg.keys() <= {"schema", "workspace_id", "source_id", "update", "withdrawn", "project"})
    _require(type(cfg.get("schema")) is int and cfg["schema"] == 1
             and cfg.get("update") == "pinned" and _identifier(cfg.get("workspace_id")))
    _require(cfg.get("source_id") == "local", "INVALID_SOURCE")
    _require(all(_oid(c) for c in _strings(cfg.get("withdrawn", []))))
    projects = _mapping_list(cfg.setdefault("project", []))
    for p in projects:
        _validate_project(p)
    _unique_paths(root, [p.get("path") for p in projects])
    _strings([p["id"] for p in projects])
    return cfg


def _record(root, activation_id):
    _require(_oid(activation_id), "DAMAGED_HISTORY", 4)
    data = path(root, f"history/{activation_id}.json").read_bytes()
    _require(es.sha(data) == activation_id, "DAMAGED_HISTORY", 4)
    return json.loads(data)


def _current(root, *, resume_first=False):
    pointer = es.read_bytes(path(root, "active.json"))
    if pointer is None:
        # A completed rollback to inactive also has a pointer. Never infer the
        # previous activation from file timestamps or select an orphan record.
        try:
            history = path(root, "history")
            entries = [item for item in history.iterdir() if item.suffix in (".json", ".done")]
        except FileNotFoundError:
            return {}
        # Only a single prepared first enrollment with no completion marker and
        # matching subscription digest can be resumed. Never present this as an active release.
        if len(entries) == 1 and entries[0].suffix == ".json" and resume_first:
            first = _record(root, entries[0].stem)
            subscription_digest = es.sha(es.read_bytes(path(root, "subscription.toml")))
            if (first.get("initial_plan_id") and first["previous"] is None
                    and subscription_digest in (first.get("subscription_before"), first.get("subscription_after"))):
                return {"prepared": first}
        _require(not entries, "MISSING_POINTER", 4)
        return {}
    activation_id = es.sha(pointer)
    current = dict(_record(root, activation_id), activation_id=activation_id)
    # A rollback to inactive has no release pointer to restore. If its pointer
    # switched but its completion marker did not, validate and finish it here.
    if current.get("policy_commit") is None and _pending(root, current):
        raw = es.read_bytes(path(root, "subscription.toml"))
        _require(raw is not None and es.sha(raw) == current["subscription_after"]
                 and current["subscription_before"] == current["subscription_after"],
                 "RECOVERY_PENDING", 4)
    return current


def _pending_deactivation(root, current):
    # Read-only: the pointer switched to inactive but its completion marker is missing.
    if current.get("policy_commit") is None and _pending(root, current):
        raw = es.read_bytes(path(root, "subscription.toml"))
        _require(raw is not None and es.sha(raw) == current["subscription_after"]
                 and current["subscription_before"] == current["subscription_after"],
                 "RECOVERY_PENDING", 4)
        return True
    return False


def _finish_pending_deactivation(root, current):
    # Only called under the lock by state-changing operations.
    if _pending_deactivation(root, current):
        _preserve(path(root, f"history/{current['activation_id']}.done"), current["subscription_after"].encode())


def _snapshot(root, fingerprint):
    files = {name: path(root, f"versions/{fingerprint}/{name}").read_bytes() for name in rules.FILES}
    _require(_fingerprint(files) == fingerprint, "MODIFIED_SNAPSHOT", 1)
    return _load(root, files)


def _pending(root, current):
    if "subscription_after" not in current:
        return False
    marker = path(root, f"history/{current['activation_id']}.done")
    saved = es.read_bytes(marker)
    _require(saved in (None, current["subscription_after"].encode()), "DAMAGED_HISTORY", 4)
    return saved is None


def _subscription_bytes(root, current):
    raw = es.read_bytes(path(root, "subscription.toml"))
    if raw is None and current:
        # Only an interrupted first enrollment can legitimately have no configuration.
        _require(_pending(root, current) and current["subscription_before"] is None
                 and current["previous"] is None, "MISSING_SUBSCRIPTION", 4)
    return raw


def rollback_target(root):
    """Return only rollback arguments, even when the current release is withdrawn."""
    current = _current(root)
    _require(current.get("policy_commit"), "INACTIVE", 3)
    _require(not _pending(root, current), "RECOVERY_PENDING", 4)
    _subscription_bytes(root, current)
    return {k: current[k] for k in ("activation_id", "policy_digest")}


def active(root):
    current = _current(root)
    _require(current.get("policy_commit"), "INACTIVE", 3)
    _require(not _pending(root, current), "RECOVERY_PENDING", 4)
    _require(current["policy_commit"] not in subscription(root).get("withdrawn", []), "WITHDRAWN", 1)
    current["catalog"] = _snapshot(root, current["policy_digest"])
    return current


def _selections(catalog, cfg):
    selected = {}
    for project in cfg["project"]:
        if "exclude_reason" not in project:
            selected[project["id"]] = []
            for route in project["routes"]:
                brief = rules.brief(catalog, project, route)
                _require(brief["code"] in (0, 3), "CONFLICT", 1)
                selected[project["id"]].append(digest(brief))
    return selected


def _plan_details(source_catalog, source_cfg):
    details = {}
    if source_catalog is None:
        return details
    for project in source_cfg["project"]:
        if "exclude_reason" in project:
            continue
        details[project["id"]] = []
        for route in project["routes"]:
            brief = rules.brief(source_catalog, project, route)
            selected_ids = set(brief.get("rule_ids", []))
            details[project["id"]].append(dict(
                path=project["path"],
                case_sensitive=project.get("case_sensitive", os.name != "nt"),
                route=route,
                delivery_route=dict(project=project["id"], **route),
                verification=dict(review_required=project.get("review_required", False),
                                  required_checks=sorted(project.get("required_checks", [])),
                                  allow_na=sorted(project.get("allow_na", [])),
                                  enforce=sorted(project.get("enforce", []))),
                check_settings={check: sorted({row["mode"] for row in source_catalog.get("rules", [])
                                               if row.get("id") in selected_ids and row.get("check") == check})
                                for check in sorted({row.get("check") for row in source_catalog.get("rules", [])
                                                     if row.get("id") in selected_ids and row.get("check")})},
                settings=brief.get("settings", {}),
                brief_digest=digest(brief),
                checks=sorted(({row.get("check") for row in source_catalog.get("rules", [])
                                if row.get("id") in selected_ids and row.get("check")}
                              | set(project.get("required_checks", [])))),
                conflicts=brief.get("reasons", [])))
    return details


def _prepare(root, commit, transform):
    previous = _current(root, resume_first=True)
    prepared = previous.pop("prepared", None)
    raw = _subscription_bytes(root, previous)
    proposed = transform(raw) if transform else (_default_subscription(root) if raw is None else raw)
    recovering = _pending(root, previous) and not _pending_deactivation(root, previous)
    if recovering:
        _require(commit == previous["policy_commit"] and es.sha(proposed) == previous["subscription_after"]
                 and es.sha(raw) in (previous["subscription_before"], previous["subscription_after"]),
                 "RECOVERY_PENDING", 4)
    cfg = subscription(root, proposed)
    _require(commit not in cfg.get("withdrawn", []), "WITHDRAWN", 1)
    targets = inventory(root)
    targets.extend(p["path"] for p in cfg["project"] if p["path"] not in targets)
    _unique_paths(root, targets)
    files = _source(root, commit)
    catalog = _load(root, files)
    if previous.get("policy_commit"):
        _snapshot(root, previous["policy_digest"])
    candidate = dict(policy_commit=commit, policy_digest=_fingerprint(files), subscription_digest=digest(cfg))
    changed = ["active"] if any(previous.get(k) != v for k, v in candidate.items()) else []
    if proposed != raw:
        changed.append("subscription")
    if recovering:
        _require(not any(previous[k] != v for k, v in candidate.items()), "RECOVERY_PENDING", 4)
        changed.append("recovery")
    selection = _selections(catalog, cfg)
    previous_catalog = (_snapshot(root, previous["policy_digest"])
                        if previous.get("policy_digest") else None)
    previous_details = previous.get("selections")
    if previous_details is None:
        previous_details = _plan_details(previous_catalog, subscription(root, raw)) if previous_catalog else {}
    all_proposed_details = _plan_details(catalog, cfg)
    proposed_details = all_proposed_details
    changed_projects = {key for key in set(selection) | set(previous_details)
                        if previous_details.get(key) != proposed_details.get(key)}
    if previous.get("policy_commit") and previous["policy_commit"] != commit:
        changed_projects = set(selection) | set(previous_details)
    previous_details = {key: value for key, value in previous_details.items() if key in changed_projects}
    proposed_details = {key: value for key, value in proposed_details.items() if key in changed_projects}
    identity = dict(candidate, api=rules.API, previous=previous.get("activation_id"), selected=selection,
                    manifest=es.sha(_safe(root, "env/manifest.toml").read_bytes()),
                    targets=[(t, present(root, t)) for t in targets], before=es.sha(raw), after=es.sha(proposed))
    preview = dict(candidate, changed=changed, plan_id=digest(identity), activation_id=identity["previous"],
                   previous_commit=previous.get("policy_commit"), projects=list(selection),
                   previous_selections=previous_details, proposed_selections=proposed_details,
                   _activation_selections=all_proposed_details,
                    affected_checks=sorted({check for details in (previous_details, proposed_details)
                                           for rows in details.values() for row in rows
                                           for check in row["checks"] if check != "none"}),
                   conflict_reasons=sorted({reason for rows in proposed_details.values() for row in rows
                                            for reason in row["conflicts"]}))
    if prepared:
        _require(prepared["initial_plan_id"] == preview["plan_id"], "RECOVERY_PENDING", 4)
    return preview, files, raw, proposed


def plan(root, commit, transform=None):
    return {key: value for key, value in _prepare(root, commit, transform)[0].items()
            if not key.startswith("_")}


def _preserve(file, data):
    existing = es.read_bytes(file)
    if existing is None:
        es.write_atomic(file, data)
    else:
        _require(existing == data, "EXTERNAL_EDIT", 1)


def _finish_enrollment(root, activation_id, raw, proposed):
    config = path(root, "subscription.toml")
    _require(es.read_bytes(config) == raw and _current(root).get("activation_id") == activation_id,
             "STALE_PLAN", 1)
    if proposed != raw:
        es.write_atomic(config, proposed)
    _preserve(path(root, f"history/{activation_id}.done"), es.sha(proposed).encode())


def _activate(root, result, raw, proposed):
    # Until the pointer switches, both the old release and its editable subscription stay usable.
    record = {key: result[key] for key in ("policy_commit", "policy_digest", "subscription_digest")}
    record.update(previous=result.get("previous_activation_id", result["activation_id"]), activated_at=es.utc_stamp())
    record.update(subscription_before=es.sha(raw), subscription_after=es.sha(proposed))
    record["selections"] = result.get("_activation_selections", {})
    if record["previous"] is None and result.get("plan_id"):
        record["initial_plan_id"] = result["plan_id"]
        record.setdefault("subscription_before", es.sha(raw))
    config = path(root, "subscription.toml")
    current = _current(root, resume_first=True)
    _require(es.read_bytes(config) == raw and current.get("activation_id") == result["activation_id"],
             "STALE_PLAN", 1)
    if "prepared" in current:
        record["activated_at"] = current["prepared"]["activated_at"]
        _require(record == current["prepared"], "RECOVERY_PENDING", 4)
    encoded = _json(record)
    activation_id = es.sha(encoded)
    _preserve(path(root, f"history/{activation_id}.json"), encoded)
    es.write_atomic(path(root, "active.json"), encoded)
    _finish_enrollment(root, activation_id, raw, proposed)
    return dict((key, value) for key, value in result.items() if not key.startswith("_")) | {
        "activation_id": activation_id, "activated_at": record["activated_at"]}


def apply(root, commit, plan_id, transform=None):
    with lock(root):
        current = _current(root, resume_first=True)
        result, files, raw, proposed = _prepare(root, commit, transform)
        _require(plan_id == result["plan_id"], "STALE_PLAN", 1)
        if "prepared" not in current:
            _finish_pending_deactivation(root, current)
        if not result["changed"]:
            return {key: value for key, value in result.items() if not key.startswith("_")}
        if "recovery" in result["changed"]:
            _finish_enrollment(root, result["activation_id"], raw, proposed)
            return result
        fingerprint = result["policy_digest"]
        for name, data in files.items():
            _preserve(path(root, f"versions/{fingerprint}/{name}"), data)
        _snapshot(root, fingerprint)
        return _activate(root, result, raw, proposed)


def install(root, commit, transform=None):
    reviewed = plan(root, commit, transform)
    return apply(root, commit, reviewed["plan_id"], transform)


def uninstall(root, apply=False):
    """Remove the policy store; remove .envsync and its lock too when no other envsync state remains."""
    root = root.absolute()
    envdir, policy = _safe(root, ".envsync"), _safe(root, ".envsync/policy")
    result = dict(operation="uninstall", applied=apply, remove=[], kept=[])
    if not envdir.exists():
        return result
    with lock(root):
        if policy.exists():
            for item in [policy, *policy.rglob("*")]:     # links and junctions fail closed before any removal
                _safe(root, item.relative_to(root).as_posix())
            result["remove"].append(".envsync/policy")
            if apply:
                shutil.rmtree(policy)
    lock_path = _safe(root, ".envsync/lock")
    shared = [p for p in envdir.iterdir() if p.name not in ("lock", "policy")]
    leftover = [".envsync/lock"] * lock_path.exists() + [".envsync"]
    result["kept" if shared else "remove"].extend(leftover)
    if apply and not shared:
        lock_path.unlink(missing_ok=True)
        envdir.rmdir()
    return result


def rollback(root, activation_id, expected_digest):
    with lock(root):
        current = _current(root)
        _finish_pending_deactivation(root, current)
        _require(not _pending(root, current), "RECOVERY_PENDING", 4)
        _require(current.get("activation_id") == activation_id and current.get("policy_digest") == expected_digest,
                 "STALE_ACTIVATION", 1)
        _snapshot(root, expected_digest)
        previous = _record(root, current["previous"]) if current["previous"] else {}
        while (previous.get("policy_commit") == current.get("policy_commit")
               and previous.get("policy_digest") == current.get("policy_digest") and previous.get("previous")):
            previous = _record(root, previous["previous"])
        if (previous.get("policy_commit") == current.get("policy_commit")
                and previous.get("policy_digest") == current.get("policy_digest")):
            previous = {}
        raw = _subscription_bytes(root, current)
        cfg = subscription(root, raw)
        commit = previous.get("policy_commit")
        if commit:
            _require(commit not in cfg.get("withdrawn", []), "WITHDRAWN", 1)
            _selections(_snapshot(root, previous["policy_digest"]), cfg)
            selections = _plan_details(_snapshot(root, previous["policy_digest"]), cfg)
        else:
            selections = {}
        result = dict(policy_commit=commit, policy_digest=previous.get("policy_digest"),
                      subscription_digest=digest(cfg), changed=["active"], activation_id=activation_id,
                      previous_activation_id=previous.get("previous"), _activation_selections=selections)
        return _activate(root, result, raw, raw)
