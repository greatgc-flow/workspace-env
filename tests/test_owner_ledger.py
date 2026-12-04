"""The owner-request ledger keeps every request traceable: no row may lose its interpretation, home or state."""
import re
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[1] / "docs" / "owner-requests.md"
STATUS = re.compile(r"(active|done|deferred|in progress|superseded by #\d+)( \(.+?\))?(; relaxed by #\d+)?")


def rows():
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        if re.match(r"\| \d+ \|", line):
            yield [cell.strip() for cell in line.strip().strip("|").split("|")]


def test_every_request_row_is_complete_numbered_and_has_a_home():
    numbers = []
    for cells in rows():
        assert len(cells) == 6, f"row {cells[0]} needs # | Date | words | Interpretation | Home | Status"
        number, date, words, interpretation, home, status = cells
        numbers.append(int(number))
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", date), number
        assert words and interpretation and home, f"row {number} lacks words, interpretation or home"
        assert STATUS.fullmatch(status), f"row {number} status {status!r}"
    assert numbers == list(range(1, len(numbers) + 1))
