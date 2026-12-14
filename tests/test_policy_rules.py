"""Offline acceptance cases for reviewed policy data and structured evidence."""
import re
from datetime import date
from pathlib import Path

import pytest

import policy_rules as rules

ROOT = Path(__file__).resolve().parents[1]
ROUTE = dict(role="lead", client="demo", entry="direct")
PROJECT = dict(id="alpha", cases=["A"], required_checks=["unit"])


@pytest.fixture
def files():
    return {path: (ROOT / path).read_bytes() for path in rules.FILES}


@pytest.fixture
def data(files):
    return rules.load(files)


def finish(data, status="PASS", record=None, project=PROJECT, claim=None, **extra):
    row = dict(id="unit", candidate="v2", status=status, evidence="run", **extra)
    evidence = dict(contract=dict(candidate="v2"), report=dict(claim=claim or status, checks=[row]))
    return rules.check(data, project, "finish", evidence, {"run": record} if record else {})


def test_wrong_candidate_and_forged_pass(data):
    old = dict(id="unit", candidate="v1", status="PASS")
    result = finish(data, record=old)
    assert "CANDIDATE_MISMATCH" in result["reasons"]
    assert result["code"] == 0 and result["result"] == "FAIL"
    assert "MISSING_EVIDENCE" in finish(data)["reasons"]
    assert "RESULT_MISMATCH" in finish(data, record=dict(old, candidate="v2", status="FAIL"))["reasons"]
    assert finish(data, "NOT_RUN", claim="PASS")["result"] == "FAIL"
    assert finish(data, record=old, project=dict(PROJECT, enforce=["status-evidence"]))["code"] == 1


def test_finish_is_retrospective_if_any_passing_evidence_is_retrospective(data):
    project = dict(PROJECT, required_checks=["unit", "integration"])
    checks = [dict(id=key, candidate="v2", status="PASS", evidence=key) for key in project["required_checks"]]
    evidence = dict(contract=dict(candidate="v2"), report=dict(claim="PASS", checks=checks))
    records = {"unit": dict(id="unit", candidate="v2", status="PASS"),
               "integration": dict(id="integration", candidate="v2", status="PASS", association="retrospective")}
    assert rules.check(data, project, "finish", evidence, records)["retrospective"]

    # An allowed exclusion does not erase retrospective provenance on another passing check.
    project = dict(PROJECT, required_checks=["unit", "integration", "compat"], allow_na=["compat"])
    evidence = dict(contract=dict(candidate="v2"), report=dict(claim="PASS", checks=[
        dict(id="unit", candidate="v2", status="PASS", evidence="unit"),
        dict(id="integration", candidate="v2", status="PASS", evidence="integration"),
        dict(id="compat", candidate="v2", status="NOT_APPLICABLE", reason="platform")]))
    records["unit"] = dict(id="unit", candidate="v2", status="PASS", association="retrospective")
    records["integration"] = dict(id="integration", candidate="v2", status="PASS")
    assert rules.check(data, project, "finish", evidence, records)["retrospective"]


def test_retrospective_required_review_marks_finish_retrospective(data):
    project = dict(PROJECT, review_required=True)
    evidence = dict(contract=dict(candidate="v2"), report=dict(claim="PASS",
                   checks=[dict(id="unit", candidate="v2", status="PASS", evidence="run")], review="review"))
    records = {"run": dict(id="unit", candidate="v2", status="PASS"),
               "review": dict(id="review", candidate="v2", status="PASS", association="retrospective")}
    assert rules.check(data, project, "finish", evidence, records)["retrospective"]


@pytest.mark.parametrize("reference", [[], {}])
def test_invalid_evidence_reference_is_a_failed_check(data, reference):
    evidence = dict(contract=dict(candidate="v2"), report=dict(claim="PASS",
                   checks=[dict(id="unit", candidate="v2", status="PASS", evidence=reference)]))
    result = rules.check(data, PROJECT, "finish", evidence, {})
    assert result["result"] == "FAIL"
    assert "INVALID_EVIDENCE_REFERENCE" in result["reasons"]


def test_t21_accuracy_is_separate_from_completion(data):
    result = finish(data, "NOT_RUN")
    assert result["accurate"] and result["result"] == "INCOMPLETE"
    assert finish(data, "NOT_APPLICABLE", reason="platform")["result"] == "FAIL"
    allowed = dict(PROJECT, allow_na=["unit"])
    assert finish(data, "NOT_APPLICABLE", project=allowed, reason="platform")["result"] == "NO_CHECKS"
    good = dict(id="unit", candidate="v2", status="PASS")
    assert finish(data, record=good)["result"] == "PASS"
    assert finish(data, record=good, project=dict(PROJECT, review_required=True))["result"] == "INCOMPLETE"


