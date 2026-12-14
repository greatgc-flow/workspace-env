"""Pure selection and evidence checks for reviewed policy data. No execution or file lookup."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from datetime import date, datetime, timezone
from itertools import combinations, product

import envsync

API = 1
CATALOG, LESSONS, DOCUMENT = FILES = (
    "shared/catalog.toml", "shared/lessons.toml", "docs/working-instructions.md"
)
EVENT_CHECK = dict(finish="status-evidence", assign="write-overlap", handoff="handoff",
                   cleanup="cleanup", plan="phase", regression="regression")
CHECKS = tuple(EVENT_CHECK.values())
EVENTS = {"start", "reply", *EVENT_CHECK}
ROLES = {"lead", "reviewer", "implementer", "ci"}
CASES = {"common": "COMMON", "A": "CASE A", "B": "CASE B", "C": "CASE C"}
FINAL = "FINAL SELF-CHECK"


def _require(ok, code="INVALID_INPUT"):
    if not ok:
        raise ValueError(code)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _ids(values):
    return (isinstance(values, list) and all(_text(v) for v in values)
            and len(set(values)) == len(values))


def _rows(text, kind, fields):
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise ValueError("INVALID_TOML") from None
    _require(type(doc.get("schema")) is int and doc["schema"] == 1, "UNSUPPORTED_SCHEMA")
    _require(type(doc.get("runner_api")) is int and doc["runner_api"] == API, "UNSUPPORTED_API")
    _require(set(doc) == {"schema", "runner_api", kind} and isinstance(doc[kind], list), "INVALID_SCHEMA")
    keyed = {}
    for row in doc[kind]:
        required = set(fields.split()) | {"id", "state", "revision"}
        optional = {"hint"} if kind == "rule" else set()
        _require(isinstance(row, dict) and required <= row.keys() <= required | optional, "INVALID_FIELDS")
        for name, value in row.items():
            if name == "revision":
                _require(type(value) is int and value > 0, "INVALID_REVISION")
            elif name in ("roles", "cases", "supersedes", "covers"):
                _require(_ids(value), "INVALID_LIST")
            else:
                _require(_text(value), "INVALID_TEXT")
        key = row["id"]
        _require(re.fullmatch("[a-z0-9-]+", key), "INVALID_ID")
        _require(key not in keyed, "DUPLICATE_ID")
        _require(row["state"] in {"active", "retired"}, "INVALID_STATE")
        keyed[key] = row
    return keyed


def _sections(text):
    sections = {}
    for block in re.split(r"(?m)^## ", text)[1:]:
        header, _, body = block.partition("\n")
        name = header.split(" — ")[0].strip()
        _require(name not in sections and body.strip(), "INVALID_SECTION")
        sections[name] = "## " + block.strip()
    _require({FINAL, *CASES.values()} <= sections.keys(), "MISSING_SECTION")
    return sections


def load(files, private=()):
    """Validate a pinned, allowlisted bundle. Never echo rejected text in diagnostics."""
    _require(set(files) == set(FILES), "INVALID_FILES")
    try:
        texts = {path: raw.decode("utf-8") for path, raw in files.items()}
    except UnicodeDecodeError:
        raise ValueError("INVALID_ENCODING") from None
    markers = tuple(v.casefold() for v in private if v)

    def scan(path, body):
        folded = body.casefold()
        if envsync.scan_text(body, path) or any(marker in folded for marker in markers):
            raise ValueError("PRIVATE_CONTENT")

    for path, body in texts.items():
        scan(path, body)
    sections = _sections(texts[DOCUMENT].replace("\n", "\n"))
    rules = _rows(texts[CATALOG], "rule",
                  "source document section roles cases event check mode supersedes covers")
    lessons = _rows(texts[LESSONS], "lesson",
                    "rule_id trigger symptom cause correction counterexample check_ref review_when")
    # TOML escapes can hide sensitive strings in otherwise clean source bytes.
    for path, rows in ((CATALOG, rules), (LESSONS, lessons)):
        for row in rows.values():
            for value in row.values():
                if isinstance(value, str):
                    scan(path, value)
                elif isinstance(value, list):
                    for item in value:
                        scan(path, item)
    edges = {}
    for key, row in rules.items():
        _require(re.fullmatch(r"owner:[1-9][0-9]*", row["source"]), "UNKNOWN_SOURCE")
        _require(row["document"] == DOCUMENT, "UNKNOWN_DOCUMENT")
        _require(row["roles"] and set(row["roles"]) <= ROLES, "UNKNOWN_ROLE")
        _require(row["cases"] and set(row["cases"]) <= CASES.keys(), "UNKNOWN_CASE")
        _require(row["section"] in {CASES[c] for c in row["cases"]}, "UNKNOWN_SECTION")
        _require(row["event"] in EVENTS and row["mode"] in ("report", "required"), "INVALID_RULE")
        _require(row["check"] in ("none", EVENT_CHECK.get(row["event"])), "UNKNOWN_CHECK")
        edges[key] = set(row["supersedes"])
        _require(edges[key] <= rules.keys(), "UNKNOWN_REFERENCE")
    while edges:
        ready = {k for k, refs in edges.items() if not refs}
        _require(ready, "SUPERSESSION_CYCLE")
        edges = {k: v - ready for k, v in edges.items() if k not in ready}
    for key, lesson in lessons.items():
        _require(key not in rules, "DUPLICATE_ID")
        _require(lesson["rule_id"] in rules and lesson["check_ref"] in rules, "UNKNOWN_REFERENCE")
    return dict(rules=list(rules.values()), lessons=lessons, sections=sections)


def _settings(data, project, now, applicable):
    today = now or datetime.now(timezone.utc)
    if isinstance(today, datetime):
        today = today.date()
    if isinstance(today, str):
        today = date.fromisoformat(today)
    settings = {k: project[k] for k in ("language", "timezone", "reviewers", "constraints") if k in project}
    overrides = {}
    reasons = []
    for exc in project.get("exceptions", []):
        _require(exc["rule_id"] in {r["id"] for r in data["rules"] if r["state"] == "active"}
                 and exc["target"] == project["id"] and exc["key"] in ("language", "timezone")
                 and all(_text(exc.get(k)) for k in ("reason", "ref", "value")), "INVALID_EXCEPTION")
        if exc["rule_id"] not in applicable:
            continue
        expiry = exc["expires"]
        if isinstance(expiry, str):
            expiry = date.fromisoformat(expiry)
        if expiry < today:
            reasons.append("EXPIRED_EXCEPTION")
        else:
            overrides.setdefault(exc["key"], set()).add(exc["value"])
    for key, values in overrides.items():
        if len(values) > 1:
            reasons.append("EXCEPTION_CONFLICT")
        else:
            settings[key] = next(iter(values))
    return settings, reasons


def _measure(output, budget):
    _require(budget is None or type(budget) is int and budget >= 0, "INVALID_BUDGET")
    size = len(output["text"].encode())
    reasons = [r for r in output["reasons"] if r != "OVER_BUDGET"]
    if budget is not None and size > budget:
        reasons.append("OVER_BUDGET")
    code = 1 if "EXCEPTION_CONFLICT" in reasons else 3 if {"CLASSIFICATION_PENDING", "OVER_BUDGET"} & set(reasons) else 0
    return dict(output, byte_count=size, reasons=reasons, code=code, result="INCOMPLETE" if code else "OK")


def _select(data, project, route, cases):
    _require(route["role"] in ROLES, "INVALID_SELECTION")
    chosen = set(project.get("cases", ())) | set(cases)
    _require(chosen <= CASES.keys(), "UNKNOWN_CASE")
    scope = [r for r in data["rules"] if r["state"] == "active" and route["role"] in r["roles"]
             and (chosen | {"common"}).intersection(r["cases"])]
    superseded = {key for row in scope for key in row["supersedes"]}
    selected = [row for row in scope if row["id"] not in superseded]
    return chosen, selected


def brief(data, project, route, cases=(), event="start", budget=None, now=None):
    _require(event in EVENTS, "INVALID_SELECTION")
    chosen, selected = _select(data, project, route, cases)
    settings, reasons = _settings(data, project, now, {r["id"] for r in selected if r["event"] == event})
    if not chosen:
        reasons.append("CLASSIFICATION_PENDING")
    chosen.add("common")
    names = [section for case, section in CASES.items() if case in chosen]
    if event == "finish":
        names.append(FINAL)
    parts = [data["sections"][name] for name in names]
    parts.extend(r["hint"] for r in selected if r["event"] == event and "hint" in r)
    if settings:
        parts.append(json.dumps(settings, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    output = dict(text="\n\n".join(parts), sections=names, settings=settings, event=event,
                  rule_ids=[r["id"] for r in selected], reasons=reasons, compact=False)
    encoded = json.dumps([project.get("id"), route, output], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    output["brief_digest"] = hashlib.sha256(encoded.encode()).hexdigest()
    return _measure(output, budget)


def compact(output, budget=None):
    """Caller must first match the previously received, version-bound brief digest."""
    text = "Reuse the delivered brief for " + ", ".join(output["sections"]) + "."
    return _measure(dict(output, text=text, compact=True), budget)


def explain(data, lesson=None, condition=None):
    _require(_text(lesson) or _text(condition), "MISSING_QUERY")
    rows = data["lessons"]
    if lesson and lesson not in rows:
        return dict(lessons=[], reasons=["UNKNOWN_LESSON"], result="UNKNOWN", code=3)
    if lesson and rows[lesson]["state"] == "retired":
        return dict(lessons=[], reasons=["RETIRED"], result="RETIRED", code=3, check_ref=rows[lesson]["check_ref"])
    matches = [row for row in rows.values() if row["state"] == "active"
               and (not lesson or lesson == row["id"]) and (not condition or condition == row["trigger"])]
    return dict(lessons=matches, reasons=[] if matches else ["NO_MATCH"],
                result="OK" if matches else "NO_MATCH", code=0 if matches else 3)


def _record_reason(records, ref, key, contract, status):
    if ref is not None and not isinstance(ref, str):
        return "INVALID_EVIDENCE_REFERENCE"
    if not _text(ref) or ref not in records:
        return "MISSING_EVIDENCE"
    record = records[ref]
    _require(isinstance(record, dict), "INVALID_RECORD")
    if record.get("id") != key:
        return "CHECK_MISMATCH"
    if record.get("candidate") != contract["candidate"]:
        return "CANDIDATE_MISMATCH"
    retrospective = record.get("association") == "retrospective"
    if record.get("association") not in (None, "input-bound", "retrospective"):
        return "RESULT_MISMATCH"
    if retrospective:
        return None if record.get("status") == status else "RESULT_MISMATCH"
    for field, mismatch in (("input_digest", "INPUT_MISMATCH"), ("brief_digest", "BRIEF_MISMATCH")):
        if (field in record) != (field in contract) or record.get(field) != contract.get(field):
            return mismatch
    if record.get("status") != status:
        return "RESULT_MISMATCH"
    return None


def _finish(project, evidence, records):
    contract, report = evidence.get("contract"), evidence.get("report")
    _require(isinstance(contract, dict) and _text(contract.get("candidate")) and isinstance(report, dict))
    _require(all(k not in contract or _text(contract[k]) for k in ("brief_digest", "input_digest")))
    required = project.get("required_checks", [])
    _require("review" not in required, "RESERVED_CHECK")
    rows = report.get("checks", [])
    claim = report.get("claim")
    statuses = ("PASS", "FAIL", "NOT_RUN", "NOT_APPLICABLE", "PENDING", "MISSING_INPUT")
    _require(claim in (*statuses, "INCOMPLETE", "NO_CHECKS") and isinstance(rows, list))
    issues, by_id = [], {}
    if "required" in contract and (not _ids(contract["required"]) or set(required) != set(contract["required"])):
        issues.append("CONTRACT_MISMATCH")
    for row in rows:
        _require(isinstance(row, dict) and _text(row.get("id")) and row.get("status") in statuses)
        key = row["id"]
        if key in by_id:
            issues.append("DUPLICATE_CHECK")
        if key not in required:
            issues.append("UNEXPECTED_CHECK")
        by_id[key] = row
    checks = []
    for key in required:
        row = by_id.get(key, {})
        status = row.get("status")
        if not row:
            reason = "MISSING_CHECK"
        elif row.get("candidate") != contract["candidate"]:
            reason = "CANDIDATE_MISMATCH"
        elif status == "NOT_APPLICABLE":
            reason = None if key in project.get("allow_na", []) and _text(row.get("reason")) else "INVALID_EXCLUSION"
            ref = row.get("evidence")
            record = records.get(ref) if isinstance(ref, str) else None
            if isinstance(record, dict) and record.get("id") == key and record.get("status") == "FAIL":
                reason = "RESULT_MISMATCH"
        elif status in ("PASS", "FAIL"):
            reason = _record_reason(records, row.get("evidence"), key, contract, status)
        elif status in ("NOT_RUN", "PENDING", "MISSING_INPUT") and isinstance(row.get("evidence"), str):
            record = records.get(row["evidence"])
            reason = ("RESULT_MISMATCH" if isinstance(record, dict) and record.get("id") == key
                      and record.get("candidate") == contract["candidate"]
                      and record.get("status") in ("PASS", "FAIL") else status)
        else:
            reason = status
        if reason:
            issues.append(reason)
        checks.append(dict(id=key, status=status, reason=reason))
    excluded = sum(c["status"] == "NOT_APPLICABLE" and not c["reason"] for c in checks)
    passed = sum(c["status"] == "PASS" and not c["reason"] for c in checks)
    total = len(required) - excluded
    if project.get("review_required"):
        if _text(report.get("review")) and any(row.get("evidence") == report["review"] for row in rows):
            issues.append("REUSED_REVIEW")
        review = _record_reason(records, report.get("review"), "review", contract, "PASS")
        if review:
            issues.append("REVIEW_PENDING" if review == "MISSING_EVIDENCE" else review)
    incomplete = {"NOT_RUN", "MISSING_INPUT", "PENDING", "REVIEW_PENDING", "MISSING_EVIDENCE", "MISSING_CHECK"}
    inaccurate = set(issues) - incomplete
    failed = any(c["status"] == "FAIL" and not c["reason"] for c in checks)
    result = ("FAIL" if inaccurate or failed else "INCOMPLETE" if issues
              else "PASS" if total else "NO_CHECKS")
    # A successful mechanical run can still await a separate review.
    matches = (claim == result or claim == "PASS" and total and passed == total and issues == ["REVIEW_PENDING"]
               or claim in ("NOT_RUN", "PENDING", "MISSING_INPUT")
               and claim in issues and result == "INCOMPLETE"
               or claim == "NOT_APPLICABLE" and excluded and result == "NO_CHECKS")
    if not matches:
        issues.append("CLAIM_MISMATCH")
        result = "FAIL"
    if failed:
        issues.append("CHECK_FAILED")
    accurate = None if "MISSING_EVIDENCE" in issues else bool(matches and not inaccurate and "MISSING_CHECK" not in issues)
    passed_records = [by_id[key] for key, check in zip(required, checks)
                      if check["status"] == "PASS" and not check["reason"]]
    associations = [records[row["evidence"]].get("association") for row in passed_records
                    if isinstance(row.get("evidence"), str) and isinstance(records.get(row["evidence"]), dict)]
    if project.get("review_required") and not review:
        ref = report.get("review")
        if isinstance(ref, str) and isinstance(records.get(ref), dict):
            associations.append(records[ref].get("association"))
    retrospective = bool(passed_records) and any(value == "retrospective" for value in associations)
    return dict(result=result, checks=checks, reasons=issues, accurate=accurate,
                passed=passed, required=total, excluded=excluded, retrospective=retrospective)


def _parts(path, sensitive):
    value = path.replace("\\", "/").rstrip("/")
    parts = value.split("/")
    _require(":" not in value and all(p and not p.endswith((".", " ")) for p in parts), "INVALID_SCOPE")
    return tuple(parts if sensitive else [p.casefold() for p in parts])


def _overlap(left, right):
    a, tree_a = left
    b, tree_b = right
    return a == b or tree_a and b[:len(a)] == a or tree_b and a[:len(b)] == b


def _assign(project, evidence):
    sensitive = project.get("case_sensitive", os.name != "nt")
    lanes = evidence.get("lanes")
    _require(isinstance(lanes, list) and all(isinstance(lane, dict) for lane in lanes))
    _require(_ids([lane.get("lane_id") for lane in lanes]), "INVALID_LANE")
    writers, issues, checks = [], [], []
    for lane in lanes:
        if lane.get("mode") == "read":
            continue
        _require(lane.get("mode") == "write")
        _require(all(_ids(lane.get(k, [])) for k in ("files", "trees", "shared")))
        scopes = [(_parts(p, sensitive), key == "trees")
                  for key in ("files", "trees") for p in lane.get(key, [])]
        shared = {_parts(p, sensitive) for p in lane.get("shared", [])}
        if not _text(lane.get("copy")) or not _text(lane.get("integrator")) or not (scopes or shared):
            issues.append("UNKNOWN_SCOPE")
        writers.append((lane, scopes, shared))
    for (a, paths_a, shared_a), (b, paths_b, shared_b) in combinations(writers, 2):
        shared_overlap = (any(_overlap((x, False), y) for x in shared_a for y in paths_b)
                          or any(_overlap(x, (y, False)) for x in paths_a for y in shared_b)
                          or any(_overlap((x, False), (y, False)) for x in shared_a for y in shared_b))
        overlap = any(_overlap(x, y) for x, y in product(paths_a, paths_b)) or shared_overlap
        if shared_overlap or overlap and a.get("copy") == b.get("copy") and a.get("copy"):
            reason = "WRITE_OVERLAP"
        elif overlap:
            reason = "INTEGRATION_REVIEW"
        else:
            continue
        issues.append(reason)
        checks.append(dict(lanes=[a["lane_id"], b["lane_id"]], reason=reason))
    if not lanes:
        issues.append("UNKNOWN_SCOPE")
    result = "FAIL" if "WRITE_OVERLAP" in issues else "INCOMPLETE" if issues else "PASS"
    return dict(result=result, reasons=issues, checks=checks)


def _fields(event, evidence):
    if event == "plan":
        _require(evidence.get("phase") in ("plan", "execute"))
        required = {"executed": False} if evidence["phase"] == "plan" else {}
        if not required:
            _require(type(evidence.get("executed")) is bool)
    elif event == "regression":
        required = dict(baseline="FAIL", candidate="PASS", control="PASS")
    elif event == "cleanup":
        required = dict.fromkeys("retention unsaved unapplied unsynced untracked ignored references tasks impact".split(), True)
    else:
        required = dict.fromkeys("project path branch canonical decisions saved pending constraints next".split())
    issues = []
    for key, value in required.items():
        if key not in evidence or value is None and not _text(evidence[key]):
            issues.append("MISSING_" + key.upper())
        elif value is not None and (type(evidence[key]) != type(value) or evidence[key] != value):
            issues.append("MISMATCH_" + key.upper())
    result = "FAIL" if any(i.startswith("MISMATCH_") for i in issues) else "INCOMPLETE" if issues else "PASS"
    return dict(result=result, checks=[], reasons=issues)


def check(data, project, event, evidence, records=None, route=None, cases=()):
    """Read records from a separately trusted source, never from a self-reported result."""
    _require(isinstance(evidence, dict) and (records is None or isinstance(records, dict)))
    _require(event in EVENT_CHECK, "UNKNOWN_EVENT")
    key = EVENT_CHECK[event]
    _, applicable = _select(data, project, route if route is not None else {"role": "lead"}, cases)
    selected = [r for r in applicable if r["check"] == key]
    _require(selected, "INACTIVE_CHECK")
    if event == "finish":
        output = _finish(project, evidence, records or {})
    elif event == "assign":
        output = _assign(project, evidence)
    else:
        output = _fields(event, evidence)
    if event == "finish":
        finish_brief = brief(data, project, route if route is not None else {"role": "lead"}, cases, "finish")
        if "EXCEPTION_CONFLICT" in finish_brief["reasons"]:
            output["result"] = "FAIL"
            output["reasons"].append("EXCEPTION_CONFLICT")
    required = key in project.get("enforce", []) or any(r["mode"] == "required" for r in selected)
    if key in project.get("enforce", []) and not (set(project.get("cases", ())) | set(cases)):
        if output["result"] != "FAIL":
            output["result"] = "INCOMPLETE"
        output["reasons"].append("CLASSIFICATION_PENDING")
    if "EXCEPTION_CONFLICT" in output["reasons"]:
        output["code"] = 1
    output["reasons"] = list(dict.fromkeys(output["reasons"]))
    code = 1 if "EXCEPTION_CONFLICT" in output["reasons"] else (
        {"FAIL": 1, "INCOMPLETE": 3, "NO_CHECKS": 3}.get(output["result"], 0) if required else 0)
    return dict(output, check=key, mode="required" if required else "report", code=code)



def group_candidates(decisions):
    """Group already reviewed observations in memory. No adoption or source text output."""
    grouped = {}
    for row in decisions:
        _require(all(_text(row.get(k)) for k in ("target_id", "incident_key", "decision")))
        if row["decision"] == "candidate":
            grouped.setdefault(row["target_id"], set()).add(row["incident_key"])
    return {target: len(incidents) for target, incidents in grouped.items()}
