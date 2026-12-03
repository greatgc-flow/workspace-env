"""Line endings are LF in the index and on checkout, independent of the machine's core.autocrlf."""
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_gitattributes_forces_lf_for_every_text_file():
    rules = [line.split() for line in (REPO / ".gitattributes").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    assert ["*", "text=auto", "eol=lf"] in rules


def test_no_tracked_file_is_stored_with_crlf():
    out = subprocess.run(["git", "ls-files", "--eol"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    crlf = [line.split("\t", 1)[-1] for line in out.splitlines() if line.startswith(("i/crlf", "i/mixed"))]
    assert crlf == []