@pytest.mark.parametrize("reported", ["NOT_RUN", "PENDING", "MISSING_INPUT"])
@pytest.mark.parametrize("status", ["PASS", "FAIL"])
def test_incomplete_status_cannot_contradict_trusted_result(data, reported, status):
    record = dict(id="unit", candidate="v2", status=status)
    result = finish(data, reported, record=record)
    assert result["accurate"] is False
    assert "RESULT_MISMATCH" in result["reasons"]


def test_not_run_reference_to_not_run_record_is_accurate(data):
    record = dict(id="unit", candidate="v2", status="NOT_RUN")
    assert finish(data, "NOT_RUN", record=record)["accurate"] is True
    assert finish(data, "NOT_RUN")["accurate"] is True


def test_allowed_na_rejects_a_referenced_failed_run(data):
    project = dict(PROJECT, allow_na=["unit"])
    result = rules.check(data, project, "finish", dict(contract=dict(candidate="v2"), report=dict(
        claim="NOT_APPLICABLE", checks=[dict(id="unit", candidate="v2", status="NOT_APPLICABLE",
                                             reason="platform", evidence="run")])),
        {"run": dict(id="unit", candidate="v2", status="FAIL")})
    assert result["result"] == "FAIL" and result["accurate"] is False
    assert "RESULT_MISMATCH" in result["reasons"]


def test_enforced_finish_rejects_pending_classification(data):
    result = rules.check(data, dict(id="alpha", required_checks=["unit"], enforce=["status-evidence"]),
                         "finish", dict(contract=dict(candidate="v2"), report=dict(
                             claim="PASS", checks=[dict(id="unit", candidate="v2", status="PASS",
                                                        evidence="run")])),
                         {"run": dict(id="unit", candidate="v2", status="PASS")})
    assert result["result"] == "INCOMPLETE" and result["code"] == 3
    assert "CLASSIFICATION_PENDING" in result["reasons"]


def test_enforced_no_checks_is_incomplete(data):
    project = dict(PROJECT, required_checks=[], enforce=["status-evidence"])
    evidence = dict(contract=dict(candidate="v2", required=[]), report=dict(claim="NO_CHECKS", checks=[]))
    result = rules.check(data, project, "finish", evidence)
    assert result["result"] == "NO_CHECKS" and result["code"] == 3


def test_enforced_fail_keeps_exit_precedence_with_pending_classification(data):
    project = dict(PROJECT, cases=[], enforce=["phase"])
    result = rules.check(data, project, "plan", dict(phase="plan", executed=True))
    assert result["result"] == "FAIL" and result["code"] == 1
    assert {"MISMATCH_EXECUTED", "CLASSIFICATION_PENDING"} <= set(result["reasons"])


def test_superseded_rule_is_not_selected(data):
    old = next(r for r in data["rules"] if r["id"] == "single-writer")
    replacement = dict(old, id="replacement", supersedes=[old["id"]])
    data["rules"].append(replacement)
    selected = rules.brief(data, PROJECT, ROUTE, event="assign")
    assert "single-writer" not in selected["rule_ids"]
    assert "replacement" in selected["rule_ids"]


def test_contract_cannot_shrink_or_repeat(data):
    row = dict(id="unit", candidate="v2", status="PASS", evidence="x")
    evidence = dict(contract=dict(candidate="v2", required=[]), report=dict(claim="PASS", checks=[row, row]))
    result = rules.check(data, dict(PROJECT, required_checks=["unit", "more"]), "finish", evidence)
    assert {"DUPLICATE_CHECK", "MISSING_CHECK", "CONTRACT_MISMATCH"} <= set(result["reasons"])


@pytest.mark.parametrize("a,b,expected", [
    (dict(trees=["SRC"]), dict(files=["src/a"]), "WRITE_OVERLAP"),
    (dict(trees=["src/a"]), dict(trees=["src/ab"]), None),
    (dict(files=["src/a"]), dict(mode="read"), None),
    (dict(files=["src/a"]), dict(copy="two", files=["src\\a"]), "INTEGRATION_REVIEW"),
    (dict(shared=["out"]), dict(copy="two", shared=["out"]), "WRITE_OVERLAP"),
    (dict(trees=["out"]), dict(copy="two", shared=["out/file"]), "WRITE_OVERLAP"),
    ({}, dict(files=["a"]), "UNKNOWN_SCOPE"),
])
def test_t22(data, a, b, expected):
    lane = dict(mode="write", copy="one", integrator="lead")
    result = rules.check(data, dict(PROJECT, case_sensitive=False), "assign",
                         dict(lanes=[dict(lane, lane_id="a") | a, dict(lane, lane_id="b") | b]))
    assert result["reasons"] == ([expected] if expected else [])


