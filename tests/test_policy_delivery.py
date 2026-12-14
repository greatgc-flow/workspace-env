"""The final task input and independent run records are separate pieces of evidence."""
import hashlib
import json
from types import SimpleNamespace

import policy_delivery as delivery
import policy_rules as rules
import policy_store as store
from test_policy_cli import REPO, cli, ws  # noqa: F401

DIRECT = ["--project", "alpha", "--route", "direct:cli:implementer"]
PEER = ["--project", "alpha", "--route", "delegated:cli:reviewer"]


def test_receipts_are_route_specific_and_keep_raw_inputs_private(cli, ws):
    cli("install", *DIRECT, *PEER[2:], "--case", "A", "--require", "unit")
    direct = cli("brief", *DIRECT)
    peer = cli("brief", *PEER)
    assert direct["brief_digest"] != peer["brief_digest"]
    assert cli("status", code=3)["counts"]["delivered"] == 0
    task = ws.base / "task.md"
    task.write_text("private-task\n" + direct["text"], "utf-8")
    cli("observe", *DIRECT, "--input", task)
    cli("observe", *PEER, "--input", task, code=1)
    status = cli("status", code=1)
    assert status["counts"]["delivered"] == 1
    assert status["counts"]["verified"] == 0
    assert "MIXED_VERSION" in status["reasons"]
    for item in (ws.root / ".envsync/policy").rglob("*"):
        if item.is_file():
            assert b"private-task" not in item.read_bytes()


def test_verification_requires_passing_evidence_even_in_report_mode(cli, ws):
    cli("install", "--project", ws.root.name, "--case", "A", "--require", "unit")
    task = ws.base / "task.md"
    brief = cli("brief")
    task.write_text(brief["text"], "utf-8")
    evidence = ws.base / "summary.json"
    records = ws.base / "runs.json"
    run = {"id": "unit", "candidate": "v2", "status": "PASS"}
    binding = dict(brief_digest=brief["brief_digest"], input_digest=hashlib.sha256(task.read_bytes()).hexdigest())
    evidence.write_text(json.dumps({"contract": dict(candidate="v2", **binding), "report": {
        "claim": "PASS", "checks": [dict(run, evidence="run-1")]}}), "utf-8")
    options = ["--input", task, "--evidence", evidence, "--records", records]
    records.write_text(json.dumps({"run-1": dict(run, candidate="v1", **binding)}), "utf-8")
    cli("observe", *options, code=1)
    assert cli("status", code=1)["counts"]["verified"] == 0
    records.write_text(json.dumps({"run-1": run | binding}), "utf-8")
    cli("observe", *options)
    assert cli("status")["counts"] == {"targets": 1, "installed": 1, "delivered": 1, "verified": 1,
                                        "verified_retrospective": 0}
    evidence.write_text(json.dumps({"contract": dict(candidate="v2", **binding), "report": {
        "claim": "PASS", "checks": [dict(run, evidence=[])]}}), "utf-8")
    cli("observe", *options, code=1)
    superseded = cli("status", code=1)
    assert superseded["counts"]["verified"] == 0
    assert "INVALID_EVIDENCE_REFERENCE" in superseded["reasons"]
    assert cli("status", "--commit", "a" * 40, code=3)["counts"]["installed"] == 0


def test_budget_preserves_conflict_exit_precedence(tmp_path):
    route = dict(entry="direct", client="cli", role="lead")
    project = dict(id="demo", cases=["A"], exceptions=[
        dict(rule_id="owner-reply", target="demo", key="language", value="ko", reason="one", ref="a", expires="2999-01-01"),
        dict(rule_id="owner-reply", target="demo", key="language", value="en", reason="two", ref="b", expires="2999-01-01")])
    project.update(path="demo", routes=[route])
    (tmp_path / "demo").mkdir()
    root = tmp_path / "workspace-env"
    config = dict(project=[project])
    catalog = rules.load({path: (REPO / path).read_bytes() for path in rules.FILES})
    active = dict(policy_commit="a" * 40, policy_digest="b" * 64, catalog=catalog, stateless=True)
    args = SimpleNamespace(operation="brief", project="demo", route=route, case=["A"], event="reply",
                            budget=None, known_brief_digest=None)
    normal = delivery.task(root, args, active=active, config=config)
    assert normal["code"] == 1
    assert "EXCEPTION_CONFLICT" in normal["reasons"]
    args.budget = 10
    brief = delivery.task(root, args, active=active, config=config)
    assert brief["code"] == 1
    assert {"EXCEPTION_CONFLICT", "OVER_BUDGET"} <= set(brief["reasons"])


