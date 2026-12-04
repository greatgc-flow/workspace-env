import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "mentions",
    ["", "\nThis covers other work, not I7_A3.\n\n- An unrelated criterion, not I7_A3.\n"],
    ids=["missing", "mentioned-in-prose"],
)
def test_missing_acceptance_id_blocks_close(tmp_path, mentions):
    source = tmp_path / "source.md"
    issue_14 = tmp_path / "issue-14.md"
    issue_19 = tmp_path / "issue-19.md"
    source.write_text(
        "## Acceptance\n"
        "- I7_A1 Routine prompts produce no hook output.\n"
        "- I7_A2 Clean starts report no failures.\n"
        "- I7_A3 Oversized commands stay below the limit.\n"
        "- I7_A4 Oversized results stay below the limit.\n"
        "- I7_A5 Fixed overhead falls.\n",
        encoding="utf-8",
    )
    issue_14.write_text("## Acceptance\n- I7_A5 Fixed overhead falls.\n", encoding="utf-8")
    issue_19.write_text(
        "## Changes and acceptance criteria\n"
        "- I7_A1 Routine prompts produce no hook output.\n"
        "- I7_A2 Clean starts report no failures.\n"
        "- I7_A30 An unrelated criterion.\n"
        "- I7_A4 Oversized results stay below the limit.\n" + mentions,
        encoding="utf-8",
    )
    checker = Path(__file__).resolve().parents[1] / "tools/check_issue_transfer.py"
    result = subprocess.run(
        [sys.executable, str(checker), "--source", str(source),
         "--issue-14", str(issue_14), "--issue-19", str(issue_19)],
        capture_output=True, text=True,
    )
    assert result.returncode == 1, result.stderr