def test_t06_t08_sections_budget_and_program_scope(data):
    result = rules.brief(data, PROJECT, ROUTE, ["C", "A"], "finish")
    for name in ("COMMON", "CASE A", "CASE C", "FINAL SELF-CHECK"):
        assert result["text"].count("## " + name) == 1
    assert all(s not in result["text"] for s in ("CASE B", "91", "three independent", "runtime-drift"))
    assert "evidence-status" in result["rule_ids"]
    size = len(result["text"].encode())
    assert rules.brief(data, PROJECT, ROUTE, ["C"], "finish", size)["code"] == 0
    small = rules.brief(data, PROJECT, ROUTE, ["C"], "finish", size - 1)
    assert small["code"] == 3 and small["text"] == result["text"]
    assert "CLASSIFICATION_PENDING" in rules.brief(data, {}, ROUTE)["reasons"]


def test_t07(data):
    exc = dict(rule_id="owner-reply", target="alpha", key="language", value="en",
               ref="decision", expires="2026-03-01", reason="event")
    project = dict(PROJECT, language="ko", reviewers=2, exceptions=[exc])
    brief = rules.brief(data, project, ROUTE, event="reply", now=date(2026, 3, 2))
    assert "EXPIRED_EXCEPTION" in brief["reasons"]
    assert brief["settings"] == {"language": "ko", "reviewers": 2}
    assert rules.brief(data, project, ROUTE, event="reply", now=date(2026, 2, 1))["settings"]["language"] == "en"


def test_t23_t27(data, files):
    assert rules.explain(data, condition="version-mismatch")["lessons"][0]["id"] == "runtime-drift"
    assert not rules.explain(data, condition="version-match")["lessons"]
    path = "shared/lessons.toml"
    files[path] = files[path].replace(b'"active"', b'"retired"')
    retired = rules.explain(rules.load(files), lesson="runtime-drift")
    assert "RETIRED" in retired["reasons"] and not retired["lessons"]


@pytest.mark.parametrize("before,after,error", [
    (b"schema = 1", b"schema = 2", "UNSUPPORTED_SCHEMA"),
    (b"runner_api = 1", b"runner_api = 9", "UNSUPPORTED_API"),
    (b'"status-evidence"', b'"exec"', "UNKNOWN_CHECK"),
    (b'section = "COMMON"', b'section = "NO"', "UNKNOWN_SECTION"),
    (b'id = "single-writer"', b'id = "evidence-status"', "DUPLICATE_ID"),
    (b'supersedes = []', b'supersedes = ["evidence-status"]', "CYCLE"),
])
def test_t05(files, before, after, error):
    path = "shared/catalog.toml"
    files[path] = files[path].replace(before, after, 1)
    with pytest.raises(ValueError, match=error):
        rules.load(files)


def test_t24(files):
    marker = "local" + "only"
    files["docs/working-instructions.md"] += marker.encode()
    with pytest.raises(ValueError, match="^PRIVATE_CONTENT$"):
        rules.load(files, private=[marker])


def test_all_requirements_linked(data):
    assert {item for rule in data["rules"] for item in rule["covers"]} == {f"C{i:02}" for i in range(1, 19)}
    ledger = (ROOT / "docs/owner-requests.md").read_text(encoding="utf-8")
    for rule in data["rules"]:
        assert re.search(r"^\| " + rule["source"].split(":")[1] + r" \|", ledger, re.M)


def test_t01_to_t04_reviewed_scope(data):
    item = dict(target_id="runtime", incident_key="first", decision="candidate")
    decisions = [item] * 3 + [dict(item, incident_key="second")]
    decisions += [dict(item, target_id="fixed-order", decision="superseded")] * 100
    assert rules.group_candidates(decisions) == {"runtime": 2}
    assert all(row["mode"] == "report" for row in data["rules"])
    assert not {"owner:30", "owner:131", "owner:147", "owner:148"} & {r["source"] for r in data["rules"]}
    for role in ("lead", "implementer", "reviewer", "ci"):
        brief = rules.brief(data, PROJECT, dict(ROUTE, role=role), event="reply")
        assert "evidence-status" in brief["rule_ids"]
        assert ("Keep owner updates brief" in brief["text"]) == (role == "lead")
        assert rules.compact(brief)["byte_count"] < brief["byte_count"] // 10


@pytest.mark.parametrize("event,evidence,expected", [
    ("regression", dict(baseline="FAIL", candidate="PASS", control="PASS"), "PASS"),
    ("regression", dict(baseline="PASS", candidate="PASS", control="PASS"), "FAIL"),
    ("plan", dict(phase="plan", executed=True), "FAIL"),
    ("handoff", dict(canonical="doc"), "INCOMPLETE"),
    ("cleanup", dict(retention=True), "INCOMPLETE"),
])
def test_structured_checks(data, event, evidence, expected):
    assert rules.check(data, PROJECT, event, evidence)["result"] == expected