def test_final_bytes_bind_runs_and_latest_observation(monkeypatch):
    """Model a trusted ledger and local files in memory, including newline differences."""
    route = dict(entry="direct", client="cli", role="implementer")
    project = dict(id="demo", path="demo", routes=[route], required_checks=["unit"])
    config = dict(project=[project])
    catalog = rules.load({path: (REPO / path).read_bytes() for path in rules.FILES})
    active = dict(policy_commit="a" * 40, policy_digest="b" * 64, activation_id="test",
                  subscription_digest=store.digest(config), catalog=catalog)
    files = {}

    class File:
        def __init__(self, name):
            self.name = name

        def is_file(self):
            return self.name in files

        exists = is_file

        def read_bytes(self):
            return files[self.name]

    monkeypatch.setattr(store, "active", lambda root: active)
    monkeypatch.setattr(store, "subscription", lambda root: config)
    monkeypatch.setattr(store, "inventory", lambda root: ["demo"])
    monkeypatch.setattr(store, "present", lambda root, path: True)
    monkeypatch.setattr(store, "path", lambda root, name: File(name))
    monkeypatch.setattr(delivery.envsync, "is_reparse", lambda path: False)
    monkeypatch.setattr(delivery.envsync, "write_atomic", lambda file, value: files.update({file.name: value}))
    args = SimpleNamespace(operation="observe", input=File("task"), records=File("runs"), evidence=File("report"),
                           case=["A"], event="start", project=None, route=None)
    brief = delivery._render(active, project, route, ["A"], "start")
    files["task"] = brief["text"].replace("\n", "\n").encode()
    binding = dict(brief_digest=brief["brief_digest"], input_digest=hashlib.sha256(files["task"]).hexdigest())
    run = dict(id="unit", candidate="v", status="PASS")
    report = dict(contract=dict(candidate="v", **binding),
                  report=dict(claim="PASS", checks=[dict(run, evidence="r")]))
    files["report"] = json.dumps(report).encode()
    files["runs"] = json.dumps(dict(r=run)).encode()
    assert not delivery.task(None, args)["verified"]
    files["runs"] = json.dumps(dict(r=run | binding)).encode()
    assert delivery.task(None, args)["verified"]
    assert delivery.status(None, None)["counts"]["verified"] == 1
    files["task"] += b"\nnew task"
    assert "INPUT_MISMATCH" in delivery.task(None, args)["reasons"]
    assert delivery.status(None, None)["counts"]["verified"] == 0
    files["task"] = files["task"].removesuffix(b"\nnew task")
    assert delivery.task(None, args)["verified"]
    args.case = []
    assert "CLASSIFICATION_PENDING" in delivery.task(None, args)["reasons"]
    pending = delivery.status(None, None)
    assert pending["code"] == 3 and pending["counts"]["verified"] == 0
    assert "CLASSIFICATION_PENDING" in pending["reasons"]


def test_route_denominators(monkeypatch):
    """Six known routes plus a documented exclusion. Missing projects stay in the denominator."""

    route = dict(entry="direct", client="cli", role="lead")
    projects = [dict(id=name, path=name, routes=[route]) for name in "abcdef"]
    projects.append(dict(id="old", path="old", exclude_reason="retired"))
    config = dict(project=projects)
    active = dict(policy_commit="a" * 40, policy_digest="b" * 64, activation_id="test",
                  subscription_digest=store.digest(config))
    history = [dict(target=dict(project=name, **route), cases=[], event="start", brief_digest="v1",
                    evidence_schema=2, delivered=True, verified=name != "d", observed_at="fixed", candidate_digest="v2",
                    reasons=["REVIEW_PENDING"] if name == "d" else [], code=3 if name == "d" else 0)
               for name in "abcd"]
    inventory = ["a"]
    monkeypatch.setattr(store, "subscription", lambda root: config)
    monkeypatch.setattr(store, "active", lambda root: active)
    monkeypatch.setattr(store, "inventory", lambda root: inventory)
    monkeypatch.setattr(store, "present", lambda root, path: path != "f")
    monkeypatch.setattr(delivery, "_history", lambda root: history)
    monkeypatch.setattr(delivery, "_render", lambda *args: dict(brief_digest="v1", code=0))

    status = delivery.status(None, None)
    assert status["counts"] == dict(targets=6, installed=5, delivered=4, verified=3, verified_retrospective=0)
    assert status["code"] == 3 and status["denominator_known"]
    assert {"REVIEW_PENDING", "NOT_OBSERVED", "MISSING"} <= set(status["reasons"])
    assert status["excluded"] == [dict(project="old", reason="retired")]
    inventory.append("extra")
    history[0]["brief_digest"] = "v0"
    stale = delivery.status(None, None)
    assert "MIXED_VERSION" in stale["reasons"] and not stale["denominator_known"]
    assert stale["counts"] == dict(targets=6, installed=5, delivered=3, verified=2, verified_retrospective=0)
    projects.clear()
    active["subscription_digest"] = store.digest(config)
    empty = delivery.status(None, None)
    assert empty["code"] == 3 and "NO_TARGETS" in empty["reasons"]


