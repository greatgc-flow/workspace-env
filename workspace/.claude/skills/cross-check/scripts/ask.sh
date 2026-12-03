#!/usr/bin/env bash
set -u

usage() {
    printf '%s\n' 'Usage: bash ask.sh PEER PROFILE WORKSPACE STREAM BRIEF OUT [--writable] [--class C] [--expect P]...' >&2
    exit 2
}

(( $# >= 6 )) || usage
peer=$1 profile=$2 workspace=$3 stream=$4 brief=$5 out=$6
shift 6

class=review
writable=()
expected=()
while (( $# )); do
    case "$1" in
        --writable) writable=(--writable); shift ;;
        --class) (( $# >= 2 )) || usage; class=$2; shift 2 ;;
        --expect) (( $# >= 2 )) && [[ -n $2 && $2 != --* ]] || usage
            expected+=(--expect-paths "$2"); shift 2 ;;
        *) usage ;;
    esac
done

case "$class" in
    vote|review|lookup|plan|implement|other) ;;
    *) printf 'Invalid task class: %s\n' "$class" >&2; exit 2 ;;
esac
case "$peer" in
    cx) reads='Read files with read-only shell commands.' ;;
    ag) reads='Use the file-read tool only. No shell. Read only within the workspace.' ;;
    cc) reads='Read with Read/Grep/Glob tools.' ;;
    *) printf 'Unknown peer seat: %s\n' "$peer" >&2; exit 2 ;;
esac
edits='No edits.'
if (( $${#writable[@]} )); then
    edits='Edit only files listed in GRANT.'
fi

script_dir=$(cd -- "$(dirname -- "$${BASH_SOURCE[0]}")" && pwd) || exit 1
python="$${CROSS_CHECK_PYTHON:-$script_dir/../../../../../_sys/env/venv/Scripts/python.exe}"
if [[ ! -f $brief || ! -r $brief ]]; then
    printf 'Cannot read brief: %s\n' "$brief" >&2
    exit 2
fi

first_line=
IFS= read -r first_line < "$brief" || true
first_line=$${first_line#$'\xef\xbb\xbf'}
raw=
query=
trap '[[ -z $raw ]] || rm -f -- "$raw"; [[ -z $query ]] || rm -f -- "$query"' EXIT
# Keep the generated brief beside its source for the duration of the ask.
if [[ $first_line != TOOLS* ]]; then
    query=$(mktemp -- "$brief.query.XXXXXX") || exit 1
    { printf 'TOOLS (%s): %s %s\n\n' "$peer" "$reads" "$edits"; cat -- "$brief"; } > "$query" || exit 1
    brief=$query
fi

raw=$(mktemp -- "$out.stdout.XXXXXX") || exit 1
: > "$out.err" && : > "$out.json" || exit 1
peerhub ask "$peer" -p "$profile" -w "$workspace" "$${writable[@]}" --class "$class" \
    --stream "$stream" --query-file "$brief" "$${expected[@]}" --final-only --timeout-seconds 3600 \
    > "$raw" 2> "$out.err"
rc=$?

"$python" -B -c '
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from collect import RESPONSE_START, parse_reply

raw = Path(sys.argv[2]).read_text(encoding="utf-8-sig", errors="replace")
try:
    reply = parse_reply(raw)
    warning = raw[:raw.index(RESPONSE_START)]
except ValueError:
    reply = {"response": None, "status": "invalid_reply"}
    warning = raw
with Path(sys.argv[3]).open("a", encoding="utf-8") as err:
    if warning.strip():
        err.write("\n" + warning.rstrip() + "\n")
    if reply.get("status") == "invalid_reply":
        err.write("\nPeerHub stdout did not contain a valid response object.\n")
Path(sys.argv[4]).write_text(json.dumps(reply, ensure_ascii=False) + "\n", encoding="utf-8")
sys.exit(reply.get("status") == "invalid_reply")
' "$script_dir" "$raw" "$out.err" "$out.json" >> "$out.err" 2>&1
parse_rc=$?
printf '\nrc=%s\n' "$rc" >> "$out.err" || exit 1
(( rc == 0 )) || exit "$rc"
exit "$parse_rc"
