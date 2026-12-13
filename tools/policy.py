"""Local policy runner. Only install, apply, rollback and observe change private state."""
import argparse
import json
import re
import sys
from pathlib import Path

import envsync
import policy_delivery as delivery
import policy_rules as rules
import policy_store as store


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("INVALID_ARGUMENTS")


def parser():
    cli = Parser(description="Use reviewed policy data from this clone. No fetch, push or project edits.",
                 allow_abbrev=False)
    cli.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                     help="workspace-env clone containing the source and private state")
    commands = cli.add_subparsers(dest="operation", required=True)
    for name, help_text in {
        "lint": "validate a local policy commit",
        "plan": "preview installation without writing",
        "apply": "apply a matching preview with the same arguments",
        "install": "activate or refresh from the local clone in one step",
        "rollback": "restore a previous local activation",
        "brief": "render instructions for a route",
        "check": "check structured task evidence offline",
        "explain": "find a relevant lesson",
        "observe": "record a final input and optional finish evidence",
        "status": "compare local installation, delivery and verification",
    }.items():
        cmd = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        if name in ("lint", "plan", "apply", "install", "status"):
            cmd.add_argument("--commit", help="full local commit ID (default active)" if name == "status"
                             else "full local commit ID (default local HEAD)")
        if name in ("plan", "apply", "install"):
            cmd.add_argument("--project", action="append", help="enroll a workspace-relative path, repeatable")
            cmd.add_argument("--route", action="append", help="entry:client:role, default direct:cli:implementer")
            cmd.add_argument("--case", action="append", choices=("common", "A", "B", "C"),
                             help="default case for new projects (defaults to this clone if no --project)")
            cmd.add_argument("--require", action="append", help="required product check ID, repeatable")
        if name == "apply":
            cmd.add_argument("--plan-id", required=True)
        if name == "rollback":
            cmd.add_argument("--activation-id", required=True)
            cmd.add_argument("--digest", required=True)
        if name in ("brief", "check", "observe"):
            cmd.add_argument("--project", help="registered ID (defaults to current project or sole project)")
            cmd.add_argument("--route", help="entry:client:role (required for multiple routes)")
            cmd.add_argument("--event", required=name == "check", default="start",
                             help="brief event or evidence check type")
        if name in ("brief", "check"):
            cmd.add_argument("--source", action="store_true", help="read a local Git commit without installation")
            cmd.add_argument("--commit", help="full commit ID for --source (default local HEAD)")
            cmd.add_argument("--require", action="append", help="product check for --source, repeatable")
        if name in ("brief", "observe", "check"):
            cmd.add_argument("--case", action="append", choices=("common", "A", "B", "C"),
                             help="additional case, repeatable")
        if name == "brief":
            cmd.add_argument("--budget", type=int, help="maximum UTF-8 bytes including version header")
            cmd.add_argument("--text", action="store_true", help="emit task text instead of JSON on success")
            cmd.add_argument("--known-brief-digest", help="compact reminder for an already delivered brief")
        if name in ("check", "observe"):
            cmd.add_argument("--evidence", type=Path, required=name == "check", help="task evidence JSON")
            cmd.add_argument("--records", type=Path, help="independent trusted run records JSON")
        if name == "observe":
            cmd.add_argument("--input", type=Path, required=True, help="UTF-8 final task input containing full brief")
        if name == "explain":
            group = cmd.add_mutually_exclusive_group(required=True)
            group.add_argument("--lesson")
            group.add_argument("--condition")
    return cli


def route(value):
    parts = value.split(":")
    if len(parts) != 3 or not all(parts):
        raise ValueError("INVALID_ROUTE")
    return dict(zip(("entry", "client", "role"), parts))


def enrollment(args):
    """Append only new records. Preserve comments, local restrictions and prior approvals."""
    if not args.project:
        if not (args.route or args.case or args.require):
            return None
        args.project = [args.root.name]
    routes = [route(item) for item in args.route or ["direct:cli:implementer"]]
    if len(set(args.project)) != len(args.project):
        raise ValueError("DUPLICATE_PROJECT")

    def append(raw):
        existing = store.subscription(args.root, raw)["project"] if raw is not None else []
        data = raw if raw is not None else (
            b'schema=1\nworkspace_id="local"\nsource_id="local"\nupdate="pinned"\n')
        for path in args.project:
            project = dict(id=path.split("/")[-1], path=path, cases=args.case or [],
                           required_checks=args.require or [], routes=routes)
            previous = next((item for item in existing if item["path"] == path), None)
            if previous:
                if any(previous.get(k, []) != v for k, v in project.items()):
                    raise ValueError("PROJECT_ALREADY_CONFIGURED")
                continue
            lines = ["", "[[project]]"]
            for key, val in project.items():
                if key != "routes":
                    lines.append(f"{key} = {json.dumps(val, ensure_ascii=False)}")
            for item in routes:
                lines.append("[[project.routes]]")
                lines.extend(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in item.items())
            data += ("\n".join(lines) + "\n").encode()
        return data

    return append


def run(args):
    root = args.root.absolute()
    args.root = root
    op = args.operation
    if op == "status":
        return delivery.status(root, args.commit)
    if op == "rollback":
        return store.rollback(root, args.activation_id, args.digest)
    if op in ("lint", "plan", "apply", "install"):
        commit = args.commit if args.commit is not None else store.head(root)
        if op == "lint":
            return store.lint(root, commit)
        transform = enrollment(args)
        if op == "plan":
            return store.plan(root, commit, transform=transform)
        if op == "apply":
            return store.apply(root, commit, args.plan_id, transform=transform)
        return store.install(root, commit, transform=transform)
    if op == "explain":
        active = store.active(root)
        return delivery.version(active) | rules.explain(active["catalog"], args.lesson, args.condition)
    if getattr(args, "source", False):
        if args.project and args.project != root.name:
            raise ValueError("SOURCE_CLONE_ONLY")
        if op == "check" and args.event == "finish" and not args.require:
            raise ValueError("REQUIRED_CHECKS_MISSING")
        options = argparse.Namespace(root=root, project=[root.name], route=[args.route] if args.route else None,
                                     case=[], require=args.require)
        config = store.subscription(root, enrollment(options)(None))
        args.route = None
        commit = args.commit if args.commit is not None else store.head(root)
        active = store.read_release(root, commit)
        return delivery.task(root, args, active=dict(active, stateless=True), config=config)
    if args.route:
        args.route = route(args.route)
    if op == "observe":
        with store.lock(root):
            return delivery.task(root, args)
    if args.commit is not None or args.require:
        raise ValueError("SOURCE_REQUIRED")
    return delivery.task(root, args)


def main(argv=None):
    args = None
    try:
        args = parser().parse_args(argv)
        details = run(args)
    except (OSError, envsync.EntryError):
        details = dict(code=4, reasons=["IO_ERROR"])
    except (ValueError, RecursionError) as error:
        reason = str(error)
        details = dict(code=getattr(error, "code", 2),
                       reasons=[reason if re.fullmatch("[A-Z][A-Z_0-9]{1,63}", reason) else "INVALID_INPUT"])
    code = details.get("code", 0)
    result = dict(schema=1, operation=args.operation if args else None, policy_commit=None,
                  policy_digest=None, target=None, result="ERROR" if code else "OK",
                  reasons=[], checks=[], changed=[]) | details
    if not code and getattr(args, "text", False):
        print(result["text"])
    else:
        print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