def test_retrospective_evidence_is_counted_separately(cli, ws):
    cli("install", "--project", ws.root.name, "--case", "A", "--require", "unit")
    task, evidence, records = (ws.base / name for name in ("task.md", "summary.json", "runs.json"))
    brief = cli("brief")
    task.write_text(brief["text"], "utf-8")
    binding = dict(brief_digest=brief["brief_digest"], input_digest=hashlib.sha256(task.read_bytes()).hexdigest())
    run = dict(id="unit", candidate="v2", status="PASS", association="retrospective")
    evidence.write_text(json.dumps({"contract": dict(candidate="v2", **binding), "report": {
        "claim": "PASS", "checks": [dict(run, evidence="run-1")]}}), "utf-8")
    records.write_text(json.dumps({"run-1": run}), "utf-8")
    cli("observe", "--input", task, "--evidence", evidence, "--records", records)
    observation = cli("observe", "--input", task, "--evidence", evidence, "--records", records)
    assert not observation["verified"] and observation["verified_retrospective"]
    assert "RETROSPECTIVE_EVIDENCE" in observation["reasons"]
    status = cli("status", code=3)
    assert status["counts"] == dict(targets=1, installed=1, delivered=1, verified=0, verified_retrospective=1)
    assert status["routes"][0]["state"] == "VERIFIED_RETROSPECTIVE"
    assert "RETROSPECTIVE_EVIDENCE" in status["routes"][0]["reasons"]


def test_old_verified_observation_requires_reobservation(monkeypatch):
    route = dict(entry="direct", client="cli", role="lead")
    project = dict(id="demo", path="demo", routes=[route])
    config = dict(project=[project])
    active = dict(policy_commit="a" * 40, policy_digest="b" * 64, activation_id="test",
                  subscription_digest=store.digest(config))
    target = dict(project="demo", **route)
    observation = dict(target=target, cases=[], event="start", brief_digest="stamp", delivered=True,
                       verified=True, verified_retrospective=False, observed_at="fixed", candidate_digest="v")
    monkeypatch.setattr(store, "subscription", lambda root: config)
    monkeypatch.setattr(store, "active", lambda root: active)
    monkeypatch.setattr(store, "inventory", lambda root: [])
    monkeypatch.setattr(store, "present", lambda root, path: True)
    monkeypatch.setattr(delivery, "_history", lambda root: [observation])
    monkeypatch.setattr(delivery, "_render", lambda *args: dict(brief_digest="stamp", code=0))
    status = delivery.status(None, None)
    assert status["counts"]["verified"] == 0
    assert status["routes"][0]["state"] == "DELIVERED"
    assert "ASSOCIATION_UNKNOWN" in status["routes"][0]["reasons"]


def test_input_bound_evidence_remains_verified(cli, ws):
    cli("install", "--project", ws.root.name, "--case", "A", "--require", "unit")
    task, evidence, records = (ws.base / name for name in ("task.md", "summary.json", "runs.json"))
    brief = cli("brief")
    task.write_text(brief["text"], "utf-8")
    binding = dict(brief_digest=brief["brief_digest"], input_digest=hashlib.sha256(task.read_bytes()).hexdigest())
    run = dict(id="unit", candidate="v2", status="PASS")
    evidence.write_text(json.dumps({"contract": dict(candidate="v2", **binding), "report": {
        "claim": "PASS", "checks": [dict(run, evidence="run-1")]}}), "utf-8")
    records.write_text(json.dumps({"run-1": run | binding}), "utf-8")
    cli("observe", "--input", task, "--evidence", evidence, "--records", records)
    assert cli("status")["counts"] == dict(targets=1, installed=1, delivered=1, verified=1, verified_retrospective=0)
