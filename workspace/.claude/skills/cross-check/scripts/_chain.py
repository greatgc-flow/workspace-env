"""Run an ask spec from the workspace that launched the chain."""

import shlex
import subprocess
import sys
from pathlib import Path

from collect import collect, receipt_path


def parse_spec(spec):
    steps = []
    outputs = set()
    for line_no, line in enumerate(spec.read_text(encoding="utf-8-sig").splitlines(), 1):
        words = shlex.split(line, comments=True)
        if not words:
            continue
        threshold = None
        if words[0] == "if-score-below":
            if len(words) < 4 or words[2] != "then" or not words[1].isascii() or not words[1].isdigit():
                raise ValueError(f"line {line_no}: expected if-score-below N then ask ...")
            threshold = int(words[1])
            if threshold > 100 or not steps:
                raise ValueError(f"line {line_no}: threshold requires a prior review and a score from 0 to 100")
            words = words[3:]
        if len(words) < 7 or words[0] != "ask":
            raise ValueError(f"line {line_no}: expected ask PEER PROFILE WORKSPACE STREAM BRIEF OUT ...")
        out = Path(words[6])
        if out.suffix in (".json", ".md", ".txt", ".err"):
            raise ValueError(f"line {line_no}: OUT must be a basename without a receipt extension")
        output = receipt_path(out).resolve()
        if output in outputs:
            raise ValueError(f"line {line_no}: repeated OUT")
        outputs.add(output)
        steps.append((line_no, threshold, words[1:], out))
    if not steps:
        raise ValueError("spec has no ask steps")
    return steps


def run(bash, steps):
    ask = Path(__file__).with_name("ask.sh").as_posix()
    receipts = []
    skipped = []
    score = None
    failure = None
    for line_no, threshold, arguments, out in steps:
        if threshold is not None and score is None:
            failure = f"line {line_no}: no preceding review score"
            break
        if threshold is not None and score >= threshold:
            skipped.append(str(out))
            continue
        result = subprocess.run([bash, ask, *arguments], capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
        if result.returncode:
            receipts.append(f"{out} failed exit={result.returncode}")
            failure = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else f"see {out}.err"
            break
        receipt = collect(out)
        receipts.append(receipt.summary())
        if not receipt.ok:
            failure = f"line {line_no}: {receipt.status}"
            break
        flags = arguments[6:]
        task_class = next((value for flag, value in reversed(list(zip(flags, flags[1:])))
                           if flag == "--class"), "review")
        if task_class == "review":
            score = receipt.score

    print(f"Chain {'failed' if failure else 'complete'}")
    print(f"Ran {len(receipts)}/{len(steps)}: {' | '.join(receipts) or '-'}")
    print(f"Skipped {len(skipped)}: {', '.join(skipped) or '-'}")
    print(f"Last SCORE: {score if score is not None else '-'}")
    print(f"Error: {failure or '-'}")
    return int(failure is not None)


def main():
    try:
        return run(sys.argv[1], parse_spec(Path(sys.argv[2])))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