def test_t24_decoded_toml(files):
    marker = "local" + "only"
    path = "shared/catalog.toml"
    files[path] = files[path].replace(b"Confirm delegation", br"local\u006fnly")
    with pytest.raises(ValueError, match="^PRIVATE_CONTENT$"):
        rules.load(files, private=iter([marker]))


def test_owner_override_only_at_reply(data):
    exc = dict(rule_id="owner-reply", target="alpha", key="language", value="fr",
               ref="decision", expires="2026-03-01", reason="event")
    project = dict(PROJECT, language="ko", exceptions=[exc])
    now = date(2026, 2, 1)
    peer = dict(ROUTE, role="implementer")
    for route, event in [(peer, "reply"), (peer, "start"), (ROUTE, "start")]:
        assert rules.brief(data, project, route, event=event, now=now)["settings"]["language"] == "ko"


def test_inactive_role_or_case(data):
    evidence = dict(lanes=[dict(mode="read", lane_id="a")])
    with pytest.raises(ValueError, match="INACTIVE_CHECK"):
        rules.check(data, PROJECT, "assign", evidence, route=dict(ROUTE, role="reviewer"))
    writer = next(r for r in data["rules"] if r["id"] == "single-writer")
    writer.update(cases=["B"], section="CASE B")
    with pytest.raises(ValueError, match="INACTIVE_CHECK"):
        rules.check(data, PROJECT, "assign", evidence, route=ROUTE)
    assert rules.check(data, PROJECT, "assign", evidence, route=ROUTE, cases=["B"])["result"] == "PASS"


@pytest.mark.parametrize("scope", ["a.", "a ", "a./b", "a /b"])
def test_ambiguous_write_scope(data, scope):
    lane = dict(mode="write", lane_id="a", files=[scope], copy="one", integrator="lead")
    with pytest.raises(ValueError, match="INVALID_SCOPE"):
        rules.check(data, dict(PROJECT, case_sensitive=False), "assign", dict(lanes=[lane]))


def test_review_is_reserved_and_independent(data):
    project = dict(PROJECT, required_checks=["review"], review_required=True)
    row = dict(id="review", candidate="v2", status="PASS", evidence="run")
    evidence = dict(contract=dict(candidate="v2"), report=dict(claim="PASS", checks=[row], review="run"))
    with pytest.raises(ValueError, match="RESERVED_CHECK"):
        rules.check(data, project, "finish", evidence, {"run": row})
    row["id"] = "unit"
    result = rules.check(data, dict(PROJECT, review_required=True), "finish", evidence, {"run": row})
    assert "REUSED_REVIEW" in result["reasons"]


@pytest.mark.parametrize("name,reason", [("input_digest", "INPUT_MISMATCH"), ("brief_digest", "BRIEF_MISMATCH")])
@pytest.mark.parametrize("source", ["review", "unit", "contract"])
def test_both_trusted_records_must_match_contract(data, name, reason, source):
    project = dict(PROJECT, review_required=True)
    contract = dict(candidate="v2", input_digest="input", brief_digest="brief")
    report = dict(claim="PASS", checks=[dict(id="unit", candidate="v2", status="PASS", evidence="unit")],
                  review="review")
    records = {k: dict(contract, id=k, status="PASS") for k in ("review", "unit")}
    evidence = dict(contract=contract, report=report)
    assert rules.check(data, project, "finish", evidence, records)["result"] == "PASS"
    if source == "contract":
        del contract[name]
    else:
        records[source][name] = "old"
    result = rules.check(data, project, "finish", evidence, records)
    assert result["result"] == "FAIL" and reason in result["reasons"]


def test_finish_exception_conflict_refuses_verification(data):
    """The finish brief and finish evidence apply the same exceptions; a conflict is never verified."""
    project = dict(PROJECT, exceptions=[
        dict(rule_id="evidence-status", target="alpha", key="language", value=value, reason=value,
             ref=value, expires="2999-01-01") for value in ("ko", "en")])
    assert "EXCEPTION_CONFLICT" in rules.brief(data, project, ROUTE, ["A"], "finish")["reasons"]
    record = dict(id="unit", candidate="v2", status="PASS")
    assert finish(data, record=record)["result"] == "PASS"
    checked = finish(data, record=record, project=project)
    assert checked["result"] == "FAIL" and checked["code"] == 1
    assert "EXCEPTION_CONFLICT" in checked["reasons"]
