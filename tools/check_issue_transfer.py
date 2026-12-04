"""Check acceptance coverage before closing issue #7."""

import argparse
import ast
import re
import subprocess
from pathlib import Path


DESTINATIONS = {"I7_A1": 19, "I7_A2": 19, "I7_A3": 19, "I7_A4": 19, "I7_A5": 14}
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+)$", re.MULTILINE)
LIST_ITEM = re.compile(r"^ {0,3}(?:[-*+]|[0-9]+[.)])[ \t]+", re.MULTILINE)
ISSUE_ID = re.compile(r"\bI7_A[1-9][0-9]*\b")
TEST_ID = re.compile(r"(?<![A-Za-z0-9])I7_A[1-9][0-9]*(?![A-Za-z0-9])")


def acceptance_sections(body):
    headings = list(HEADING.finditer(body))
    for index, heading in enumerate(headings):
        if re.search(r"\bacceptance\b", heading[2], re.IGNORECASE):
            end = next(
                (later.start() for later in headings[index + 1:] if len(later[1]) <= len(heading[1])),
                len(body),
            )
            yield body[heading.end():end]


def source_inventory(body):
    inventory = {}
    problems = []
    for section in acceptance_sections(body):
        for criterion in LIST_ITEM.split(section)[1:]:
            ids = ISSUE_ID.findall(criterion)
            if not ids:
                problems.append("Unlabelled source acceptance criterion.")
            target = set(re.findall(r"\bdestination\s+#(14|19)\b", criterion, re.IGNORECASE))
            for acceptance_id in ids:
                destination = DESTINATIONS.get(acceptance_id)
                if destination is None:
                    if len(target) != 1:
                        problems.append(f"{acceptance_id} needs one designated destination.")
                        continue
                    destination = int(next(iter(target)))
                if inventory.setdefault(acceptance_id, destination) != destination:
                    problems.append(f"{acceptance_id} has conflicting destinations.")
    if not inventory:
        problems.append("Empty source acceptance inventory.")
    for acceptance_id in sorted(DESTINATIONS.keys() - inventory.keys()):
        problems.append(f"Missing source ID {acceptance_id}.")
    return inventory, problems


def destination_inventory(body):
    covered = set()
    for section in acceptance_sections(body):
        for criterion in LIST_ITEM.split(section)[1:]:
            acceptance_id = ISSUE_ID.match(criterion.removeprefix("`"))
            if acceptance_id:
                covered.add(acceptance_id[0])
    return covered


def tracked_test_ids(paths):
    ids = set()
    for path in paths:
        if not (path.match("test_*.py") or path.match("*_test.py")):
            raise ValueError("Expected a pytest file.")
        tracked = subprocess.run(
            ["git", "--literal-pathspecs", "ls-files", "--error-unmatch", "--", str(path)],
            capture_output=True, check=False,
        )
        if tracked.returncode:
            raise ValueError("Expected a tracked pytest file.")
        module = ast.parse(path.read_text(encoding="utf-8-sig"))
        functions = list(module.body)
        for node in module.body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                functions.extend(node.body)
        for node in functions:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                ids.update(TEST_ID.findall(node.name))
    return ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    for number in (14, 19):
        parser.add_argument(f"--issue-{number}", type=Path, required=True)
        parser.add_argument(f"--tests-{number}", type=Path, action="append", default=[])
    args = parser.parse_args()
    try:
        inventory, problems = source_inventory(args.source.read_text(encoding="utf-8-sig"))
        for number in (14, 19):
            body = getattr(args, f"issue_{number}").read_text(encoding="utf-8-sig")
            covered = destination_inventory(body)
            covered.update(tracked_test_ids(getattr(args, f"tests_{number}")))
            for acceptance_id, destination in sorted(inventory.items()):
                if destination == number and acceptance_id not in covered:
                    problems.append(f"Missing {acceptance_id} in destination #{number}.")
    except (OSError, ValueError, SyntaxError):
        print("Cannot read issue exports or verify tracked pytest files.")
        return 1
    if problems:
        print("\n".join(problems))
        return 1
    print("Acceptance transfer complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
