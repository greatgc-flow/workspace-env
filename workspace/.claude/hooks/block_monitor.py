"""PreToolUse hook: block `peerhub monitor` (a human screen) in agent shells; use `peerhub diag --plan --brief`."""
from __future__ import annotations

import json
import re
import sys

# Command position only (line start or after ; & | ( or $( ), so prose and quoted text that mention it pass.
PATTERN = re.compile(r"(?:^|[;&|(])\s*(?:\S*[/\\])?peerhub(?:\.exe)?\s+monitor\b", re.MULTILINE)


def main() -> None:
    try:
        command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    except (ValueError, AttributeError):
        return
    if isinstance(command, str) and PATTERN.search(command):
        print("Blocked: `peerhub monitor` is a human screen. Use `peerhub diag --plan` (add --brief when available).",
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
