"""Task routing and offline observations. Raw task inputs and run records stay with the caller."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re

import envsync
import policy_rules as rules
import policy_store as store

BRIEF_VERSION = 2  # Exact final-input binding is required to verify observations of this format.


def version(active):
    return {k: active[k] for k in ("policy_commit", "policy_digest")}


def _select(root, config, args):
    projects = config["project"]
    if args.project:
        projects = [p for p in projects if p["id"] == args.project]
    elif len(projects) != 1:
        cwd = Path.cwd()
        projects = [p for p in projects if cwd.is_relative_to(root.parent / p["path"])]
    if len(projects) != 1:
        raise store.StoreError("PROJECT_REQUIRED" if projects else "UNENROLLED", 3)
    project = projects[0]
    if project.get("exclude_reason"):
        raise store.StoreError("EXCLUDED", 3)
    if not store.present(root, project["path"]):
        raise store.StoreError("MISSING", 3)
    routes = [r for r in project["routes"] if not args.route or r == args.route]
    if len(routes) != 1:
        raise store.StoreError("ROUTE_REQUIRED" if routes else "UNKNOWN_ROUTE", 3)
    return project, routes[0]


def _render(active, project, route, cases, event, budget=None, known=None):
    if budget is not None and budget < 0:
        raise ValueError("INVALID_BUDGET")
    brief = rules.brief(active["catalog"], project, route, cases, event)
    mode = "source" if active.get("stateless") else "installed"
    identity = dict(project)
    if active.get("rehearsal"):
        identity.update(id="synthetic-project", path="workspace-env")
    stamp = store.digest([BRIEF_VERSION, mode, version(active), identity, route, event, brief["brief_digest"]])
    header = f'[policy {mode} {active["policy_commit"]} {stamp}]'
    if known == stamp:
        brief = rules.compact(brief)
    else:
        header += "\nRules: " + ", ".join(brief["rule_ids"])
    text = header + "\n" + brief["text"]
    size = len(text.encode())
    if budget is not None and size > budget:
        brief = dict(brief, result="INCOMPLETE", code=1 if brief["code"] == 1 else 3,
                     reasons=brief["reasons"] + ["OVER_BUDGET"])
    return dict(brief, text=text, byte_count=size, brief_digest=stamp)


def _unique(items):
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("DUPLICATE_KEY")
    return result


def _read(path):
    if not path.is_file() or envsync.is_reparse(path):
        raise ValueError("INVALID_FILE")
    return path.read_bytes()


def _object(path):
    data = json.loads(_read(path).decode("utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise ValueError("INVALID_INPUT")
    return data


def task(root, args, *, active=None, config=None):
    if active is None:
        config = store.subscription(root)
        active = store.active(root)
        if active["subscription_digest"] != store.digest(config):
            raise store.StoreError("STALE_SUBSCRIPTION", 1)
    project, route = _select(root, config, args)
    target = dict(project=project["id"], **route)
    base = dict(version(active), target=target, stateless=active.get("stateless", False))
    cases = args.case or []
    if args.operation == "brief":
        return base | _render(active, project, route, cases, args.event,
                              args.budget, args.known_brief_digest)
    if args.operation == "check":
        return base | rules.check(active["catalog"], project, args.event, _object(args.evidence),
                                  _object(args.records) if args.records else {}, route=route, cases=cases)

    brief = _render(active, project, route, cases, args.event)
    stamp = brief["brief_digest"]
    checked = {k: brief[k] for k in ("code", "result", "reasons")} if brief["code"] else {}
    candidate = input_digest = evidence_digest = None
    delivered = False
    try:
        if not checked:
            raw = _read(args.input)
            input_digest = envsync.sha(raw)
            final = raw.decode("utf-8-sig").replace("\r\n", "\n")
            delivered = brief["text"] in final and final.count("[policy ") == 1
            if not delivered:
                reason = "MIXED_VERSION" if "[policy " in final else "NOT_DELIVERED"
                checked = dict(result="FAIL", code=1, reasons=[reason])
            elif args.records and not args.evidence:
                checked = dict(result="ERROR", code=2, reasons=["EVIDENCE_REQUIRED"])
            elif args.evidence:
                evidence = _object(args.evidence)
                records = _object(args.records) if args.records else {}
                evidence_digest = store.digest([evidence, records])
                contract = evidence.get("contract")
                if not isinstance(contract, dict) or contract.get("brief_digest") != stamp:
                    checked = dict(result="FAIL", code=1, reasons=["BRIEF_MISMATCH"])
                elif contract.get("input_digest") != input_digest:
                    checked = dict(result="FAIL", code=1, reasons=["INPUT_MISMATCH"])
                else:
                    candidate = store.digest(contract.get("candidate"))
                    checked = rules.check(active["catalog"], project, "finish", evidence, records,
                                          route=route, cases=cases)
                    if checked["result"] != "PASS":
                        checked["code"] = 1 if checked["result"] == "FAIL" else 3
    except (ValueError, RecursionError):
        checked = dict(result="ERROR", code=2, reasons=["INVALID_INPUT"])
    except OSError:
        checked = dict(result="ERROR", code=4, reasons=["IO_ERROR"])

    verified_retrospective = checked.get("result") == "PASS" and checked.get("retrospective", False)
    verified = checked.get("result") == "PASS" and not verified_retrospective
    if verified_retrospective:
        checked["reasons"] = list(dict.fromkeys(checked.get("reasons", []) + ["RETROSPECTIVE_EVIDENCE"]))
    record = dict(base, evidence_schema=2, brief_digest=stamp, event=args.event, cases=cases, rule_ids=brief["rule_ids"],
                  delivered=delivered, verified=verified, verified_retrospective=verified_retrospective,
                  candidate_digest=candidate,
                  input_digest=input_digest, evidence_digest=evidence_digest,
                  reasons=checked.get("reasons", []), code=checked.get("code", 0))
    history = _history(root)
    changed = []
    previous = next((r for r in reversed(history) if r["target"] == target), {})
    if record != {k: v for k, v in previous.items() if k != "observed_at"}:
        record["observed_at"] = datetime.now(timezone.utc).isoformat()
        history.append(record)
        state = dict(schema=1, records=history, digest=store.digest(history))
        envsync.write_atomic(store.path(root, "observations.json"), json.dumps(state, sort_keys=True).encode())
        changed.append("observations")
    return dict(base, brief_digest=stamp, input_digest=input_digest, delivered=delivered, verified=verified,
                verified_retrospective=verified_retrospective, changed=changed,
                result="DELIVERED") | checked


def _history(root):
    file = store.path(root, "observations.json")
    if not file.exists():
        return []
    try:
        state = _object(file)
        history = state["records"]
        if state["schema"] == 1 and isinstance(history, list) and store.digest(history) == state["digest"]:
            return history
    except (KeyError, ValueError):
        pass
    raise store.StoreError("INVALID_HISTORY", 4)


def status(root, commit):
    if commit is not None and not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError("INVALID_COMMIT")
    config = store.subscription(root)
    projects = config["project"]
    reasons = set()
    failure = False
    try:
        active = store.active(root)
    except store.StoreError as error:
        if str(error) not in ("INACTIVE", "WITHDRAWN"):
            raise
        active = None
        reasons.add(str(error))
        failure = error.code == 1
    if active and commit and active["policy_commit"] != commit:
        reasons.add("VERSION_MISMATCH")
    if active and active["subscription_digest"] != store.digest(config):
        reasons.add("STALE_SUBSCRIPTION")
        failure = True
    current = not reasons
    history = {store.digest(r["target"]): r for r in _history(root)}
    inventory = set(store.inventory(root)) - {p["path"] for p in projects}
    rows, excluded = [], []
    for path in sorted(inventory):
        rows.append(dict(path=path, state="UNENROLLED" if store.present(root, path) else "MISSING"))
        reasons.add(rows[-1]["state"])
    counts = dict(targets=0, installed=0, delivered=0, verified=0, verified_retrospective=0)
    for project in projects:
        if project.get("exclude_reason"):
            excluded.append(dict(project=project["id"], reason=project["exclude_reason"]))
            continue
        exists = store.present(root, project["path"])
        verified = []
        retrospective = []
        for route in project["routes"]:
            target = dict(project=project["id"], **route)
            row = dict(target=target, state="MISSING" if not exists else "NOT_INSTALLED")
            rows.append(row)
            counts["targets"] += 1
            if not exists or not current:
                reasons.add(row["state"])
                continue
            counts["installed"] += 1
            record = history.get(store.digest(target))
            if not record:
                row["state"] = "NOT_OBSERVED"
                reasons.add(row["state"])
                continue
            brief = _render(active, project, route, record["cases"], record["event"])
            if record["brief_digest"] != brief["brief_digest"]:
                row["state"] = "MIXED_VERSION"
                reasons.add(row["state"])
                failure = True
                continue
            row["observed_at"] = record["observed_at"]
            row["brief_digest"] = record["brief_digest"]
            reasons.update(record.get("reasons", []))
            if brief["code"]:
                row["state"] = brief["result"]
                reasons.update(brief["reasons"])
                failure |= brief["code"] == 1
                continue
            failure |= record.get("code") == 1
            counts["delivered"] += record["delivered"]
            row["state"] = "DELIVERED" if record["delivered"] else "NOT_DELIVERED"
            if record.get("evidence_schema") != 2 and record.get("verified"):
                row["reasons"] = sorted(set(row.get("reasons", [])) | {"ASSOCIATION_UNKNOWN"})
                reasons.add("ASSOCIATION_UNKNOWN")
                reasons.add("UNVERIFIED")
            elif record.get("verified_retrospective") and record["delivered"]:
                retrospective.append((row, record["candidate_digest"]))
            elif record["verified"] and record["delivered"]:
                verified.append((row, record["candidate_digest"]))
            else:
                reasons.add("UNVERIFIED")
        if len({candidate for _, candidate in verified + retrospective}) > 1:
            failure = True
            reasons.add("CANDIDATE_MISMATCH")
        else:
            for row, _ in verified:
                row["state"] = "VERIFIED"
                counts["verified"] += 1
            for row, _ in retrospective:
                row["state"] = "VERIFIED_RETROSPECTIVE"
                row["reasons"] = sorted(set(row.get("reasons", [])) | {"RETROSPECTIVE_EVIDENCE"})
                counts["verified_retrospective"] += 1
    if not counts["targets"]:
        reasons.add("NO_TARGETS")
    complete = not inventory and counts["targets"] > 0 and counts["targets"] == counts["verified"]
    result = dict(counts=counts, routes=rows, excluded=excluded, denominator_known=not inventory,
                  remote_latest="UNKNOWN", target_commit=commit or (active and active["policy_commit"]),
                  code=1 if failure else 0 if complete else 3, reasons=sorted(reasons),
                  result="FAIL" if failure else "PASS" if complete else "INCOMPLETE")
    if active:
        result.update(version(active), activation_id=active["activation_id"], activated_at=active.get("activated_at"))
    elif "WITHDRAWN" in reasons:
        result.update(store.rollback_target(root))
    return result
