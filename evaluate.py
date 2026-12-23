"""Compares results.csv with the expected answers in tests/golden.csv: python evaluate.py

The pipeline never reads the golden file. Exits with 1 if anything differs.
"""

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).parent
FIELDS = ("category", "amount_eur", "decision")


def read(path: Path) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return {row["id"]: row for row in csv.DictReader(file)}


def main() -> int:
    golden = read(ROOT / "tests/golden.csv")
    results = read(ROOT / "results.csv")
    differences = 0
    for claim_id, expected in golden.items():
        actual = results.get(claim_id, {})
        for field in FIELDS:
            if actual.get(field) != expected[field]:
                differences += 1
                print(
                    f"claim {claim_id}: {field} is {actual.get(field)}, expected {expected[field]}"
                )
    print(f"{len(golden)} claims compared, {differences} differences")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
