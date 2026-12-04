"""Measure Claude Code transcript payloads, tool results and recorded API usage."""

import argparse
import json
import math
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path


TOKEN_FIELDS = (
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
    "input_tokens",
    "output_tokens",
)
BASH_LIMITS = (1000, 2000, 4000, 8000, 12000, 30000)


def payload_size(value):
    if value is None:
        return 0
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        return sum(payload_size(block) for block in value)
    if isinstance(value, dict) and value.get("type") == "text":
        return payload_size(value.get("text"))
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


class Audit:
    def __init__(self):
        self.items = defaultdict(list)
        self.results = defaultdict(list)
        self.usage = {}
        self.invalid = 0
        self.snapshot_chars = 0

    def add(self, kind, path, line, payload):
        chars = payload_size(payload)
        if chars:
            self.items[kind].append((chars, path.name, line))

    def scan(self, path, since_line=1):
        tools = {}
        with path.open(encoding="utf-8-sig") as transcript:
            for line_no, line in enumerate(transcript, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    self.invalid += line_no >= since_line
                    continue
                if not isinstance(row, dict):
                    self.invalid += line_no >= since_line
                    continue
                kind = row.get("type")
                message = row.get("message") or {}
                if not isinstance(message, dict):
                    self.invalid += line_no >= since_line
                    continue
                content = message.get("content")
                if kind == "assistant" and isinstance(content, list):
                    tools.update((block.get("id"), block.get("name", "Unknown"))
                                 for block in content
                                 if isinstance(block, dict) and block.get("type") == "tool_use")
                if line_no < since_line:
                    continue
                if kind in ("user", "assistant"):
                    self.scan_message(path, line_no, row, message, tools)
                elif kind == "attachment":
                    attachment = row.get("attachment") or {}
                    name = attachment.get("type", "unknown")
                    if name == "prompt_snapshot":
                        self.snapshot_chars += payload_size(attachment)
                    else:
                        self.add(f"Attachment ({name})", path, line_no, attachment)
                elif kind == "system":
                    name = row.get("subtype", "unknown")
                    self.add(f"System ({name})", path, line_no, row.get("content") or content)

    def scan_message(self, path, line, row, message, tools):
        kind = row["type"]
        content = message.get("content")
        label = "Assistant text" if kind == "assistant" else "User text"
        if row.get("isCompactSummary"):
            label = "Compaction summary"
        elif row.get("isMeta"):
            label = "User metadata"
        if isinstance(content, str):
            self.add(label, path, line, content)
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                self.add(label, path, line, block)
                continue
            block_type = block.get("type")
            if block_type == "tool_use":
                self.add(f"Tool input ({block.get('name', 'Unknown')})", path, line, block.get("input"))
            elif block_type == "tool_result":
                tool = tools.get(block.get("tool_use_id"), "Unknown")
                payload = block.get("content")
                self.results[tool].append(payload_size(payload))
                self.add(f"Tool result ({tool})", path, line, payload)
            elif block_type == "thinking":
                self.add("Assistant thinking", path, line, block.get("thinking"))
            elif block_type == "text":
                self.add(label, path, line, block.get("text"))
            else:
                self.add(f"{label} ({block_type})", path, line, block)

        usage = message.get("usage")
        if kind == "assistant" and usage:
            call_id = row.get("requestId") or message.get("id") or line
            key = (path, call_id)
            # A streamed API response can appear once per content block.
            tokens = tuple(usage.get(field) or 0 for field in TOKEN_FIELDS)
            prior = self.usage.get(key, (0, 0, 0, 0))
            self.usage[key] = tuple(max(old, new) for old, new in zip(prior, tokens))

    def print_usage(self):
        calls = len(self.usage)
        totals = [sum(values) for values in zip(*self.usage.values())] if calls else [0] * 4
        average = f"{sum(totals[:3]) / calls:,.0f}" if calls else "-"
        print(f"Usage (tokens)  cache read={totals[0]:,}  cache write={totals[1]:,}  "
              f"input={totals[2]:,}  output={totals[3]:,}  calls={calls:,}  average context={average}")

    def print_breakdown(self):
        groups = [(sum(item[0] for item in items), kind, items) for kind, items in self.items.items()]
        total = sum(chars for chars, _, _ in groups)
        print(f"Transcript payloads ({total:,} chars)")
        print(f"{'Kind':<46} {'Items':>8} {'Chars':>12} {'Share':>8}")
        for chars, kind, items in sorted(groups, reverse=True):
            print(f"{kind:<46} {len(items):>8,} {chars:>12,} {chars / total:>8.1%}")
        print("Largest 10 items")
        largest = [(chars, file, line, kind)
                   for kind, items in self.items.items() for chars, file, line in items]
        for chars, file, line, kind in sorted(largest, reverse=True)[:10]:
            print(f"{chars:>10,}  {kind}  {file}:{line}")
        if self.snapshot_chars:
            print(f"Prompt snapshot metadata: {self.snapshot_chars:,} chars outside the payload total")

    def print_tools(self):
        print("Tool-result size distribution (chars)")
        print(f"{'Tool':<26} {'Count':>8} {'Total':>12} {'P50':>10} {'P90':>10} {'Max':>10}")
        for tool, sizes in sorted(self.results.items(), key=lambda item: sum(item[1]), reverse=True):
            sizes.sort()
            count = len(sizes)
            p50 = sizes[math.ceil(count * 0.5) - 1]
            p90 = sizes[math.ceil(count * 0.9) - 1]
            print(f"{tool:<26} {count:>8,} {sum(sizes):>12,} {p50:>10,} {p90:>10,} {sizes[-1]:>10,}")

        sizes = self.results.get("Bash", [])
        total = sum(sizes)
        print("bashOutputMaxChars what-if (cap recorded results by character count)")
        print(f"{'Cap':>8} {'Clipped':>8} {'Kept chars':>12} {'Saved chars':>12}")
        for cap in BASH_LIMITS:
            kept = sum(min(cap, size) for size in sizes)
            print(f"{cap:>8,} {sum(size > cap for size in sizes):>8,} {kept:>12,} {total - kept:>12,}")


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Timestamp requires a UTC offset.")
    return parsed


def measure_follow_up(args):
    if args.session is None or args.deployment is None or args.observation is None:
        return False
    try:
        deployment = json.loads(args.deployment.read_text(encoding="utf-8-sig"))
        observation = json.loads(args.observation.read_text(encoding="utf-8-sig"))
        revision = deployment["revision"]
        outcome = observation["outcome"]
        if not isinstance(revision, str) or not revision.strip() or revision != observation["revision"]:
            return False
        if not isinstance(outcome, str) or not outcome.strip():
            return False
        deployed_at = timestamp(deployment["deployed_at"])
        started_at = timestamp(observation["started_at"])
        ended_at = timestamp(observation["ended_at"])
        if not deployed_at < started_at <= ended_at:
            return False
        audit = Audit()
        audit.scan(args.session, args.since_line or 1)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return False
    if not audit.usage:
        return False
    print(f"Follow-up measured ({json.dumps(outcome, ensure_ascii=False)}).")
    audit.print_usage()
    if audit.invalid:
        print(f"Skipped {audit.invalid:,} invalid JSONL rows", file=sys.stderr)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--session", type=Path, metavar="FILE")
    source.add_argument("--dir", type=Path, metavar="DIR")
    parser.add_argument("--since-line", type=positive, help="first physical JSONL line, inclusive")
    parser.add_argument("--last", type=positive, help="number of newest JSONL files by modification time")
    parser.add_argument("--follow-up", action="store_true", help="measure a fresh observation of a tracked deployment")
    parser.add_argument("--deployment", type=Path, metavar="FILE", help="reviewed deployment receipt as JSON")
    parser.add_argument("--observation", type=Path, metavar="FILE", help="closing task observation as JSON")
    args = parser.parse_args()
    if args.follow_up:
        if args.dir is not None or args.last is not None:
            parser.error("--follow-up takes one session transcript")
        if not measure_follow_up(args):
            print("Follow-up pending.")
        return
    if args.deployment is not None or args.observation is not None:
        parser.error("--deployment and --observation require --follow-up")
    if args.session is None and args.dir is None:
        parser.error("one of the arguments --session --dir is required")
    audit = Audit()
    try:
        if args.session:
            if args.last is not None:
                parser.error("--last requires --dir")
            audit.scan(args.session, args.since_line or 1)
            audit.print_breakdown()
        else:
            if args.since_line is not None:
                parser.error("--since-line requires --session")
            paths = sorted(args.dir.glob("*.jsonl"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
            if not paths:
                parser.error("no JSONL files in --dir")
            selected = paths[:args.last or 1]
            for path in selected:
                audit.scan(path)
            print(f"Sessions: {len(selected)}")
            audit.print_tools()
    except (OSError, UnicodeError) as error:
        parser.exit(1, f"{error}\n")
    audit.print_usage()
    if audit.invalid:
        print(f"Skipped {audit.invalid:,} invalid JSONL rows", file=sys.stderr)


if __name__ == "__main__":
    main()
