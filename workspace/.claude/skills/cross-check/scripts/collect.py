"""Save PeerHub response text and print compact receipts."""

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path


SCORE = re.compile(r"(?im)^\s*(?:#+ +|[-*+] +)?\**SCORE\**\s*:\**\s*\**(\d{1,3})\b")
EXIT_CODE = re.compile(r"(?m)^rc=(\d+)\s*\Z")
RESPONSE_START = '{"response"'
SECTION = re.compile(r"(?m)^#{1,6} +\S")
REPORT = re.compile(r"(?im)^\s*(?:#{1,6} +)?\**REPORT\**(?=\s|:|$)\s*:?[ *]*")
FINDING = re.compile(
    r"(?i)^\s*(?:\|\s*|[-*+]\s+|\d+[.)]\s+|#{1,6}\s+)?"
    r"\**(FUNCTIONAL|SAFETY)\b\**(.*)"
)
NO_FINDINGS = re.compile(r"(?i)^(?:none|no\b|n/a\b|0\b)")


def parse_reply(raw):
    start = raw.index(RESPONSE_START)
    reply, _ = json.JSONDecoder().raw_decode(raw, start)
    if reply["response"] is not None and not isinstance(reply["response"], str):
        raise ValueError("response is not text")
    return reply


def count_findings(response):
    counts = {"FUNCTIONAL": 0, "SAFETY": 0}
    section = None
    for line in response.splitlines():
        match = FINDING.match(line)
        if match:
            kind = match[1].upper()
            detail = match[2].strip(" *:|")
            if detail.lower() not in ("", "finding", "findings"):
                if not NO_FINDINGS.match(detail):
                    counts[kind] += 1
                section = None
            else:
                section = kind
        elif SECTION.match(line):
            section = None
        elif section and re.match(r"^(?:[-*+] |\d+[.)] )", line):
            detail = re.split(r"\s+", line, maxsplit=1)[1].lstrip("*")
            if not NO_FINDINGS.match(detail) and not detail.lower().startswith("fix guide"):
                counts[section] += 1
    return counts


def report_section(response):
    reports = list(REPORT.finditer(response))
    if reports:
        start = reports[-1].end()
        section_end = SECTION.search(response, start)
        report = response[start:section_end.start() if section_end else None]
    else:
        sections = list(SECTION.finditer(response))
        report = response[sections[-1].start():] if sections else response.strip().split("\n\n")[-1]
    return report.strip()[:1500]


def receipt_path(out):
    if out.suffix in (".json", ".md"):
        return out
    modern = Path(f"{out}.json")
    legacy = Path(f"{out}.md")
    return legacy if legacy.is_file() and not modern.exists() else modern


def completion_code(source):
    marker_file = source.with_suffix(".err") if source.suffix == ".json" else source
    try:
        marker = EXIT_CODE.search(marker_file.read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return None
    return int(marker[1]) if marker else None


@dataclass
class Receipt:
    source: Path
    status: str
    response: str = ""
    score: int | None = None
    functional: int = 0
    safety: int = 0
    rc: int | None = None

    @property
    def ok(self):
        return self.status == "delivered" and bool(self.response.strip()) and self.rc in (None, 0)

    def summary(self):
        score = self.score if self.score is not None else "-"
        rc = f" rc={self.rc}" if self.rc is not None else ""
        size = len(self.response.encode("utf-8"))
        return (f"{self.source} {self.status}{rc} bytes={size} SCORE={score} "
                f"FUNCTIONAL={self.functional} SAFETY={self.safety}")


def collect(out, deadline=None):
    source = receipt_path(out)
    rc = completion_code(source)
    while deadline is not None and rc is None:
        if time.monotonic() >= deadline:
            return Receipt(source, "wait_timeout")
        time.sleep(1)
        source = receipt_path(out)
        rc = completion_code(source)

    try:
        reply = parse_reply(source.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return Receipt(source, "missing", rc=rc)
    except (ValueError, OSError):
        return Receipt(source, "invalid_reply", rc=rc)

    response = reply["response"] or ""
    try:
        source.with_suffix(".txt").write_text(response, encoding="utf-8", newline="\n")
    except OSError:
        return Receipt(source, "write_error", rc=rc)
    status = str(reply.get("status", "unknown"))
    status = "_".join(status.split())
    if status == "delivered" and not response.strip():
        status = "empty_reply"
    match = SCORE.search(response)
    score = int(match[1]) if match else None
    findings = count_findings(response)
    return Receipt(source, status, response, score, findings["FUNCTIONAL"], findings["SAFETY"], rc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, nargs="+", metavar="OUT")
    parser.add_argument("--report", action="store_true", help="print only the report or last section")
    parser.add_argument("--wait", action="store_true", help="wait up to 3700 seconds for completion")
    args = parser.parse_args()
    deadline = time.monotonic() + 3700 if args.wait else None
    failed = False
    for out in args.out:
        receipt = collect(out, deadline)
        if args.report and receipt.ok:
            print(report_section(receipt.response))
        elif args.report:
            print(receipt.summary(), file=sys.stderr)
        else:
            print(receipt.summary())
        failed |= not receipt.ok
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
